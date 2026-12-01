"""M9 step 4: reports show each row's classification, rank rows by it, and apply rule version phase2-draft-2."""

import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from glineage import reconciliation
from test_api_and_conformance import _component_validator
from test_m1_service import END, REGISTRY, REPORT, Harness, authentication, mapping, register_source
from test_m2_service import CONSUMER as BILLING, CUSTOMER as OBSERVED_NAME, NAMESPACE as WAREHOUSE, declare, get_report, issue
from test_m3_service import NAMESPACE, PROVIDER, configure, configure_transit, data, event, facet, ingest, output
from test_m7_projection import _configure
from test_m7_registration import post, registration
from test_m8_attribute_checks import observe


pytestmark = pytest.mark.integration
SCALE = ["public", "internal", "confidential", "restricted"]
TAGS = "https://openlineage.io/spec/facets/1-0-0/TagsDatasetFacet.json"
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["test-team", "crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["report:issue"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
}


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        yield harness


def classify(service, kind, data):
    response = service.request("POST", REGISTRY, "classifier", json={"version": 1, "commandId": str(uuid4()), "kind": kind,
                                                                      "data": data})
    assert response.status_code == 201, response.text
    return response.json()


def labels(service):
    return classify(service, "set_classification_scale", {"labels": SCALE, "reason": "Policy GP-7"})


def override(service, name, label, reason="Governance review", namespace=NAMESPACE):
    return classify(service, "set_dataset_classification",
                    {"namespace": namespace, "name": name, "classification": label, "reason": reason})


def contract(service, contract_id, version, *datasets, provider=PROVIDER):
    document = json.dumps({"format": "glineage-test-contract/1", "id": contract_id, "version": version,
                           "datasets": list(datasets)}, indent=2) + "\n"
    response = post(service, registration(document, providerId=provider, id=contract_id, version=version), actor="provider")
    assert response.status_code == 201, response.text
    return response.json()


def dataset(contract_name, identity, *properties, namespace=NAMESPACE):
    return {"name": contract_name, "openLineage": {"namespace": namespace, "name": identity},
            "properties": [{"name": name, "classification": label} for name, label in properties]}


def tags(label):
    return {"tags": facet(TAGS, tags=[{"key": "classification", "value": label}])}


def ranked(report):
    return [(row["edge"]["dataset"]["name"], row["classification"].get("label"), row["classification"]["rank"])
            for row in report["rows"]]


def test_ac19_the_override_applies_a_claim_is_only_checked_and_undeclared_flows_rank_by_classification(
        service, openapi_contract):
    configure(service)
    labels(service)
    contract(service, "crm-data", "1.0.0",
             dataset("orders", "crm.order", ("card", "PII")), dataset("customers", "crm.customer", ("email", "restricted")),
             dataset("accounts", "crm.account", ("iban", "internal")), dataset("zones", "crm.zone", ("code", "internal")))
    overridden = override(service, "crm.customer", "confidential", reason="Emails are hashed")
    override(service, "crm.ledger", "restricted")
    names = ("crm.account", "crm.customer", "crm.ledger", "crm.order", "crm.region", "crm.zone")
    claimed = ingest(service, event(inputs=[data(name, facets=tags("public") if name == "crm.customer" else None)
                                            for name in names]))
    service.advance()

    report = service.report()
    _component_validator(openapi_contract, "Report").validate(report)
    assert report["ruleVersion"] == "phase2-draft-2"
    # Highest rank first. A label off the list ranks above it, and ties keep edge order.
    assert ranked(report) == [("crm.order", "PII", 5), ("crm.ledger", "restricted", 4), ("crm.customer", "confidential", 3),
                              ("crm.account", "internal", 2), ("crm.zone", "internal", 2), ("crm.region", None, 0)]
    assert {row["primary"] for row in report["rows"]} == {"undeclared_flow"}
    assert (report["classificationScale"]["labels"], report["offListLabels"]) == (SCALE, ["PII"])

    customer = report["rows"][2]
    # The override applies with its provenance, and the contract still shows what it says.
    assert customer["classification"]["source"] == "override"
    assert {key: customer["classification"]["override"][key] for key in ("receiptId", "subject", "reason")} == {
        "receiptId": overridden["receiptId"], "subject": "classifier", "reason": "Emails are hashed"}
    assert customer["classification"]["contracts"][0]["label"] == "restricted"
    # The event's claim is recorded and checked, and doesn't change the classification.
    assert [(item["label"], item["receiptId"], item["status"], item["classification"])
            for item in customer["classificationClaims"]] == [("public", claimed["receiptId"], "differs", "confidential")]

    filtered = service.request("POST", REPORT, params={"finding": "undeclared_flow"}, json={"reportEnd": END}).json()
    assert ranked(filtered) == ranked(report)


