"""M12 step 4: importing usage agreements and data products as proposals (AC-31)."""

from copy import deepcopy
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row
import pytest
import yaml

from conftest import CONFORMANCE, OPENAPI_PATH
from glineage.imports import SCHEMA_REVISIONS
from test_api_and_conformance import _component_validator
from test_m1_service import END, REGISTRY, Harness, authentication, endpoint
from test_m2_service import CONSUMER, CUSTOMER, NAMESPACE, PROVIDER, command
from test_m3_service import REDUCE, rebuild
from test_m7_projection import _configure
from test_m7_registration import digest, post, registration
from test_m8_schema_checks import CUSTOMER_ID, EMAIL, register, register_other
from test_m12_drafts import deliver


pytestmark = pytest.mark.integration
OBSERVED = {"namespace": NAMESPACE, "name": CUSTOMER}
OTHER = "store://other-crm"
_CONTRACT = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
_RECEIPT = _component_validator(_CONTRACT, "ImportReceipt")
_COMMAND = _component_validator(_CONTRACT, "RegistryCommand")
_REVISION = _component_validator(_CONTRACT, "AgreementRevision")
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "consumer": {"permissions": ["agreement:write"], "partyIds": ["billing-team"]},
    "outsider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["other-team"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
}
DUAS = {
    "dataUsageAgreementSpecification": "0.0.1", "id": "billing-crm-customers",
    "info": {"purpose": "invoicing", "status": "approved", "startDate": "2026-11-01", "endDate": "2027-10-31"},
    "provider": {"teamId": "crm-team", "dataProductId": "crm", "outputPortId": "customers",
                 "dataContractId": "crm-customer"},
    "consumer": {"teamId": "billing-team", "dataProductId": "billing"},
}
ODPS = {
    "apiVersion": "v1.1.0", "kind": "DataProduct", "id": "billing", "version": "1.0.0", "status": "active",
    "description": {"purpose": "Invoicing customers"},
    "inputPorts": [{"name": "customers", "version": "2.1.0", "contractId": "crm-customer"},
                   {"name": "rates", "version": "1.0.0", "contractId": "fx-rates"}],
}


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST", "ODCS"))
    with TestClient(harness.app) as client:
        harness.client = client
        _configure(harness)
        harness.register("register_endpoint", endpoint(OTHER, partyId="other-team"))
        harness.advance()
        yield harness


def text(document, media_type="application/json"):
    if media_type == "application/yaml":
        return yaml.safe_dump(document, sort_keys=False)
    return json.dumps(document, indent=2) + "\n"


def importing(service, document, kind="DUAS", actor="consumer", expected=201, command_id=None, media_type=None,
              **changes):
    media_type = media_type or "application/json"
    data = {"format": kind, "consumerId": CONSUMER, "mediaType": media_type,
            "document": document if isinstance(document, str) else text(document, media_type), **changes}
    body = command("import_agreements", data, command_id)
    _COMMAND.validate(body)
    response = service.request("POST", REGISTRY, actor, json=body)
    assert response.status_code == expected, response.text
    if expected in (200, 201):
        _RECEIPT.validate(response.json())
    return response.json()


def revisions(service, agreement_id):
    service.advance()
    response = service.request("GET", f"/api/v1/agreements/{agreement_id}")
    assert response.status_code == 200, response.text
    for revision in response.json()["revisions"]:
        _REVISION.validate(revision)
    return response.json()["revisions"]


def ledger_head(service):
    with psycopg.connect(service.dsn, row_factory=dict_row) as connection:
        return connection.execute("SELECT position FROM ledger_head").fetchone()["position"]


def contracts(service):
    register(service, "2.1.0", CUSTOMER_ID, EMAIL)
    register(service, "2.2.0", CUSTOMER_ID)


def test_vendored_schemas_are_pinned():
    assert sorted(SCHEMA_REVISIONS) == [("DUAS", "0.0.1"), ("ODPS", "v1.0.0"), ("ODPS", "v1.1.0")]


