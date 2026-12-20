"""M12 step 6: the agreement import conformance case (AC-31), run through HTTP.

Case format 1 states each step's status and checkpoint, and each report row's primary finding. The runner also checks
what the format can't: what each import proposed and listed, the refusal's code, the proposals awaiting the row's
provider, and that OpenAPI declares every field they carry.
"""

from datetime import datetime
import json

from fastapi.testclient import TestClient
import psycopg
import pytest

from conftest import CONFORMANCE
from test_api_and_conformance import _component_validator
from test_m1_service import LINEAGE, REGISTRY, REPORT, Harness, authentication


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "consumer": {"permissions": ["agreement:write"], "partyIds": ["billing-team"]},
}


@pytest.fixture
def service(empty_schema):
    # ODCS is the only adapter enabled by default.
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def head(service):
    with psycopg.connect(service.dsn) as connection:
        return connection.execute("SELECT position FROM ledger_head").fetchone()[0]


def test_ac31_agreement_import_case(service, openapi_contract):
    case = json.loads(CONFORMANCE.joinpath("agreement-import.case.json").read_text(encoding="utf-8"))
    receipts = _component_validator(openapi_contract, "ImportReceipt")
    paths = {"registry": REGISTRY, "ingest": LINEAGE, "preview": REPORT}
    results = []
    for step in case["steps"]:
        service.time = datetime.fromisoformat(step["at"])
        if step["op"] == "preview":
            service.advance()
        response = service.request("POST", paths[step["op"]], step["actor"], json=step["payload"])
        expected = step["expect"]
        assert response.status_code == expected["status"], response.text
        body = response.json()
        # A refusal appends nothing, so the ledger stays at the checkpoint the case states.
        assert body.get("checkpoint", head(service)) == expected["checkpoint"]
        if step["payload"].get("kind") == "import_agreements":
            if response.status_code < 400:
                receipts.validate(body)
            results.append(body)
    usage, product, usage_again, product_again, refused = results
    assert (usage_again, product_again) == (usage, product), "a repeat returns the original receipts"
    assert [item["resourceId"] for item in usage["proposals"]] == ["duas:billing-crm-customers"]
    assert [item["resourceId"] for item in product["proposals"]] == ["odps:billing:customers"]
    assert product["notProposed"] == [{"item": {"inputPort": "rates"}, "reasonCode": "contract_not_registered",
                                       "reason": "No contract is registered under the ID the item cites"}]
    assert refused["code"] == "import_conflict"

    # The flow still awaits its provider: both proposals cover it, and each carries its document's digest.
    report = response.json()
    row, = report["rows"]
    schemas = openapi_contract["components"]["schemas"]
    assert set(row) <= set(schemas["Report"]["properties"]["rows"]["items"]["properties"])
    pending = {item["agreementId"]: item for item in row["pendingProposals"]}
    assert set(pending) == {"duas:billing-crm-customers", "odps:billing:customers"}
    for item in pending.values():
        _component_validator(openapi_contract, "PendingProposal").validate(item)
        assert item["origin"]["kind"] == "import" and item["origin"]["digest"].startswith("sha256:")
    assert pending["odps:billing:customers"]["origin"]["contractPin"] == "document"
    assert pending["duas:billing-crm-customers"]["origin"]["contractPin"] == "newest_registered"