def test_inferred_candidates_carry_their_classification_and_rank_by_it(service):
    configure_transit(service)
    labels(service)
    override(service, "crm.customer", "internal")
    override(service, "unmatched.customer", "restricted")
    ingest(service, event("11:15", job="relay-a", inputs=[data("crm.customer"), data("unmatched.customer")],
                          outputs=[output("final.csv")]))
    service.advance()
    report = service.report()
    assert report["rows"] == []
    assert [(item["edge"]["dataset"]["name"], item["strength"], item["classification"]["label"])
            for item in report["inferredCandidates"]] == [("unmatched.customer", "inferred", "restricted"),
                                                         ("crm.customer", "inferred", "internal")]


def test_a_classification_change_re_ranks_rows_without_revising_findings(service):
    configure(service)
    labels(service)
    override(service, "crm.order", "internal")
    ingest(service, event(inputs=[data("crm.account"), data("crm.order")]))
    service.advance()
    first = get_report(service, issue(service))
    assert [name for name, _, _ in ranked(first)] == ["crm.order", "crm.account"]

    override(service, "crm.account", "restricted")
    service.advance()
    second = get_report(service, issue(service))
    assert [name for name, _, _ in ranked(second)] == ["crm.account", "crm.order"]
    # Classification sits on the row, so each finding keeps its ID.
    ids = {report["reportId"]: {row["edge"]["dataset"]["name"]: [item["id"] for item in row["findingDetails"]]
                                for row in report["rows"]} for report in (first, second)}
    assert ids[first["reportId"]] == ids[second["reportId"]]


def test_attribute_classifications_sit_on_the_row_and_a_new_contract_version_revises_no_finding(service, airflow_events):
    _configure(service)
    service.register("register_mapping", mapping("dataset", WAREHOUSE, "billing.*", BILLING))
    contract(service, "crm-customer", "1.0.0",
             dataset("customers", OBSERVED_NAME, ("customer_id", "internal"), ("email", "restricted"), namespace=WAREHOUSE),
             provider="store://crm")
    declare(service, permittedAttributes=["customer_id"])
    observe(service, airflow_events, "2026-11-23T11:00:00Z", lineage={"customer": ["customer_id"], "contact": ["email"]})
    service.advance()
    first = get_report(service, issue(service))
    row, = first["rows"]
    assert row["findings"] == ["out_of_scope_attributes"]
    assert row["attributeClassifications"] == [{"name": "customer_id", "classification": "internal"},
                                               {"name": "email", "classification": "restricted"}]
    assert all("classification" not in item for check in row["findingDetails"][0]["attributeChecks"]
               for item in check["attributes"])

    contract(service, "crm-customer", "2.0.0",
             dataset("customers", OBSERVED_NAME, ("customer_id", "internal"), ("email", "confidential"), namespace=WAREHOUSE),
             provider="store://crm")
    service.advance()
    second = get_report(service, issue(service))
    row_after, = second["rows"]
    assert row_after["attributeClassifications"][1] == {"name": "email", "classification": "confidential"}
    assert [item["id"] for item in row_after["findingDetails"]] == [item["id"] for item in row["findingDetails"]]


def test_a_report_issued_under_phase2_draft_1_is_unchanged_and_reissuing_starts_a_new_series(service, monkeypatch):
    configure(service)
    ingest(service, event(inputs=[data("crm.account")]))
    service.advance()
    with monkeypatch.context() as patch:
        patch.setattr(reconciliation, "RULE_VERSION", "phase2-draft-1")
        earlier = issue(service)
        before = get_report(service, earlier)
    assert before["ruleVersion"] == "phase2-draft-1"
    reissued = issue(service)
    # At the same checkpoint, the same series would return the earlier report.
    assert reissued["checkpoint"] == earlier["checkpoint"] and reissued["reportId"] != earlier["reportId"]
    assert get_report(service, reissued)["ruleVersion"] == "phase2-draft-2"
    assert get_report(service, earlier) == before
