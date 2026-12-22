"""M14 step 7: the boundary conformance case, run through HTTP, and the transfer register it gives (AC-35).

Case format 1 states each step's status and checkpoint, and each report row's primary finding. It can't express a
register read, so the runner issues the case's report and then reads the transfer register, as a reviewer would: an
outbound gateway that takes a classified dataset with no agreement, an outbound flow under a data sharing agreement
cited by reference, and an inbound landing zone from a vendor.
"""

from datetime import datetime
import json

from fastapi.testclient import TestClient
import psycopg
import pytest

from conftest import CONFORMANCE
from test_m1_service import LINEAGE, REGISTRY, REPORT, Harness, authentication
from test_m10_read_apis import validate


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["report:issue"]},
}
CASE = CONFORMANCE / "boundary-transfers.case.json"


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def head(service):
    with psycopg.connect(service.dsn) as connection:
        return connection.execute("SELECT position FROM ledger_head").fetchone()[0]


def replay(service):
    """Run the case's steps, and return its report step and the report it gave."""
    case = json.loads(CASE.read_text(encoding="utf-8"))
    paths = {"registry": REGISTRY, "ingest": LINEAGE, "preview": REPORT}
    for step in case["steps"]:
        service.time = datetime.fromisoformat(step["at"])
        if step["op"] == "preview":
            service.advance()
        response = service.request("POST", paths[step["op"]], step["actor"], json=step["payload"])
        expected = step["expect"]
        assert response.status_code == expected["status"], response.text
        body = response.json()
        assert body.get("checkpoint", head(service)) == expected["checkpoint"]
    return step, body


def test_the_boundary_case_gives_its_report(service):
    step, report = replay(service)
    expected = step["expect"]["report"]
    assert [{"edge": {key: row["edge"][key] for key in ("providerId", "consumerId", "dataset")},
             "primary": row["primary"]} for row in report["rows"]] == expected["rows"]
    assert sum(len(row["observations"]) for row in report["rows"]) == expected["observationCount"]
    assert {group: {key: report["coverage"][group][key] for key in counts}
            for group, counts in expected["coverage"].items()} == expected["coverage"]


def test_ac35_the_transfer_register_lists_the_case_s_transfers_with_their_authority(service, openapi_contract):
    step, _ = replay(service)
    issued = service.request("POST", REPORT.removesuffix("/preview"), "issuer", json=step["payload"])
    assert issued.status_code == 201, issued.text
    response = service.request("GET", "/api/v1/transfers", params={"at": step["payload"]["reportEnd"]})
    assert response.status_code == 200, response.text
    register = response.json()
    validate(openapi_contract, "/api/v1/transfers", register)
    assert [(item["direction"], item["counterparty"]["name"], item["edge"]["dataset"]["name"],
             item["classification"].get("label")) for item in register["items"]] == [
        ("outbound", "Acme Bank", "crm.public.customer", "confidential"),
        ("outbound", "Partner Co", "crm.public.orders", None),
        ("inbound", "Vendor Ltd", "vendor.daily", None)]
    acme, partner, vendor = register["items"]
    assert (acme["authority"], acme["finding"]["primary"]) == ({"agreement": None, "contractReferences": []},
                                                               "undeclared_flow")
    assert partner["authority"]["agreement"]["agreementId"] == "crm-partner"
    assert partner["authority"]["contractReferences"] == [{
        "type": "DSA", "id": "partner-dsa-7", "version": "2026-03",
        "location": "https://example.com/agreements/partner-dsa-7", "digest": "sha256:" + "7" * 64,
        "status": "by_reference", "registeredVersions": []}]
    assert partner["finding"]["primary"] == "governed_flow"
    assert (vendor["boundary"]["endpointId"], vendor["internal"]["endpointId"]) == ("boundary://vendor-landing",
                                                                                   "app://billing")
    assert {item["finding"]["report"]["reportId"] for item in register["items"]} == {issued.json()["reportId"]}
