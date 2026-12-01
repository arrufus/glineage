"""M9 step 2: a dataset's classification, resolved from its override or its provider's contracts at a checkpoint."""

import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from test_api_and_conformance import _component_validator
from test_m1_service import REGISTRY, Harness, authentication, endpoint, mapping
from test_m3_service import rebuild
from test_m7_registration import post, registration


pytestmark = pytest.mark.integration
CRM, BILLING, WAREHOUSE = "store://crm", "app://billing", "store://crm-warehouse"
NAMESPACE = "postgres://crm-db:5432"
CUSTOMER, ORDERS, INVOICES = "crm.public.customer", "crm.public.orders", "crm.public.invoices"
SCALE = ["public", "internal", "confidential", "restricted"]
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "billing": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["billing-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
}
READ = "/api/v1/classifications"


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(CRM, partyId="crm-team"))
        harness.register("register_endpoint", endpoint(BILLING, "application", partyId="billing-team"))
        harness.register("register_endpoint", endpoint(WAREHOUSE, partyId="crm-team"))
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", CRM))
        yield harness


def command(service, actor, kind, data):
    response = service.request("POST", REGISTRY, actor, json={"version": 1, "commandId": str(uuid4()), "kind": kind,
                                                              "data": data})
    assert response.status_code == 201, response.text
    return response.json()


def prop(name, classification=None, *children):
    item = {"name": name}
    if classification:
        item["classification"] = classification
    return {**item, "properties": list(children)} if children else item


def dataset(name, *properties, identity=CUSTOMER):
    item = {"name": name, "properties": list(properties)}
    return {**item, "openLineage": {"namespace": NAMESPACE, "name": identity}} if identity else item


def contract(service, contract_id, version, *datasets, provider=CRM, actor="provider"):
    """Register a GLINEAGE-TEST contract version and return its registration receipt ID."""
    document = json.dumps({"format": "glineage-test-contract/1", "id": contract_id, "version": version,
                           "datasets": list(datasets)}, indent=2) + "\n"
    response = post(service, registration(document, providerId=provider, id=contract_id, version=version), actor=actor)
    assert response.status_code == 201, response.text
    return response.json()["receiptId"]


def scale(service, labels=SCALE):
    return command(service, "classifier", "set_classification_scale", {"labels": labels, "reason": "Policy GP-7"})


def override(service, classification, name=CUSTOMER, reason="Holds postcodes"):
    return command(service, "classifier", "set_dataset_classification",
                   {"namespace": NAMESPACE, "name": name, "classification": classification, "reason": reason})


def read(service, name=CUSTOMER, provider=CRM, **params):
    service.advance()
    response = service.request("GET", READ, params={"providerId": provider, "namespace": NAMESPACE, "name": name, **params})
    assert response.status_code == 200, response.text
    return response.json()


def classified(service, name=CUSTOMER, provider=CRM):
    return read(service, name, provider)["classification"]


def source(contract_id, version, receipt, name, label=None, *paths, join="derived"):
    item = {"type": "GLINEAGE-TEST", "id": contract_id, "version": version, "receiptId": receipt, "dataset": name,
            "join": join}
    return {**item, "label": label, "properties": [list(path) for path in paths]} if label else item


def test_the_most_sensitive_property_classifies_a_contract_dataset(service, openapi_contract):
    scale(service)
    receipt = contract(service, "crm-customer", "1.0.0", dataset(
        "customers", prop("customer_id", "internal"), prop("email", "Restricted"),
        prop("address", None, prop("city", "public"), prop("postcode", "restricted")), prop("note")))

    document = read(service)
    _component_validator(openapi_contract, "ClassificationRead").validate(document)
    # Labels compare ignoring case, and show as the contract wrote them.
    assert document["classification"] == {
        "label": "Restricted", "rank": 4, "onList": True, "source": "contract",
        "contracts": [source("crm-customer", "1.0.0", receipt, "customers", "Restricted", ["email"], ["address", "postcode"])],
    }
    assert document["scale"]["labels"] == SCALE and document["overrides"] == []


def test_labels_off_the_list_rank_above_it_and_unclassified_datasets_rank_zero(service):
    receipt = contract(service, "crm-customer", "1.0.0",
                       dataset("customers", prop("customer_id", "internal")),
                       dataset("orders", prop("card", "PII"), prop("total", "restricted"), identity=ORDERS),
                       dataset("invoices", prop("invoice_id"), identity=INVOICES))
    # Without a list, every label is off it.
    assert {key: classified(service)[key] for key in ("label", "rank", "onList")} == {
        "label": "internal", "rank": 1, "onList": False}

    scale(service)
    assert {key: classified(service, ORDERS)[key] for key in ("label", "rank", "onList")} == {
        "label": "PII", "rank": 5, "onList": False}
    # A contract dataset with no classified property is a source without a label.
    assert classified(service, INVOICES) == {"rank": 0, "source": "none",
                                             "contracts": [source("crm-customer", "1.0.0", receipt, "invoices")]}
    assert classified(service, "crm.public.unknown") == {"rank": 0, "source": "none"}


