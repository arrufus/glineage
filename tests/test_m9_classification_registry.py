"""M9 step 1: the classification list and dataset overrides, recorded with their provenance and read at a checkpoint."""

from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from glineage.classification import load_classification_registry
from test_api_and_conformance import _component_validator
from test_m1_service import END, REGISTRY, Harness, authentication, endpoint
from test_m3_service import rebuild


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "classifier": {"permissions": ["classification:write"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
}
NAMESPACE = "postgres://crm-db:5432"
CUSTOMER = "crm.public.customer"
SCALE = ["public", "internal", "confidential", "restricted"]


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def command(kind, data, command_id=None):
    return {"version": 1, "commandId": command_id or str(uuid4()), "kind": kind, "data": data}


def send(service, kind, data, actor="classifier", command_id=None):
    return service.request("POST", REGISTRY, actor, json=command(kind, data, command_id))


def scale(labels=SCALE, reason="Governance policy GP-7"):
    return {"labels": list(labels), "reason": reason}


def override(classification, name=CUSTOMER, reason="Holds postcodes"):
    return {"namespace": NAMESPACE, "name": name, "classification": classification, "reason": reason}


def recorded(service, kind, data, actor="classifier"):
    response = send(service, kind, data, actor)
    assert response.status_code == 201, response.text
    return response.json()


def registry_at(service, checkpoint):
    with service.store.connect() as connection, connection.cursor() as cursor:
        return load_classification_registry(cursor, checkpoint)


def head(service):
    with service.store.connect() as connection:
        return connection.execute("SELECT position FROM ledger_head").fetchone()["position"]


@pytest.mark.parametrize("kind,data,path", [
    ("set_classification_scale", scale([]), "/data/labels"),
    ("set_classification_scale", scale(["Restricted", " restricted "]), "/data"),
    ("set_classification_scale", scale(["public", "   "]), "/data/labels/1"),
    ("set_classification_scale", {"labels": SCALE}, "/data/reason"),
    ("set_classification_scale", {**scale(), "effectiveAt": END}, "/data/effectiveAt"),
    ("set_dataset_classification", {"namespace": NAMESPACE, "name": CUSTOMER, "reason": "r"}, "/data/classification"),
    ("set_dataset_classification", override(" "), "/data/classification"),
    ("set_dataset_classification", override("restricted", name=""), "/data/name"),
    ("set_dataset_classification", override("restricted", reason=""), "/data/reason"),
    ("set_dataset_classification", {**override("restricted"), "field": "email"}, "/data/field"),
], ids=["no-labels", "repeated-label", "blank-label", "no-reason", "unknown-field", "no-classification",
        "blank-classification", "no-name", "blank-reason", "field-override"])
def test_a_command_that_does_not_match_its_contract_is_refused_and_records_nothing(service, kind, data, path):
    before = head(service)
    response = send(service, kind, data)
    assert (response.status_code, response.json()["code"], response.json()["path"]) == (422, "invalid_request", path)
    assert head(service) == before


@pytest.mark.parametrize("kind,data", [("set_classification_scale", scale()),
                                       ("set_dataset_classification", override("restricted"))])
def test_only_classification_write_may_set_the_list_or_an_override(service, kind, data):
    # Neither the operator's registry grant nor the provider's contract grant covers classification.
    for actor in ("operator", "provider"):
        response = send(service, kind, data, actor)
        assert (response.status_code, response.json()["code"]) == (403, "forbidden")
    assert send(service, kind, data).status_code == 201
    # The grant covers only classification commands.
    refused = send(service, "register_endpoint", endpoint("store://crm"))
    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")


def test_a_later_list_replaces_the_earlier_one_and_each_keeps_its_provenance(service, openapi_contract):
    first = recorded(service, "set_classification_scale", scale(["public", "restricted"], reason="Initial policy"))
    second = recorded(service, "set_classification_scale", scale())
    validator = _component_validator(openapi_contract, "RegistryCommand")
    validator.validate(command("set_classification_scale", scale()))

    earlier, later = registry_at(service, first["checkpoint"]), registry_at(service, second["checkpoint"])
    assert earlier.scale.data["labels"] == ["public", "restricted"]
    assert earlier.scale.provenance() == {"receiptId": first["receiptId"], "checkpoint": first["checkpoint"],
                                          "receivedAt": first["receivedAt"], "subject": "classifier",
                                          "reason": "Initial policy"}
    assert later.scale.data["labels"] == SCALE and later.scale.receipt_id == second["receiptId"]
    # A checkpoint before the first list has none.
    assert registry_at(service, first["checkpoint"] - 1).scale is None


def test_an_override_is_replaced_or_cleared_and_every_change_is_kept(service, openapi_contract):
    validator = _component_validator(openapi_contract, "RegistryCommand")
    for data in (override("restricted"), override(None)):
        validator.validate(command("set_dataset_classification", data))

    restricted = recorded(service, "set_dataset_classification", override("restricted"))
    other = recorded(service, "set_dataset_classification", override("internal", name="crm.public.orders"))
    confidential = recorded(service, "set_dataset_classification", override("Confidential", reason="Postcodes removed"))
    cleared = recorded(service, "set_dataset_classification", override(None, reason="Contract now classifies it"))

    at = registry_at(service, confidential["checkpoint"])
    assert at.override(NAMESPACE, CUSTOMER).data["classification"] == "Confidential"
    assert at.override(NAMESPACE, CUSTOMER).provenance()["reason"] == "Postcodes removed"
    assert registry_at(service, restricted["checkpoint"]).override(NAMESPACE, CUSTOMER).receipt_id == restricted["receiptId"]

    now = registry_at(service, cleared["checkpoint"])
    assert now.override(NAMESPACE, CUSTOMER) is None
    assert now.override(NAMESPACE, "crm.public.orders").receipt_id == other["receiptId"]
    assert [item.receipt_id for item in now.history[NAMESPACE, CUSTOMER]] == [
        restricted["receiptId"], confidential["receiptId"], cleared["receiptId"]]
    assert now.history[NAMESPACE, CUSTOMER][-1].provenance()["reason"] == "Contract now classifies it"

    # Clearing a dataset without an override names nothing to clear, so it is refused and recorded nowhere.
    before = head(service)
    refused = send(service, "set_dataset_classification", override(None))
    assert (refused.status_code, refused.json()["code"], refused.json()["path"]) == (
        422, "classification_override_not_found", "/data/classification")
    assert head(service) == before


def test_a_retry_returns_the_original_receipt_and_a_changed_retry_conflicts(service):
    first = send(service, "set_dataset_classification", override("restricted"), command_id="classify-customer")
    again = send(service, "set_dataset_classification", override("restricted"), command_id="classify-customer")
    changed = send(service, "set_dataset_classification", override("public"), command_id="classify-customer")
    assert (first.status_code, again.status_code, again.json()) == (201, 200, first.json())
    assert (changed.status_code, changed.json()["code"]) == (409, "command_conflict")
    assert first.json()["resourceId"] == CUSTOMER


def test_projection_and_a_rebuild_pass_over_classification_commands(service):
    recorded(service, "set_classification_scale", scale())
    last = recorded(service, "set_dataset_classification", override("restricted"))
    service.advance()
    with service.store.connect() as connection:
        assert connection.execute("SELECT position FROM projection_checkpoint").fetchone()["position"] == last["checkpoint"]
    assert rebuild(service)["matchesActive"] is True
