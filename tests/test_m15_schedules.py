"""M15 steps 3 and 4: schedules issue reports on time, by one worker, record missed and late runs, store each run's
policy results, and say what changed since the last report.

The policy case gives the evidence. An hourly schedule, registered before it, issues the reports the case's issuer
would: compliant at 11:00, an undeclared outbound flow of personal data at 12:00, and an outbound flow no monitor
covers at 13:00.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from conftest import CONFORMANCE, ROOT
from glineage import schedules
from glineage.schedules import Runner, compare
from glineage.storage import Store
from test_m15_policies import _validator
from test_m1_service import LINEAGE, REGISTRY, Harness, authentication


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["report:issue"]},
    "monitor": {"permissions": ["coverage:write"], "sourceId": "crm-monitor"},
    "governance": {"permissions": ["policy:write", "report:issue", "graph:read"]},
    "maintainer": {"permissions": ["projection:rebuild"]},
    "watcher": {"permissions": ["operator:read"]},
}
CASE = CONFORMANCE / "policy-checks.case.json"
POLICY = json.loads((ROOT / "examples" / "ci" / "policies" / "personal-data-outbound.json").read_text(encoding="utf-8"))
PATHS = {"registry": REGISTRY, "ingest": LINEAGE, "coverage": "/api/v1/coverage/commands"}
SCHEDULE = {"scheduleId": "hourly", "revision": 1, "environment": "production", "lookbackSeconds": 3600,
            "startsAt": "2026-11-23T11:00:00Z", "intervalSeconds": 3600, "settleSeconds": 300,
            "policies": ["personal-data-outbound"], "notify": []}
SCHEDULES, CHECKS = "/api/v1/schedules", "/api/v1/policy-checks"
LIST, RUNS, REPORT_POLICIES = (_validator(name) for name in ("ScheduleList", "ScheduleRunPage", "ReportPolicyResults"))


def at(clock):
    return datetime.fromisoformat(f"2026-11-23T{clock}:00+00:00")


def send(service, kind, data, actor="governance", expected=201):
    response = service.request("POST", REGISTRY, actor, json={"version": 1, "commandId": str(uuid4()), "kind": kind,
                                                              "data": data})
    assert response.status_code == expected, response.text
    return response.json()


@contextmanager
def scheduled(schema):
    """A service with the policy and the hourly schedule registered, and the case's steps left to replay."""
    harness = Harness(schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        harness.time = at("08:55")
        send(harness, "register_policy", POLICY)
        send(harness, "register_schedule", SCHEDULE)
        harness.runner = Runner(harness.store, "production", worker="worker-a")
        harness.steps = [step for step in json.loads(CASE.read_text(encoding="utf-8"))["steps"] if step["op"] != "issue"]
        yield harness


@pytest.fixture
def service(empty_schema):
    with scheduled(empty_schema) as harness:
        yield harness


def until(service, clock, run=True):
    """Replay the case's steps up to a time, then run the scheduler at that time."""
    while service.steps and datetime.fromisoformat(service.steps[0]["at"]) <= at(clock):
        step = service.steps.pop(0)
        service.time = datetime.fromisoformat(step["at"])
        response = service.request("POST", PATHS[step["op"]], step["actor"], json=step["payload"])
        assert response.status_code == step["expect"]["status"], response.text
    service.time = at(clock)
    service.advance()
    return service.runner.run_due() if run else None


def runs(service, schedule_id="hourly"):
    page = service.request("GET", f"{SCHEDULES}/{schedule_id}/runs").json()
    RUNS.validate(page)
    return {item["runAt"][11:16]: item for item in page["items"]}


def stored(service, run_at):
    with psycopg.connect(service.dsn) as connection:
        return connection.execute("SELECT result FROM schedule_run WHERE schedule_id = 'hourly' AND run_at = %s",
                                  (run_at,)).fetchone()[0]


def test_each_run_issues_its_report_as_the_schedule_and_stores_its_policy_results(service):
    assert until(service, "11:04") == 0
    assert until(service, "11:05") == 1 and until(service, "11:30") == 0
    until(service, "12:05")
    until(service, "13:05")
    found = runs(service)
    assert list(found) == ["13:00", "12:00", "11:00"]
    assert [found[key]["policies"][0]["outcome"] for key in ("11:00", "12:00", "13:00")] == ["pass", "fail", "fail"]
    assert found["13:00"]["policies"][0]["counts"] == {"pass": 2, "fail": 0, "unknown": 2}
    assert all(item["status"] == "issued" and item["late"] is False and item["delaySeconds"] == 0
               for item in found.values())
    assert found["12:00"]["previousReportId"] == found["11:00"]["reportId"]
    report = service.request("GET", f"/api/v1/reports/{found['12:00']['reportId']}").json()
    assert report["reportEnd"] == "2026-11-23T12:00:00Z" and report["request"]["lookbackSeconds"] == 3600
    with psycopg.connect(service.dsn) as connection:
        issuers = connection.execute("SELECT DISTINCT issued_by FROM issued_report").fetchall()
    assert issuers == [("schedule:hourly",)]

    listed = service.request("GET", SCHEDULES).json()
    LIST.validate(listed)
    item = listed["items"][0]
    assert (item["schedule"], item["nextRunAt"], item["lastRun"]["runAt"], item["runCounts"]) == (
        SCHEDULE, "2026-11-23T14:00:00Z", "2026-11-23T13:00:00Z", {"missed": 0, "failed": 0, "late": 0})
    assert item["registration"]["subject"] == "governance" and item["closed"] is None

    # The report overview reads the results the run stored, and checks any other report's policies when asked.
    results = service.request("GET", f"/api/v1/reports/{found['12:00']['reportId']}/policies").json()
    REPORT_POLICIES.validate(results)
    assert (results["source"], results["scheduleId"], results["results"][0]["outcome"]) == ("schedule", "hourly", "fail")
    check = service.request("POST", CHECKS, json={"policyId": "personal-data-outbound", "scheduleId": "hourly"}).json()
    assert check["report"]["reportId"] == found["13:00"]["reportId"] and check["report"]["issuedBy"] == "schedule:hourly"


def test_each_run_says_what_changed_since_the_last(service):
    for clock in ("11:05", "12:05", "13:05"):
        until(service, clock)
    first, second, third = (stored(service, at(clock))["changes"] for clock in ("11:00", "12:00", "13:00"))
    # A schedule's first report lists every finding as new.
    assert (first["new"]["count"], first["changed"]["count"], first["withdrawn"]["count"]) == (1, 0, 0)
    assert first["new"]["items"][0]["code"] == "governed_flow"
    assert [(item["code"], item["edge"]["consumerId"]) for item in second["new"]["items"]] == [
        ("undeclared_flow", "boundary://partner-api")]
    assert second["changed"]["count"] == second["withdrawn"]["count"] == 0
    # The partner flow had no movement in the third hour, so its edge left the report.
    assert [(item["code"], item["edgeInReport"]) for item in third["withdrawn"]["items"]] == [("undeclared_flow", False)]
    assert [(item["code"], item["edge"]["dataset"]["name"]) for item in third["new"]["items"]] == [
        ("governed_flow", "crm.public.orders")]


def test_a_run_keeps_the_findings_and_results_that_reading_its_report_gives(service):
    """A run checks and compares the report it has just issued without reading it back, and the next run compares
    with the findings it kept, not with its report. Both are what the stored report gives."""
    for clock in ("11:05", "12:05", "13:05"):
        until(service, clock)
    with psycopg.connect(service.dsn) as connection:
        kept = connection.execute(
            """SELECT s.findings, s.result, r.id, r.data FROM schedule_run s JOIN issued_report r ON r.id = s.report_id
                ORDER BY s.run_at""").fetchall()
    assert len(kept) == 3
    for findings, result, report_id, report in kept:
        assert findings == list(schedules.findings(report).values())
        checked = service.request("POST", CHECKS, json={"policyId": POLICY["policyId"], "reportId": str(report_id)})
        assert result["policies"] == [checked.json()]


def test_after_an_outage_older_runs_are_recorded_as_missed_and_only_the_newest_is_issued(service):
    until(service, "11:05")
    until(service, "13:06", run=False)
    service.time = at("14:07")
    assert service.runner.run_due() == 1
    found = runs(service)
    assert {key: item["status"] for key, item in found.items()} == {
        "14:00": "issued", "13:00": "missed", "12:00": "missed", "11:00": "issued"}
    assert "reportId" not in found["13:00"] and found["14:00"]["missedRuns"] == 2
    result = stored(service, at("14:00"))
    assert result["missedRuns"] == [{"runAt": "2026-11-23T12:00:00Z", "status": "missed"},
                                    {"runAt": "2026-11-23T13:00:00Z", "status": "missed"}]
    assert result["previousReportId"] == found["11:00"]["reportId"]
    assert service.request("GET", SCHEDULES).json()["items"][0]["runCounts"]["missed"] == 2


def test_a_run_issued_more_than_another_settle_time_after_it_fell_due_is_late(service):
    until(service, "11:10")
    assert runs(service)["11:00"]["late"] is False
    until(service, "12:11")
    found = runs(service)
    assert (found["12:00"]["late"], found["12:00"]["delaySeconds"]) == (True, 360)
    assert stored(service, at("12:00"))["lateRuns"] == [{"runAt": "2026-11-23T12:00:00Z", "delaySeconds": 360}]
    until(service, "13:05")
    # The next run lists the late run since the previous report, which was the late one itself.
    assert stored(service, at("13:00"))["lateRuns"] == []
    assert service.request("GET", SCHEDULES).json()["items"][0]["runCounts"]["late"] == 1


def test_two_services_on_one_database_issue_each_run_once(service):
    until(service, "11:05", run=False)
    barrier = Barrier(4)
    runners = [Runner(Store(service.dsn, clock=lambda: service.time), "production", worker=f"worker-{index}")
               for index in range(4)]

    def run(runner):
        barrier.wait()
        return runner.run_due()

    with ThreadPoolExecutor(max_workers=4) as workers:
        assert sum(workers.map(run, runners)) == 1
    with psycopg.connect(service.dsn) as connection:
        assert connection.execute("SELECT count(*) FROM issued_report").fetchone() == (1,)
        assert connection.execute("SELECT count(*), min(status) FROM schedule_run").fetchone() == (1, "issued")


def test_another_worker_takes_a_run_whose_worker_stopped_holding_its_lease(service):
    until(service, "11:05", run=False)
    with psycopg.connect(service.dsn, row_factory=psycopg.rows.dict_row) as connection, connection.cursor() as cursor:
        state = schedules.load(cursor)["hourly"]
        assert service.runner._claim(cursor, state, int(at("11:00").timestamp()), at("11:05")) is not None
    other = Runner(service.store, "production", worker="worker-b")
    service.time = at("11:14")
    assert other.run_due() == 0
    service.time = at("11:15")
    assert other.run_due() == 1
    assert runs(service)["11:00"]["status"] == "issued"

    # A claim that lapses only once a newer run falls due is abandoned, and recorded as missed.
    until(service, "12:05", run=False)
    with psycopg.connect(service.dsn, row_factory=psycopg.rows.dict_row) as connection, connection.cursor() as cursor:
        service.runner._claim(cursor, schedules.load(cursor)["hourly"], int(at("12:00").timestamp()), at("12:05"))
    until(service, "13:05", run=False)
    service.time = at("13:16")
    assert other.run_due() == 1
    found = runs(service)
    assert found["12:00"]["status"] == "missed" and found["12:00"]["error"]["code"] == "abandoned"
    assert stored(service, at("13:00"))["missedRuns"] == [{"runAt": "2026-11-23T12:00:00Z", "status": "missed"}]


def test_a_retaken_run_reuses_the_report_its_worker_issued_before_stopping(service, monkeypatch):
    until(service, "11:05", run=False)
    record = Runner._record
    monkeypatch.setattr(Runner, "_record", lambda *arguments: (_ for _ in ()).throw(SystemExit("stopped")))
    with pytest.raises(SystemExit):
        service.runner.run_due()
    monkeypatch.setattr(Runner, "_record", record)
    # More evidence arrives, so issuing again would give a second report at a later checkpoint.
    until(service, "11:20", run=False)
    service.time = at("11:20")
    assert Runner(service.store, "production", worker="worker-b").run_due() == 1
    with psycopg.connect(service.dsn) as connection:
        assert connection.execute("SELECT count(*) FROM issued_report").fetchone() == (1,)


def test_a_failed_run_is_tried_again_while_it_is_the_newest_due(service, monkeypatch):
    until(service, "11:05", run=False)
    calls = []

    def failing(*arguments):
        calls.append(arguments)
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(schedules, "issue", failing)
    assert service.runner.run_due() == 0
    found = runs(service)["11:00"]
    assert (found["status"], found["attempts"], found["error"]) == (
        "failed", 1, {"code": "internal_error", "message": "The run failed unexpectedly"})
    service.time = at("11:05") + timedelta(seconds=30)
    assert service.runner.run_due() == 0 and len(calls) == 1
    monkeypatch.undo()
    service.time = at("11:06")
    assert service.runner.run_due() == 1
    assert runs(service)["11:00"]["status"] == "issued"


def test_a_run_waits_for_the_projection_to_reach_what_was_received_before_it(service):
    until(service, "11:05", run=False)
    service.request("POST", LINEAGE, "producer", json={**service.steps[0]["payload"], "eventTime": "2026-11-23T11:04:00Z"})
    assert service.runner.run_due() == 0
    assert runs(service)["11:00"]["status"] == "claimed"
    service.advance()
    service.time = at("11:05") + timedelta(seconds=5)
    assert service.runner.run_due() == 1


def test_a_new_revision_moves_the_runs_and_a_closure_ends_them(service):
    until(service, "11:05")
    service.time = at("11:30")
    send(service, "register_schedule", {**SCHEDULE, "revision": 2, "intervalSeconds": 7200,
                                        "startsAt": "2026-11-23T12:30:00Z"})
    assert until(service, "12:05") == 0
    assert service.request("GET", SCHEDULES).json()["items"][0]["nextRunAt"] == "2026-11-23T12:30:00Z"
    assert until(service, "12:35") == 1
    send(service, "close_schedule", {"scheduleId": "hourly", "effectiveAt": "2026-11-23T14:30:00Z",
                                     "reason": "Replaced by the daily schedule"})
    service.time = at("16:00")
    assert service.runner.run_due() == 0
    document = service.request("GET", SCHEDULES).json()
    LIST.validate(document)
    listed = document["items"][0]
    assert listed["nextRunAt"] is None and listed["closed"]["effectiveAt"] == "2026-11-23T14:30:00Z"
    assert listed["closed"]["reason"] == "Replaced by the daily schedule"
    assert listed["revisions"] == [1, 2]
    assert {key: (item["revision"], item["status"]) for key, item in runs(service).items()} == {
        "12:30": (2, "issued"), "11:00": (1, "issued")}


def test_a_closed_schedule_runs_up_to_its_closure(service):
    service.time = at("10:00")
    send(service, "close_schedule", {"scheduleId": "hourly", "effectiveAt": "2026-11-23T12:00:00Z"})
    until(service, "13:05")
    assert {key: item["status"] for key, item in runs(service).items()} == {"11:00": "issued"}


def test_registering_a_schedule_needs_report_issue_and_a_revision_keeps_its_first_document(service):
    assert send(service, "register_schedule", {**SCHEDULE, "revision": 2}, actor="operator", expected=403)["code"] == (
        "forbidden")
    repeated = send(service, "register_schedule", SCHEDULE, expected=200)
    assert (repeated["resourceId"], repeated["revisionId"]) == ("hourly", "1")
    assert send(service, "register_schedule", {**SCHEDULE, "settleSeconds": 60}, expected=409)["code"] == (
        "schedule_revision_conflict")
    send(service, "register_schedule", {**SCHEDULE, "revision": 3})
    assert send(service, "register_schedule", {**SCHEDULE, "revision": 2}, expected=409)["newestRevision"] == 3
    for changes, path in (({"policies": ["missing"]}, "/data/policies/0"),
                          ({"environment": "test"}, "/data/policies/0"),
                          ({"settleSeconds": 3600}, "/data"), ({"startsAt": "2026-11-23T11:00:00.5Z"}, "/data"),
                          ({"intervalSeconds": 59}, "/data/intervalSeconds"),
                          ({"policies": ["personal-data-outbound"] * 2}, "/data")):
        refused = send(service, "register_schedule", {**SCHEDULE, "scheduleId": "other", **changes}, expected=422)
        assert refused["path"] == path, (changes, refused)
    assert send(service, "close_schedule", {"scheduleId": "missing"}, expected=404)["code"] == "schedule_not_found"
    closed = send(service, "close_schedule", {"scheduleId": "hourly"})
    assert closed["resourceId"] == "hourly"
    assert send(service, "close_schedule", {"scheduleId": "hourly"}, expected=409)["code"] == "schedule_closed"
    assert send(service, "register_schedule", {**SCHEDULE, "revision": 4}, expected=409)["code"] == "schedule_closed"
    item = service.request("GET", SCHEDULES).json()["items"][0]
    assert item["closed"]["effectiveAt"] == "2026-11-23T08:55:00Z"


def test_runs_survive_a_rebuild_and_reads_need_graph_read(service):
    until(service, "11:05")
    before = runs(service)
    rebuilt = service.request("POST", "/api/v1/operator/projection/rebuild", "maintainer").json()
    assert rebuilt["matchesActive"] is True and runs(service) == before
    assert service.request("GET", SCHEDULES, "producer").status_code == 403
    assert service.request("GET", f"{SCHEDULES}/missing/runs").status_code == 404
    assert service.request("GET", f"{SCHEDULES}/hourly/runs", params={"cursor": "yesterday"}).status_code == 422


def test_a_schedule_with_no_report_yet_gives_no_check(service):
    response = service.request("POST", CHECKS, json={"policyId": "personal-data-outbound", "scheduleId": "hourly"})
    assert response.status_code == 404 and response.json()["code"] == "scheduled_report_not_found"
    response = service.request("POST", CHECKS, json={"policyId": "personal-data-outbound", "scheduleId": "missing"})
    assert response.status_code == 404 and response.json()["code"] == "schedule_not_found"


def test_run_pages_are_newest_first_with_a_cursor(service, monkeypatch):
    monkeypatch.setattr(schedules, "_RUN_PAGE", 2)
    for clock in ("11:05", "12:05", "13:05"):
        until(service, clock)
    first = service.request("GET", f"{SCHEDULES}/hourly/runs").json()
    assert [item["runAt"][11:16] for item in first["items"]] == ["13:00", "12:00"]
    second = service.request("GET", f"{SCHEDULES}/hourly/runs", params={"cursor": first["cursor"]}).json()
    assert [item["runAt"][11:16] for item in second["items"]] == ["11:00"] and "cursor" not in second


# The comparison, against hand-built report pairs

def _row(consumer, code, reason="r", agreement=None, finding_id=None):
    return {"edge": {"providerId": "store://crm", "consumerId": consumer, "dataset": {"namespace": "n", "name": "d"}},
            "findingDetails": [{"code": code, "reason": reason, **({"id": finding_id} if finding_id else {}),
                                "observations": [{"runId": str(uuid4())}], "evidenceReceipts": [str(uuid4())]}],
            "activeAgreement": agreement}


def _report(*rows, agreements=()):
    return {"rows": list(rows), "agreementFindings": list(agreements)}


AGREEMENT = {"agreementId": "a", "revisionId": "v1", "activationReceiptId": str(uuid4())}


def test_observations_and_receipts_alone_change_nothing():
    assert compare(_report(_row("x", "drift")), _report(_row("x", "drift"))) == {
        kind: {"count": 0, "items": []} for kind in ("new", "changed", "withdrawn")}


def test_a_different_reason_or_agreement_revision_changes_a_finding():
    changed = compare(_report(_row("x", "drift", "Schema changed", AGREEMENT)),
                      _report(_row("x", "drift", "Volume changed", AGREEMENT)))["changed"]["items"]
    assert [(item["reason"], item["previous"]["reason"]) for item in changed] == [("Schema changed", "Volume changed")]
    revised = {**AGREEMENT, "revisionId": "v2"}
    changed = compare(_report(_row("x", "drift", agreement=revised)), _report(_row("x", "drift", agreement=AGREEMENT)))
    assert changed["changed"]["items"][0]["previous"]["agreement"] == {"agreementId": "a", "revisionId": "v1"}


def test_new_and_withdrawn_findings_by_subject_and_code_in_precedence_order():
    previous = _report(_row("x", "drift"), _row("y", "undeclared_flow"),
                       agreements=[{"agreement": AGREEMENT, "findingDetails": [{"code": "version_lag", "reason": "r"}]}])
    current = _report(_row("x", "undeclared_flow", finding_id="00000000-0000-4000-8000-000000000001"),
                      _row("y", "governed_flow"), _row("z", "claim_mismatch"))
    result = compare(current, previous)
    assert [(item["code"], item["edge"]["consumerId"]) for item in result["new"]["items"]] == [
        ("claim_mismatch", "z"), ("undeclared_flow", "x"), ("governed_flow", "y")]
    assert result["new"]["items"][1]["findingId"] == "00000000-0000-4000-8000-000000000001"
    withdrawn = result["withdrawn"]["items"]
    assert [(item["code"], item.get("edgeInReport")) for item in withdrawn] == [
        ("undeclared_flow", True), ("drift", True), ("version_lag", None)]
    assert withdrawn[2]["agreement"] == {"agreementId": "a", "revisionId": "v1"}


def test_the_first_report_lists_every_finding_as_new_and_lists_are_capped(monkeypatch):
    monkeypatch.setattr(schedules, "MAX_CHANGES", 3)
    result = compare(_report(*(_row(f"c{index}", "drift") for index in range(5))), None)
    assert (result["new"]["count"], len(result["new"]["items"])) == (5, 3)