def test_a_mapping_counts_once_the_providers_party_activates_it_and_only_for_the_versions_it_covers(service):
    scale(service)
    covered = contract(service, "crm-customer", "1.0.0", dataset("clients", prop("email", "confidential"), identity=None))
    contract(service, "crm-customer", "2.0.0", dataset("clients", prop("email", "restricted"), identity=None))
    proposal = {"agreementId": "billing", "revisionId": "v1", "providerId": CRM, "consumerId": BILLING, "purpose": "invoicing",
                "selectors": [{"namespace": NAMESPACE, "name": CUSTOMER}], "validFrom": "2026-11-23T10:00:00Z",
                "contractRefs": [{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "1.0.0",
                                  "datasets": [{"contractDataset": "clients", "namespace": NAMESPACE, "name": CUSTOMER}]}]}
    # The consumer's party may propose, but the mapping waits for the provider's party to activate it.
    command(service, "billing", "propose_agreement", proposal)
    assert classified(service) == {"rank": 0, "source": "none"}

    command(service, "provider", "activate_agreement",
            {"agreementId": "billing", "revisionId": "v1", "effectiveAt": "2026-11-23T10:00:00Z"})
    # Version 2.0.0 also defines clients, but the mapping covers only 1.0.0.
    assert classified(service) == {
        "label": "confidential", "rank": 3, "onList": True, "source": "contract",
        "contracts": [source("crm-customer", "1.0.0", covered, "clients", "confidential", ["email"], join="mapping")],
    }


def test_each_contract_counts_at_its_newest_version_that_describes_the_dataset(service):
    scale(service)
    contract(service, "crm-customer", "2.0.0", dataset("customers", prop("email", "restricted")))
    newest = contract(service, "crm-customer", "10.0.0", dataset("customers", prop("email", "internal")))
    # The newest version no longer describes the dataset, so the newest one that does counts.
    contract(service, "crm-customer", "11.0.0", dataset("accounts", prop("email", "public"), identity=ORDERS))
    # Versions that Semantic Versioning can't order count by registration.
    contract(service, "crm-ledger", "2026-q2", dataset("customers", prop("balance", "restricted")))
    latest = contract(service, "crm-ledger", "2026-q1", dataset("customers", prop("balance", "public")))

    result = classified(service)
    assert (result["label"], result["source"]) == ("internal", "contract")
    assert result["contracts"] == [
        source("crm-customer", "10.0.0", newest, "customers", "internal", ["email"]),
        source("crm-ledger", "2026-q1", latest, "customers", "public", ["balance"]),
    ]


def test_the_highest_label_among_several_contracts_wins_and_every_source_is_listed(service):
    scale(service)
    first = contract(service, "crm-marketing", "1.0.0", dataset("customers", prop("email", "confidential")))
    second = contract(service, "crm-customer", "1.0.0", dataset("customers", prop("email", "internal")),
                      dataset("people", prop("phone", "confidential")))
    assert classified(service) == {
        "label": "confidential", "rank": 3, "onList": True, "source": "contract",
        "contracts": [source("crm-customer", "1.0.0", second, "customers", "internal", ["email"]),
                      source("crm-customer", "1.0.0", second, "people", "confidential", ["phone"]),
                      source("crm-marketing", "1.0.0", first, "customers", "confidential", ["email"])],
    }


def test_an_override_comes_first_and_clearing_it_restores_the_contracts(service):
    scale(service)
    receipt = contract(service, "crm-customer", "1.0.0", dataset("customers", prop("email", "restricted")))
    set_receipt = override(service, "public", reason="Email is hashed")
    document = read(service)
    assert {key: document["classification"][key] for key in ("label", "rank", "onList", "source")} == {
        "label": "public", "rank": 1, "onList": True, "source": "override"}
    assert document["classification"]["override"] == {
        "classification": "public", "receiptId": set_receipt["receiptId"], "checkpoint": set_receipt["checkpoint"],
        "receivedAt": set_receipt["receivedAt"], "subject": "classifier", "reason": "Email is hashed"}
    # The contracts still show what they say.
    assert document["classification"]["contracts"] == [source("crm-customer", "1.0.0", receipt, "customers", "restricted",
                                                              ["email"])]

    override(service, None, reason="Hashing removed")
    document = read(service)
    assert (document["classification"]["label"], document["classification"]["source"]) == ("restricted", "contract")
    assert [(item["classification"], item["reason"]) for item in document["overrides"]] == [
        ("public", "Email is hashed"), (None, "Hashing removed")]

    # An override classifies a dataset whatever its provider, including one nobody registered.
    override(service, "confidential", name="exports.unregistered")
    assert classified(service, "exports.unregistered", "store://unregistered")["label"] == "confidential"


def test_another_providers_contract_does_not_classify_the_dataset(service):
    scale(service)
    theirs = contract(service, "billing-view", "1.0.0", dataset("customers", prop("email", "restricted")),
                      provider=BILLING, actor="billing")
    assert classified(service) == {"rank": 0, "source": "none"}
    assert classified(service, provider=BILLING)["contracts"] == [
        source("billing-view", "1.0.0", theirs, "customers", "restricted", ["email"])]


def test_contracts_follow_their_provider_through_an_alias(service):
    scale(service)
    receipt = contract(service, "crm-customer", "1.0.0", dataset("customers", prop("email", "confidential")))
    service.register("set_alias", {"fromEndpointId": CRM, "toEndpointId": WAREHOUSE})
    expected = source("crm-customer", "1.0.0", receipt, "customers", "confidential", ["email"])
    for provider in (WAREHOUSE, CRM):
        document = read(service, provider=provider)
        assert document["providerId"] == WAREHOUSE and document["classification"]["contracts"] == [expected]


def test_a_read_waits_for_its_checkpoint_and_rebuilds_identically(service):
    scale(service)
    contract(service, "crm-customer", "1.0.0", dataset("customers", prop("email", "restricted")))
    latest = override(service, "confidential")
    pending = service.request("GET", READ, params={"providerId": CRM, "namespace": NAMESPACE, "name": CUSTOMER,
                                                   "minCheckpoint": latest["checkpoint"]})
    assert (pending.status_code, pending.json()["status"]) == (202, "pending")

    before = read(service, minCheckpoint=latest["checkpoint"])
    assert before["classification"]["label"] == "confidential"
    assert rebuild(service)["matchesActive"] is True
    assert read(service) == before
