"""M8 step 6: the schema drift (AC-17) and out-of-scope attributes (AC-18) conformance cases, run through HTTP.

A case holds the requests and the facts its format can state: statuses, checkpoints and each row's primary finding.
The runner also checks what the format can't state, the checks that explain each primary finding.
"""

from datetime import datetime
import json

from fastapi.testclient import TestClient
import pytest

from conftest import CONFORMANCE
from test_api_and_conformance import _component_validator
from test_m1_service import LINEAGE, REGISTRY, REPORT, Harness, authentication
from test_m8_schema_checks import documented


pytestmark = pytest.mark.integration
PRINCIPALS = {"provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]}}
CONTRACT = CONFORMANCE.joinpath("contracts", "odcs", "customer-contract.odcs.yaml").read_text(encoding="utf-8")


@pytest.fixture
def service(empty_schema):
    # ODCS is the only adapter enabled by default.
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def run(service, name, openapi_contract):
    """Run a case's steps in order, check what it expects, and return each report."""
    case = json.loads(CONFORMANCE.joinpath(f"{name}.case.json").read_text(encoding="utf-8"))
    paths = {"registry": REGISTRY, "ingest": LINEAGE, "preview": REPORT}
    reports = []
    for step in case["steps"]:
        service.time = datetime.fromisoformat(step["at"])
        payload = step["payload"]
        if payload.get("kind") == "register_contract":
            # The case carries the ODCS conformance contract as registered, byte for byte, under the command's version.
            version = payload["data"]["version"]
            assert payload["data"]["document"] == CONTRACT.replace("\nversion: 2.1.0\n", f"\nversion: {version}\n")
        if step["op"] == "preview":
            service.advance()
        response = service.request("POST", paths[step["op"]], step["actor"], json=payload)
        expected = step["expect"]
        assert response.status_code == expected["status"], response.text
        body = response.json()
        assert body["checkpoint"] == expected["checkpoint"]
        if "report" not in expected:
            continue
        _component_validator(openapi_contract, "Report").validate(body)
        facts = expected["report"]
        assert (body["reportEnd"], body["checkpoint"]) == (facts["T"], facts["K"])
        assert [{"edge": {key: row["edge"][key] for key in ("providerId", "consumerId", "dataset")},
                 "primary": row["primary"]} for row in body["rows"]] == facts["rows"]
        assert sum(len(row["observations"]) for row in body["rows"]) == facts["observationCount"]
        assert {group: {key: body["coverage"][group][key] for key in counts}
                for group, counts in facts["coverage"].items()} == facts["coverage"]
        reports.append(body)
    return reports


def test_ac17_schema_drift_case(service, openapi_contract):
    drifted, unevidenced = run(service, "schema-drift", openapi_contract)

    row, = drifted["rows"]
    assert row["findings"] == ["drift"]
    check, = row["schemaChecks"]
    assert check["status"] == "drift"
    assert {key: check["contract"][key] for key in ("type", "id", "version", "adapter", "dataset", "join")} == {
        "type": "ODCS", "id": "crm-customer", "version": "2.1.0", "adapter": {"name": "odcs", "version": "1.0.0"},
        "dataset": "customers", "join": "derived",
    }
    assert (check["missing"], check["retyped"], check["added"]) == (
        [["email"]], [{"path": ["customer_id"], "expected": "bigint", "observed": "VARCHAR"}], [["loyalty_tier"]],
    )
    finding, = row["findingDetails"]
    assert finding["schemaChecks"] == [check]
    assert {check["schemaReceiptId"], check["contract"]["receiptId"]} <= set(finding["evidenceReceipts"])

    row, = unevidenced["rows"]
    check, = row["schemaChecks"]
    assert (check["status"], check["reasonCode"]) == ("unknown", "no_schema_evidence")
    documented(openapi_contract, "SchemaCheck", *drifted["rows"][0]["schemaChecks"], check)


def test_ac18_out_of_scope_attributes_case(service, openapi_contract):
    outside, unevidenced = run(service, "out-of-scope-attributes", openapi_contract)

    row, = outside["rows"]
    # Reading an attribute the agreement doesn't permit ranks above the schema drift on the same row.
    assert row["findings"] == ["out_of_scope_attributes", "drift"]
    check, = row["attributeChecks"]
    assert (check["status"], check["basis"], check["outOfScope"]) == ("out_of_scope", "columnLineage", ["email"])
    # address permits address.city.
    assert [item["name"] for item in check["attributes"]] == ["address.city", "customer_id", "email"]
    assert row["findingDetails"][0]["attributeChecks"] == [check]

    row, = unevidenced["rows"]
    check, = row["attributeChecks"]
    assert (check["status"], check["reasonCode"]) == ("unknown", "no_column_evidence")
    assert [item["status"] for item in row["schemaChecks"]] == ["conforms"]
    documented(openapi_contract, "AttributeCheck", *outside["rows"][0]["attributeChecks"], check)
