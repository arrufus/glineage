"""M15 step 1: registering policies, reading them, and checking them against issued reports and previews.

The M14 boundary case gives the report: an outbound gateway takes a confidential dataset with no agreement, an
outbound flow runs under an agreement, and an inbound landing zone feeds billing. No monitor covers any of them.
"""

from datetime import datetime
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from conftest import CONFORMANCE
from test_api_and_conformance import _component_validator
from test_m1_service import LINEAGE, REGISTRY, Harness, authentication


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["report:issue"]},
    "governance": {"permissions": ["policy:write", "graph:read"]},
    "maintainer": {"permissions": ["projection:rebuild"]},
}
CASE = CONFORMANCE / "boundary-transfers.case.json"
CHECKS = "/api/v1/policy-checks"
POLICIES = "/api/v1/policies"
END = "2026-11-23T12:00:00Z"
ACME = "boundary://acme-sftp"
POLICY = {
    "policyId": "outbound-governance", "policyVersion": 1, "title": "What leaves the enterprise is governed",
    "description": "Classified data may leave only under an active agreement, and monitors cover half the edges.",
    "environments": ["production"], "unknown": "fail",
    "rules": [
        {"ruleId": "no-undeclared-confidential-outbound", "kind": "no_findings",
         "codes": ["undeclared_flow", "expired_but_flowing"], "minimumClassification": "confidential",
         "boundary": "outbound"},
        {"ruleId": "edge-coverage", "kind": "edge_coverage", "minimum": 0.5},
        {"ruleId": "current-pins", "kind": "current_pins", "maxDays": 30},
        {"ruleId": "outbound-authority", "kind": "outbound_authority", "minimumClassification": "confidential"},
    ],
}


def _validator(name):
    from test_m13_checks import _CONTRACT
    return _component_validator(_CONTRACT, name)


RESULT, LIST, ERROR = (_validator(name) for name in ("PolicyCheckResult", "PolicyList", "Error"))


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        case = json.loads(CASE.read_text(encoding="utf-8"))
        paths = {"registry": REGISTRY, "ingest": LINEAGE}
        for step in case["steps"]:
            if step["op"] in paths:
                harness.time = datetime.fromisoformat(step["at"])
                response = harness.request("POST", paths[step["op"]], step["actor"], json=step["payload"])
                assert response.status_code == step["expect"]["status"], response.text
        harness.time = datetime.fromisoformat(END)
        harness.advance()
        yield harness


def register(service, document=POLICY, actor="governance", expected=201, command_id=None):
    response = service.request("POST", REGISTRY, actor, json={
        "version": 1, "commandId": command_id or str(uuid4()), "kind": "register_policy", "data": document})
    assert response.status_code == expected, response.text
    return response.json()


def check(service, expected=200, actor="reader", **body):
    response = service.request("POST", CHECKS, actor, json=body)
    assert response.status_code == expected, response.text
    (RESULT if expected == 200 else ERROR).validate(response.json())
    return response.json()


def issue(service):
    response = service.request("POST", "/api/v1/reports", "issuer", json={"reportEnd": END})
    assert response.status_code == 201, response.text
    return response.json()["reportId"]


def by_rule(result):
    return {item["ruleId"]: item for item in result["rules"]}


def test_registering_a_policy_needs_policy_write_and_a_version_keeps_its_first_document(service):
    response = service.request("POST", REGISTRY, "operator", json={
        "version": 1, "commandId": str(uuid4()), "kind": "register_policy", "data": POLICY})
    assert response.status_code == 403 and response.json()["code"] == "forbidden"
    first = register(service)
    assert (first["resourceId"], first["revisionId"]) == ("outbound-governance", "1")
    # The same document under a new command ID is a retry, as a contract version's is.
    assert register(service, expected=200) == first
    changed = register(service, {**POLICY, "title": "Changed"}, expected=409)
    assert (changed["code"], changed["path"]) == ("policy_version_conflict", "/data/policyVersion")
    register(service, {**POLICY, "policyVersion": 3})
    stale = register(service, {**POLICY, "policyVersion": 2}, expected=409)
    assert (stale["code"], stale["newestVersion"]) == ("stale_policy_version", 3)
    refused = register(service, {**POLICY, "rules": []}, expected=422)
    assert refused["path"] == "/data/rules"


def test_policies_are_listed_at_their_newest_version_with_every_version(service):
    register(service)
    register(service, {**POLICY, "policyVersion": 2, "title": "Second"})
    register(service, {**POLICY, "policyId": "test-only", "environments": ["test"]})
    listed = service.request("GET", POLICIES).json()
    LIST.validate(listed)
    assert [(item["document"]["policyId"], item["document"]["policyVersion"], item["versions"])
            for item in listed["items"]] == [("outbound-governance", 2, [1, 2]), ("test-only", 1, [1])]
    assert listed["items"][0]["registration"]["subject"] == "governance"
    one = service.request("GET", POLICIES, params={"policyId": "outbound-governance", "policyVersion": 1}).json()
    assert [item["document"]["title"] for item in one["items"]] == [POLICY["title"]]
    production = service.request("GET", POLICIES, params={"environment": "production"}).json()
    assert [item["document"]["policyId"] for item in production["items"]] == ["outbound-governance"]
    assert service.request("GET", POLICIES, params={"policyId": "missing"}).status_code == 404
    assert service.request("GET", POLICIES, params={"policyId": "test-only", "policyVersion": 2}).status_code == 404
    assert service.request("GET", POLICIES, params={"policyVersion": 1}).status_code == 422
    assert service.request("GET", POLICIES, "producer").status_code == 403


