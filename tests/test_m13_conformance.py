"""M13 step 6: the check route against the conformance cases' registry steps, run through HTTP.

Case format 1 can't express a check, so the runner checks each registry step before sending it, as the step's actor.
The check must give the outcome sending then gives, in a response OpenAPI declares, and must leave the ledger head
where it was. The cases cover contracts, classification, agreements, imports, a replayed command and a refusal.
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
CHECKS = "/api/v1/registry/checks"
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "consumer": {"permissions": ["agreement:write"], "partyIds": ["billing-team"]},
    "classifier": {"permissions": ["classification:write"]},
}
CASES = ("schema-drift", "out-of-scope-attributes", "classification", "contract-adoption", "agreement-import")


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


@pytest.mark.parametrize("name", CASES)
def test_a_check_of_each_registry_step_gives_the_outcome_sending_gives(service, openapi_contract, name):
    case = json.loads(CONFORMANCE.joinpath(f"{name}.case.json").read_text(encoding="utf-8"))
    results = _component_validator(openapi_contract, "RegistryCheckResult")
    paths = {"registry": REGISTRY, "ingest": LINEAGE, "preview": REPORT}
    outcomes = set()
    for step in case["steps"]:
        service.time = datetime.fromisoformat(step["at"])
        if step["op"] == "preview":
            service.advance()
        checked = None
        if step["op"] == "registry":
            before = head(service)
            response = service.request("POST", CHECKS, step["actor"], json={"commands": [step["payload"]]})
            assert response.status_code == 200, response.text
            checked = response.json()
            results.validate(checked)
            assert head(service) == before == checked["ledgerHead"]
            outcome, = checked["outcomes"]
            # The document is checked as it stands, so the check returns it unchanged, with the case's own ID.
            assert outcome["command"] == step["payload"]
        response = service.request("POST", paths[step["op"]], step["actor"], json=step["payload"])
        expected = step["expect"]
        assert response.status_code == expected["status"], response.text
        if checked is None:
            continue
        body = response.json()
        outcomes.add(outcome["outcome"])
        if response.status_code == 201:
            assert outcome["outcome"] == "accepted"
        elif response.status_code == 200:
            assert (outcome["outcome"], outcome["receipt"]["receiptId"]) == ("already_recorded", body["receiptId"])
        else:
            assert outcome["outcome"] == "refused"
            assert {key: outcome["refusal"][key] for key in ("status", "code")} == {
                "status": response.status_code, "code": body["code"]}
    assert "accepted" in outcomes
    if name == "agreement-import":
        assert outcomes == {"accepted", "already_recorded", "refused"}
