"""M7 step 5: explicit dataset mappings on an agreement's contract references.

A mapping joins a contract dataset to the OpenLineage dataset producers emit, where the contract cannot say it. M8
uses a mapping ahead of any identity the adapter derived.
"""

import psycopg
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
import pytest

from test_api_and_conformance import _component_validator
from test_m1_service import REGISTRY, Harness, authentication, endpoint, mapping, register_source
from test_m2_service import CONSUMER, CUSTOMER, NAMESPACE, PROVIDER, command, declare, proposal
from test_m7_odcs import CUSTOMER as CUSTOMER_CONTRACT, odcs_registration
from test_m7_registration import post


pytestmark = pytest.mark.integration
ACCOUNTS = "  - name: accounts\n    properties:\n      - name: account_id\n        logicalType: string\n"


@pytest.fixture
def service(empty_schema):
    auth = authentication({
        "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    })
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
        harness.register("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team"))
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
        register_source(harness)
        harness.advance()
        yield harness


def register_contract(service, version="2.1.0", extra=""):
    document = CUSTOMER_CONTRACT.replace("version: 2.1.0", f"version: {version}") + extra
    response = post(service, odcs_registration(document, version=version), actor="provider")
    assert response.status_code == 201, response.text


def reference(datasets=None, **constraint):
    item = {"type": "ODCS", "id": "crm-customer", **(constraint or {"version": "2.1.0"})}
    return item if datasets is None else {**item, "datasets": datasets}


def joined(contract_dataset="customers", namespace=NAMESPACE, name=CUSTOMER):
    return {"contractDataset": contract_dataset, "namespace": namespace, "name": name}


def propose(service, *references, agreement_id="agreement"):
    return service.request("POST", REGISTRY, "provider",
                           json=command("propose_agreement", proposal(agreement_id, contractRefs=list(references))))


def stored_references(service, agreement_id="agreement"):
    with psycopg.connect(service.dsn, row_factory=dict_row) as connection:
        rows = connection.execute("SELECT data FROM agreement_revision_state WHERE agreement_id = %s", (agreement_id,))
        return [row["data"].get("contractRefs") for row in rows.fetchall()]


def test_a_mapping_to_a_registered_contract_dataset_is_kept(service, openapi_contract):
    register_contract(service)
    mapped = reference([joined()])
    _component_validator(openapi_contract, "RegistryCommand").validate(
        command("propose_agreement", proposal(contractRefs=[mapped])))
    declare(service, contractRefs=[mapped])
    service.advance()
    history = service.request("GET", "/api/v1/agreements/agreement").json()
    assert [revision["contractRefs"] for revision in history["revisions"]] == [[mapped]]
    assert history["revisions"][0]["status"] == "active"


def test_a_mapping_is_accepted_before_its_contract_is_registered(service):
    response = propose(service, reference([joined()]))
    assert response.status_code == 201, response.text
    assert stored_references(service) == [[reference([joined()])]]


@pytest.mark.parametrize("target", [
    joined(name="crm.public.invoice"),
    joined(namespace="postgres://crm-db:5432"),
], ids=["other-name", "other-namespace"])
def test_a_mapping_to_a_dataset_the_agreement_does_not_select_is_refused(service, target):
    register_contract(service)
    response = propose(service, reference([joined("invoices", name=CUSTOMER), target]))
    assert response.status_code == 422, response.text
    body = response.json()
    assert (body["code"], body["path"]) == ("contract_mapping_outside_selectors", "/data/contractRefs/0/datasets/1")
    assert stored_references(service) == []


def test_a_mapping_inside_a_prefix_selector_is_accepted(service):
    response = service.request("POST", REGISTRY, "provider", json=command("propose_agreement", proposal(
        names=("crm.public.*",), contractRefs=[reference([joined(name="crm.public.invoice")])])))
    assert response.status_code == 201, response.text


@pytest.mark.parametrize("datasets", [
    [joined(), joined(name="crm.public.customer")],
    [],
], ids=["same-dataset-twice", "empty"])
def test_each_contract_dataset_is_mapped_once_and_a_mapping_list_is_not_empty(service, datasets):
    response = propose(service, reference(datasets))
    assert (response.status_code, response.json()["code"]) == (422, "invalid_request")
    assert response.json()["path"].startswith("/data/contractRefs/0")
    assert stored_references(service) == []


def test_an_unknown_dataset_in_a_registered_version_is_refused(service):
    register_contract(service)
    response = propose(service, reference([joined(), joined("accounts", name=CUSTOMER)]))
    assert response.status_code == 422, response.text
    body = response.json()
    assert (body["code"], body["path"]) == ("unknown_contract_dataset", "/data/contractRefs/0/datasets/1/contractDataset")
    assert stored_references(service) == []


def test_under_a_range_the_dataset_must_appear_in_one_registered_version(service):
    register_contract(service, "2.1.0")
    register_contract(service, "2.2.0", ACCOUNTS)
    accounts = [joined("accounts")]
    spans = {"min": "2.0.0", "max": "2.2.0"}
    assert propose(service, reference(accounts, versionRange=spans), agreement_id="wide").status_code == 201
    narrow = propose(service, reference(accounts, versionRange={"min": "2.0.0", "max": "2.1.0"}), agreement_id="narrow")
    assert (narrow.status_code, narrow.json()["code"]) == (422, "unknown_contract_dataset")
    later = propose(service, reference(accounts, versionRange={"min": "3.0.0", "max": "3.1.0"}), agreement_id="later")
    assert later.status_code == 201, later.text


def test_a_mapping_checks_only_the_providers_own_contract(service):
    service.register("register_endpoint", endpoint("store://other", partyId="crm-team"))
    other = odcs_registration(providerId="store://other")
    assert post(service, other, actor="provider").status_code == 201
    # The other provider's registration does not cover this agreement's provider, so nothing is checked yet.
    response = propose(service, reference([joined("accounts")]))
    assert response.status_code == 201, response.text


def test_references_without_mappings_keep_their_stored_shape(service):
    register_contract(service)
    plain = [reference(), reference(versionRange={"min": "2.0.0", "max": "2.1.0"}), {"type": "OTHER", "id": "x", "version": "1"}]
    response = propose(service, *plain)
    assert response.status_code == 201, response.text
    assert stored_references(service) == [plain]
    assert all("datasets" not in item for item in stored_references(service)[0])