def test_ac31_a_usage_agreement_and_a_data_product_again_and_changed(service):
    contracts(service)
    usage = importing(service, DUAS)
    assert usage["resourceId"] == "billing-crm-customers" and usage["notProposed"] == []
    proposal, = usage["proposals"]
    assert proposal["item"] == {"agreement": "billing-crm-customers"}
    assert proposal["resourceId"] == "duas:billing-crm-customers"
    revision, = revisions(service, "duas:billing-crm-customers")
    document_digest = digest(text(DUAS))
    assert revision["status"] == "proposed"
    assert {key: revision[key] for key in ("revisionId", "providerId", "consumerId", "purpose", "selectors",
                                           "validFrom", "validTo", "contractRefs")} == {
        "revisionId": f"import-{document_digest.removeprefix('sha256:')[:16]}", "providerId": PROVIDER,
        "consumerId": CONSUMER, "purpose": "invoicing", "selectors": [OBSERVED],
        "validFrom": "2026-11-01T00:00:00Z", "validTo": "2027-11-01T00:00:00Z",
        "contractRefs": [{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.2.0"}],
    }
    assert revision["origin"] == {
        "kind": "import", "format": "DUAS", "formatVersion": "0.0.1", "document": {"id": "billing-crm-customers"},
        "digest": document_digest, "item": {"agreement": "billing-crm-customers"}, "status": "approved",
        "contractPin": "newest_registered", "importReceiptId": usage["receiptId"],
    }
    assert revision["proposal"]["receiptId"] == proposal["receiptId"]
    assert revision["proposal"]["partyIds"] == ["billing-team"]

    product = importing(service, ODPS, "ODPS")
    assert product["resourceId"] == "billing" and product["revisionId"] == "1.0.0"
    assert [item["item"] for item in product["proposals"]] == [{"inputPort": "customers"}]
    assert product["notProposed"] == [{"item": {"inputPort": "rates"}, "reasonCode": "contract_not_registered",
                                       "reason": "No contract is registered under the ID the item cites"}]
    port, = revisions(service, "odps:billing:customers")
    # The port names a registered version, so the import pins it.
    assert port["contractRefs"] == [{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}]
    assert port["origin"]["contractPin"] == "document" and port["origin"]["status"] == "active"
    assert port["origin"]["document"] == {"id": "billing", "version": "1.0.0"}
    assert port["purpose"] == "Invoicing customers" and port["validFrom"] == product["receivedAt"]

    head = ledger_head(service)
    assert importing(service, DUAS, expected=200) == usage, "the same document returns the original receipts"
    assert importing(service, ODPS, "ODPS", expected=200) == product
    assert ledger_head(service) == head

    changed = deepcopy(DUAS)
    changed["info"]["purpose"] = "invoicing and dunning"
    refused = importing(service, changed, expected=409)
    assert refused["code"] == "import_conflict" and refused["registeredDigest"] == document_digest
    assert ledger_head(service) == head

    # A new version of a data product proposes new revisions of the same agreements.
    newer = importing(service, {**ODPS, "version": "1.1.0", "inputPorts": ODPS["inputPorts"][:1]}, "ODPS")
    assert [item["resourceId"] for item in newer["proposals"]] == ["odps:billing:customers"]
    assert len(revisions(service, "odps:billing:customers")) == 2


def test_a_retry_of_the_same_command_returns_the_original_receipts(service):
    contracts(service)
    command_id = str(uuid4())
    first = importing(service, DUAS, command_id=command_id)
    assert importing(service, DUAS, command_id=command_id, expected=200) == first
    other = importing(service, {**DUAS, "id": "other"}, command_id=command_id, expected=409)
    assert other["code"] == "command_conflict"


def test_both_versions_of_the_product_standard_and_yaml(service):
    contracts(service)
    older = {**ODPS, "apiVersion": "v1.0.0", "id": "billing-old", "inputPorts": ODPS["inputPorts"][:1]}
    assert [item["resourceId"] for item in importing(service, older, "ODPS")["proposals"]] == [
        "odps:billing-old:customers"]
    # v1.0.0 requires a port's version and contract, which v1.1.0 doesn't.
    loose = {**older, "id": "billing-loose", "inputPorts": [{"name": "customers"}]}
    assert importing(service, loose, "ODPS", expected=422)["code"] == "invalid_document"
    listed = importing(service, {**loose, "apiVersion": "v1.1.0"}, "ODPS")
    assert listed["notProposed"][0]["reasonCode"] == "no_contract_cited"
    in_yaml = importing(service, {**ODPS, "id": "billing-yaml"}, "ODPS", media_type="application/yaml")
    assert [item["resourceId"] for item in in_yaml["proposals"]] == ["odps:billing-yaml:customers"]


def test_every_reason_an_item_is_listed(service):
    contracts(service)
    register_other(service, "unmatched", {"name": "extract", "properties": []})
    document = json.dumps({"format": "glineage-test-contract/1", "id": "shared", "version": "1.0.0", "datasets": [
        {"name": "customers", "openLineage": OBSERVED, "properties": []}]}, indent=2) + "\n"
    for provider, actor in ((PROVIDER, "provider"), (OTHER, "outsider")):
        response = post(service, registration(document, id="shared", version="1.0.0", providerId=provider), actor=actor)
        assert response.status_code == 201, response.text
    odcs = CONFORMANCE.joinpath("contracts", "odcs", "customer-contract.odcs.json").read_text(encoding="utf-8")
    response = post(service, registration(odcs, type="ODCS", version="2.1.0"), actor="provider")
    assert response.status_code in (200, 201), response.text

    product = {**ODPS, "id": "reasons", "description": {}, "inputPorts": [
        {"name": "deprecated", "contractId": "crm-customer", "deprecated": True},
        {"name": "uncited"},
        {"name": "unregistered", "contractId": "missing"},
        {"name": "shared", "contractId": "shared"},
        {"name": "unmatched", "contractId": "unmatched"},
        {"name": "two-types", "contractId": "crm-customer"},
    ]}
    result = importing(service, product, "ODPS")
    assert result["proposals"] == []
    assert [(item["item"]["inputPort"], item["reasonCode"]) for item in result["notProposed"]] == [
        ("deprecated", "deprecated_port"), ("uncited", "no_contract_cited"),
        ("unregistered", "contract_not_registered"), ("shared", "several_providers"),
        ("unmatched", "no_matchable_dataset"), ("two-types", "several_contract_types"),
    ]

    no_purpose = {**ODPS, "id": "no-purpose", "description": {}, "inputPorts": [
        {"name": "customers", "contractId": "unmatched"}]}
    register_other(service, "matched", {"name": "customers", "openLineage": OBSERVED, "properties": []})
    no_purpose["inputPorts"][0]["contractId"] = "matched"
    assert importing(service, no_purpose, "ODPS")["notProposed"][0]["reasonCode"] == "no_purpose"
    given = importing(service, {**no_purpose, "id": "given-purpose"}, "ODPS", purpose="Invoicing")
    assert [item["resourceId"] for item in given["proposals"]] == ["odps:given-purpose:customers"]

    rejected = deepcopy(DUAS)
    rejected.update(id="rejected")
    rejected["info"]["status"] = "rejected"
    assert importing(service, rejected)["notProposed"][0]["reasonCode"] == "rejected"

    uncited = deepcopy(DUAS)
    uncited.update(id="uncited")
    del uncited["provider"]["dataContractId"]
    assert importing(service, uncited)["notProposed"][0]["reasonCode"] == "no_contract_cited"
    named = importing(service, {**uncited, "id": "named"}, providerId=PROVIDER, selectors=[OBSERVED])
    revision, = revisions(service, named["proposals"][0]["resourceId"])
    assert revision["selectors"] == [OBSERVED] and revision["contractRefs"] == [] and "contractPin" not in revision["origin"]
    assert importing(service, ODPS, "ODPS", expected=422, providerId=PROVIDER, selectors=[OBSERVED])["code"] == (
        "invalid_request")


def test_authority_is_checked_for_every_item_before_anything_is_stored(service):
    contracts(service)
    head = ledger_head(service)
    refused = importing(service, DUAS, actor="outsider", expected=403)
    assert refused["code"] == "agreement_party_forbidden"
    assert ledger_head(service) == head
    # The provider's party may import too, and nothing was kept from the refusal.
    assert importing(service, DUAS, actor="provider")["proposals"]
    assert importing(service, DUAS, actor="maintainer", expected=403)["code"] == "forbidden"
    # An item whose provider is the import's consumer can't be proposed.
    assert importing(service, {**DUAS, "id": "self"}, actor="provider", expected=422,
                     consumerId=PROVIDER)["code"] == "invalid_proposal"


def test_documents_that_name_people_are_refused_before_storage(service):
    contracts(service)
    head = ledger_head(service)
    person = deepcopy(DUAS)
    person["consumer"] = {"userId": "someone"}
    refused = importing(service, person, expected=422)
    assert refused["code"] == "consumer_is_person" and refused["documentPath"] == "/consumer/userId"
    team = {**ODPS, "team": {"name": "Billing", "members": [{"username": "someone"}]}}
    refused = importing(service, team, "ODPS", expected=422)
    assert refused["code"] == "product_names_people" and refused["documentPath"] == "/team/members"
    assert importing(service, {**ODPS, "team": {"name": "Billing"}}, "ODPS")["proposals"]
    assert ledger_head(service) == head + 2


@pytest.mark.parametrize("change,code", [
    ({"dataUsageAgreementSpecification": "0.0.2"}, "unsupported_document_version"),
    ({"info": {"purpose": "invoicing", "status": "approved"}}, "invalid_document"),
    ({"info": {"purpose": "invoicing", "status": "approved", "startDate": "1 November 2026"}}, "invalid_document"),
    ({"info": {"purpose": "invoicing", "status": "approved", "startDate": "2026-11-02", "endDate": "2026-10-31"}},
     "invalid_document"),
], ids=["version", "no-start", "bad-date", "end-before-start"])
def test_invalid_usage_agreements(service, change, code):
    contracts(service)
    assert importing(service, {**DUAS, **change}, expected=422)["code"] == code


def test_a_declared_digest_must_match_and_documents_must_parse(service):
    contracts(service)
    document = text(DUAS)
    assert importing(service, document, digest=digest(document))["proposals"]
    assert importing(service, text({**DUAS, "id": "x"}), digest=digest(document), expected=422)["code"] == (
        "digest_mismatch")
    assert importing(service, "{", expected=422)["code"] == "invalid_document"
    assert importing(service, "[]", expected=422)["code"] == "invalid_document"
    duplicate = {**ODPS, "id": "duplicate", "inputPorts": [ODPS["inputPorts"][0], ODPS["inputPorts"][0]]}
    assert importing(service, duplicate, "ODPS", expected=422)["code"] == "invalid_document"


def test_raw_reduction_and_rebuild_keep_documents_and_proposals_and_reports_show_them(service, airflow_events):
    contracts(service)
    deliver(service, airflow_events, 11)
    usage = importing(service, DUAS)
    service.advance()
    before = revisions(service, "duas:billing-crm-customers")
    response = service.request("POST", f"{REDUCE}?before=2027-01-01T00:00:00Z", "maintainer")
    assert response.status_code == 200, response.text
    rebuild(service)
    assert revisions(service, "duas:billing-crm-customers") == before
    assert importing(service, DUAS, expected=200) == usage

    response = service.request("POST", "/api/v1/reports/preview", json={"reportEnd": END})
    row, = response.json()["rows"]
    assert row["findings"] == ["undeclared_flow"]
    pending, = row["pendingProposals"]
    assert pending["agreementId"] == "duas:billing-crm-customers"
    assert pending["origin"]["kind"] == "import" and pending["origin"]["digest"] == digest(text(DUAS))