def test_the_policy_fails_on_the_classified_outbound_flow_with_no_agreement(service):
    receipt = register(service)
    report_id = issue(service)
    result = check(service, policyId="outbound-governance", reportId=report_id)
    assert result["outcome"] == "fail" and result["counts"] == {"pass": 1, "fail": 3, "unknown": 0}
    assert result["policy"] == {"policyId": "outbound-governance", "policyVersion": 1, "title": POLICY["title"],
                                "unknown": "fail", "source": "registered", "registration": {
                                    "receiptId": receipt["receiptId"], "checkpoint": receipt["checkpoint"],
                                    "receivedAt": receipt["receivedAt"], "subject": "governance"}}
    assert result["report"]["reportId"] == report_id and result["report"]["issuedBy"] == "issuer"
    rules = by_rule(result)
    undeclared = rules["no-undeclared-confidential-outbound"]
    assert [item["edge"]["consumerId"] for item in undeclared["items"]] == [ACME]
    assert undeclared["items"][0]["classification"] == "confidential" and len(undeclared["items"][0]["findingIds"]) == 1
    assert [item["edge"]["consumerId"] for item in rules["outbound-authority"]["items"]] == [ACME]
    assert rules["edge-coverage"]["coverage"] == {"total": 3, "instrumented": 0, "harvested": 0, "silent": 0, "unobserved": 3,
                                                "share": 0}
    assert rules["current-pins"]["result"] == "pass"


def test_a_preview_and_an_inline_document_give_the_registered_policy_s_results(service):
    register(service)
    issued = check(service, policyId="outbound-governance", reportId=issue(service))
    previewed = check(service, policyId="outbound-governance", preview={"reportEnd": END})
    inline = check(service, policy=POLICY, preview={"reportEnd": END})
    assert "reportId" not in previewed["report"] and previewed["report"]["checkpoint"] == issued["report"]["checkpoint"]
    assert inline["policy"]["source"] == "inline" and "registration" not in inline["policy"]

    def without_ids(result):
        rules = json.loads(json.dumps(result["rules"]))
        for rule in rules:
            for item in rule["items"]:
                item.pop("findingIds", None)
        return result["outcome"], result["counts"], rules

    assert without_ids(issued) == without_ids(previewed) == without_ids(inline)


def test_unknown_counts_as_the_policy_says_when_coverage_can_t_support_a_rule(service):
    rule = {"ruleId": "no-inbound-drift", "kind": "no_findings", "codes": ["drift"], "boundary": "inbound"}
    for unknown, outcome in (("fail", "fail"), ("pass", "pass")):
        result = check(service, policy={**POLICY, "unknown": unknown, "rules": [rule]}, preview={"reportEnd": END})
        assert (result["outcome"], result["counts"]["unknown"]) == (outcome, 1)
        item = result["rules"][0]["items"][0]
        assert item["edge"]["providerId"] == "boundary://vendor-landing" and item["coverage"]["level"] == "unobserved"


def test_a_check_names_one_policy_and_one_report_that_exist_and_apply(service):
    register(service)
    report_id = issue(service)
    assert check(service, 422, policy={**POLICY, "environments": ["test"]}, reportId=report_id)["code"] == (
        "policy_not_applicable")
    assert check(service, 404, policyId="missing", reportId=report_id)["code"] == "policy_not_found"
    assert check(service, 404, policyId="outbound-governance", policyVersion=2, reportId=report_id)["code"] == (
        "policy_not_found")
    assert check(service, 404, policyId="outbound-governance", reportId=str(uuid4()))["code"] == "report_not_found"
    assert check(service, 404, policyId="outbound-governance", scheduleId="daily")["code"] == "schedule_not_found"
    refused = check(service, 422, policy={**POLICY, "rules": [{"ruleId": "x", "kind": "edge_coverage", "minimum": 2}]},
                    reportId=report_id)
    assert refused["path"] == "/policy/rules/0/edge_coverage/minimum"
    for body in ({"policyId": "outbound-governance", "policy": POLICY, "reportId": report_id},
                 {"policyId": "outbound-governance"}, {"policy": POLICY, "policyVersion": 1, "reportId": report_id},
                 {"policyId": "outbound-governance", "reportId": report_id, "preview": {}},
                 {"policyId": "outbound-governance", "reportId": "not-a-uuid"}):
        assert check(service, 422, **body)["code"] == "invalid_request"
    assert service.request("POST", CHECKS, "producer", json={"policyId": "outbound-governance",
                                                            "reportId": report_id}).status_code == 403


def test_policies_change_no_projected_record_and_a_check_of_the_command_has_no_effect(service):
    command = {"version": 1, "commandId": str(uuid4()), "kind": "register_policy", "data": POLICY}
    checked = service.request("POST", "/api/v1/registry/checks", "governance", json={"commands": [command]}).json()
    _validator("RegistryCheckResult").validate(checked)
    assert [(item["outcome"], "effect" in item) for item in checked["outcomes"]] == [("accepted", False)]
    register(service)
    service.advance()
    rebuilt = service.request("POST", "/api/v1/operator/projection/rebuild", "maintainer")
    assert rebuilt.status_code == 200 and rebuilt.json()["matchesActive"] is True
