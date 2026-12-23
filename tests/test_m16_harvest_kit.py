"""M16 step 3: the harvester kit, against the service with a scripted platform.

A harvester sends one COMPLETE event per consumer and period, waits for every receipt, then checkpoints the period. It
reads only final periods. A failure past the failure time, lost history and changed history each become a gap, and a
later complete read repairs a gap that reading again can repair. Reading a period again changes nothing.
"""

import json

from fastapi.testclient import TestClient
import pytest

from glineage.harvest import Config, Harvester, State, Unavailable, consumer_name, events, period_start, summarize
from glineage.harvest.kit import HarvestError, IDENTITIES
from harvest_support import (
    CUSTOMER, DASHBOARD, DATASETS, JOBS, ORDERS, SCOPE, WAREHOUSE, ScriptedPlatform, agree, at, caller, config,
    configure, harvester, later, ledger, principals, query,
)
from test_m1_service import OBSERVATIONS, Harness


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, principals())
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


HOUR = [query("q1", "08:05", tag="finance-dashboard"), query("q2", "08:40", tag="finance-dashboard",
                                                               tables=((CUSTOMER, ("ID",)), (ORDERS, ("TOTAL",)))),
        query("q3", "08:50", user="ANALYST")]


# Summaries and events, without a service.

def test_consumers_are_named_by_the_first_identity_the_order_finds():
    read = query("q", "08:00", tag="  finance-dashboard ", role="BI", user="LOOKER_SVC")
    assert consumer_name(read, IDENTITIES) == "tag:finance-dashboard"
    assert consumer_name(read, ("role", "user")) == "role:BI"
    assert consumer_name(query("q", "08:00", user=None), IDENTITIES) == "unidentified"


def test_a_summary_counts_distinct_queries_and_joins_their_columns():
    summary = summarize([*HOUR, HOUR[0]], IDENTITIES)
    dashboard = summary["tag:finance-dashboard"]
    assert {key: (sorted(value["columns"]), len(value["queries"])) for key, value in dashboard["datasets"].items()} == {
        (DATASETS, CUSTOMER): (["ID", "SEGMENT"], 2), (DATASETS, ORDERS): (["TOTAL"], 1)}
    assert set(summary) == {"tag:finance-dashboard", "user:ANALYST"}


def test_events_are_one_complete_run_per_consumer_with_columns_and_counts(tmp_path):
    settings = config(tmp_path)
    documents = events(settings, ScriptedPlatform(), at("08:00"), at("09:00"), HOUR)
    assert [item["job"]["name"] for item in documents] == ["tag:finance-dashboard", "user:ANALYST"]
    dashboard = documents[0]
    assert (dashboard["eventType"], dashboard["eventTime"], dashboard["job"]["namespace"]) == (
        "COMPLETE", "2026-11-23T08:00:00Z", JOBS)
    assert dashboard["job"]["facets"]["jobType"]["processingType"] == "BATCH"
    customer = dashboard["inputs"][0]
    assert [field["name"] for field in customer["facets"]["schema"]["fields"]] == ["ID", "SEGMENT"]
    share = customer["inputFacets"]["glineage_share"]
    assert (share["period"], share["readCount"]) == ({"start": "2026-11-23T08:00:00Z", "end": "2026-11-23T09:00:00Z"}, 2)
    # Only what identifies the reads leaves the platform: no query IDs, and no query text.
    assert "q1" not in json.dumps(documents)
    # The same period gives the same runs.
    again = events(settings, ScriptedPlatform(), at("08:00"), at("09:00"), list(reversed(HOUR)))
    assert again == documents


def test_a_consumer_s_large_period_splits_into_runs_that_each_fit(tmp_path):
    settings = config(tmp_path, maxEventBytes=4096)
    tables = tuple((f"CRM.PUBLIC.T{index:03}", ("A", "B", "C")) for index in range(60))
    documents = events(settings, ScriptedPlatform(), at("08:00"), at("09:00"),
                       [query("q", "08:10", tag="finance-dashboard", tables=tables)])
    assert len(documents) > 1
    assert all(len(json.dumps(item, separators=(",", ":")).encode()) <= 4096 for item in documents)
    assert [entry["name"] for item in documents for entry in item["inputs"]] == [name for name, _ in tables]
    assert len({item["run"]["runId"] for item in documents}) == len(documents)


def test_the_configuration_is_validated(tmp_path):
    base = {"kind": "file", "scopeId": SCOPE, "namespace": JOBS, "start": "2026-11-23T08:00:00Z", "state": "s.json"}
    loaded = Config.from_document(base, base=tmp_path)
    assert (loaded.period_seconds, loaded.state, loaded.consumer) == (3600, tmp_path / "s.json", IDENTITIES)
    for change in ({"periodSeconds": 7000}, {"start": "yesterday"}, {"consumer": ["email"]}, {"token": "x"}):
        with pytest.raises(ValueError):
            Config.from_document({**base, **change}, base=tmp_path)
    assert period_start(at("08:59"), 3600) == at("08:00")


def test_state_saves_atomically_and_belongs_to_one_scope(tmp_path):
    settings = config(tmp_path)
    state = State.load(settings)
    assert state.cursor == at("08:00")
    state.cursor = at("10:00")
    state.save(settings.state)
    assert State.load(settings).cursor == at("10:00")
    assert [path.name for path in tmp_path.iterdir()] == ["state.json"]
    with pytest.raises(HarvestError):
        State.load(config(tmp_path, scopeId="another"))


def test_the_minimum_heartbeat_adds_the_latency_margin_period_and_poll(tmp_path):
    kit = Harvester(config(tmp_path, marginSeconds=900), ScriptedPlatform(latency=10800), lambda *_: (200, {}))
    assert kit.minimum_heartbeat_seconds == 10800 + 900 + 3600 + 900


# Against the service.

integration = pytest.mark.integration


def run_events(service):
    return [entry for entry in ledger(service) if entry[0] == "run_event"]


@integration
def test_a_poll_sends_each_final_period_then_checkpoints_it_after_every_receipt(service, tmp_path):
    configure(service)
    platform = ScriptedPlatform(HOUR)
    sent = []
    service.time = at("09:30")
    kit = harvester(service, platform, tmp_path, log=sent)
    state = kit.poll()
    assert state.cursor == at("09:00")
    # A heartbeat, the period's two events, then its checkpoint.
    assert [(path.rsplit("/", 1)[-1], (body or {}).get("kind") or (body or {}).get("eventType"), status)
            for path, body, status in sent] == [
        ("commands", "heartbeat", 201), ("lineage", "COMPLETE", 201), ("lineage", "COMPLETE", 201),
        ("commands", "checkpoint", 201)]
    assert sent[-1][1]["interval"] == {"start": "2026-11-23T08:00:00Z", "end": "2026-11-23T09:00:00Z"}
    service.advance()
    items = service.request("GET", OBSERVATIONS).json()["items"]
    dashboard = sorted((item["edge"]["dataset"]["name"], item.get("readCount")) for item in items
                       if item["edge"]["consumerId"] == DASHBOARD)
    assert dashboard == [(CUSTOMER, 2), (ORDERS, 1)]
    assert {item["edge"]["providerId"] for item in items} == {WAREHOUSE}


@integration
def test_reading_a_period_again_changes_nothing(service, tmp_path):
    configure(service)
    service.time = at("09:30")
    harvester(service, ScriptedPlatform(HOUR), tmp_path).poll()
    before = [entry for entry in ledger(service) if entry != ("coverage_command", "heartbeat")]
    # The state is lost, so the harvester starts again from its configured start.
    (tmp_path / "state.json").unlink()
    sent = []
    harvester(service, ScriptedPlatform(HOUR), tmp_path, log=sent).poll()
    after = [entry for entry in ledger(service) if entry != ("coverage_command", "heartbeat")]
    assert after == before
    assert [status for path, body, status in sent if (body or {}).get("kind") != "heartbeat"] == [200, 200, 200]


@integration
def test_nothing_is_read_before_the_platform_says_its_history_is_final(service, tmp_path):
    configure(service)
    platform = ScriptedPlatform(HOUR, latency=10800)
    service.time = at("11:30")
    state = harvester(service, platform, tmp_path).poll()
    assert (state.cursor, platform.requests) == (at("08:00"), [])
    later(service, hours=1)
    state = harvester(service, platform, tmp_path).poll()
    assert state.cursor == at("09:00") and platform.requests == [(at("08:00"), at("09:00"))]
    assert ("coverage_command", "checkpoint") in ledger(service)


@integration
def test_a_failing_read_waits_then_becomes_a_gap_that_a_later_read_repairs(service, tmp_path):
    configure(service)
    # The cadence window reaches back to the gap.
    agree(service, cadence=10800)
    platform = ScriptedPlatform([query("q1", "08:05", tag="finance-dashboard"),
                                 query("q2", "09:05", tag="finance-dashboard")])
    platform.failing.add(at("08:00"))
    service.time = at("10:30")
    state = harvester(service, platform, tmp_path).poll()
    assert state.cursor == at("08:00") and state.failing_since == at("10:30")
    assert ("coverage_command", "checkpoint") not in ledger(service)
    later(service, hours=1)
    state = harvester(service, platform, tmp_path).poll()
    assert state.cursor == at("11:00")
    gap, = state.gaps
    assert (gap["code"], gap["repairable"], gap["start"]) == ("history_unreadable", True, "2026-11-23T08:00:00Z")
    service.advance()
    row, = service.report(reportEnd="2026-11-23T11:30:00Z")["rows"]
    assert row["coverage"]["reasonCode"] == "coverage_gap"
    platform.failing.clear()
    later(service, minutes=15)
    state = harvester(service, platform, tmp_path).poll()
    assert state.gaps == []
    service.advance()
    row, = service.report(reportEnd="2026-11-23T11:45:00Z")["rows"]
    assert row["coverage"]["level"] == "harvested", row["coverage"]
    kinds = [command for kind, command in ledger(service) if kind == "coverage_command" and command != "heartbeat"]
    assert kinds == ["gap", "checkpoint", "checkpoint", "checkpoint", "repair"]


@integration
def test_history_the_platform_no_longer_holds_becomes_a_gap_at_once(service, tmp_path):
    configure(service)
    platform = ScriptedPlatform(HOUR)
    platform.lost_before = at("09:00")
    service.time = at("10:30")
    state = harvester(service, platform, tmp_path).poll()
    assert state.cursor == at("10:00")
    gap, = state.gaps
    assert (gap["code"], gap["repairable"]) == ("history_unavailable", False)


@integration
def test_history_that_changed_after_it_was_sent_becomes_a_gap(service, tmp_path):
    configure(service)
    service.time = at("09:30")
    harvester(service, ScriptedPlatform(HOUR), tmp_path).poll()
    (tmp_path / "state.json").unlink()
    # A read arrived later than the platform's stated latency.
    late = ScriptedPlatform([*HOUR, query("q4", "08:55", tag="finance-dashboard")])
    state = harvester(service, late, tmp_path).poll()
    gap, = state.gaps
    assert (gap["code"], gap["repairable"]) == ("history_changed", False)
    service.advance()
    rows = service.report(reportEnd="2026-11-23T09:30:00Z")["rows"]
    assert {row["coverage"]["reasonCode"] for row in rows} == {"coverage_gap"}


@integration
def test_an_unreachable_service_checkpoints_nothing(service, tmp_path):
    configure(service)
    service.time = at("09:30")

    def unreachable(*_):
        raise ConnectionRefusedError("refused")

    kit = Harvester(config(tmp_path), ScriptedPlatform(HOUR), unreachable, clock=lambda: service.time)
    with pytest.raises(Unavailable):
        kit.poll()
    assert not (tmp_path / "state.json").exists()
    assert ledger(service)[-1][0] != "coverage_command"


@integration
def test_a_refused_event_holds_the_period_then_becomes_a_gap(service, tmp_path):
    configure(service)
    service.time = at("09:30")
    # The source's job scopes don't cover this namespace, so ingest refuses the events.
    kit = harvester(service, ScriptedPlatform(HOUR), tmp_path, namespace="elsewhere")
    state = kit.poll()
    assert state.cursor == at("08:00") and state.failing_since == at("09:30")
    later(service, hours=1)
    state = harvester(service, ScriptedPlatform(HOUR), tmp_path, namespace="elsewhere").poll()
    gap, = state.gaps
    assert (gap["code"], gap["repairable"], state.cursor) == ("events_refused", True, at("10:00"))


@integration
def test_a_stopped_harvester_leaves_its_edges_silent_and_never_dormant(service, tmp_path):
    configure(service, heartbeat=7200)
    agree(service)
    platform = ScriptedPlatform([query("q1", "08:05", tag="finance-dashboard")])
    service.time = at("10:30")
    harvester(service, platform, tmp_path).poll()
    service.advance()
    live, = service.report(reportEnd="2026-11-23T10:30:00Z")["rows"]
    assert live["coverage"]["level"] == "harvested"
    # The harvester stops. Nothing it would send arrives, so nothing can show the dashboard stopped reading.
    service.time = at("16:00")
    service.advance()
    stopped, = service.report(reportEnd="2026-11-23T16:00:00Z")["rows"]
    assert (stopped["coverage"]["level"], stopped["coverage"]["reasonCode"]) == ("silent", "scope_silent")
    assert stopped["primary"] != "dormant_agreement"
    # On restart it reads the time it missed, and coverage resumes.
    state = harvester(service, platform, tmp_path).poll()
    assert state.cursor == at("16:00")
    service.advance()
    resumed, = service.report(reportEnd="2026-11-23T16:00:00Z")["rows"]
    assert resumed["coverage"]["level"] == "harvested"


@integration
def test_a_poll_reads_at_most_its_limit_of_periods(service, tmp_path):
    configure(service)
    service.time = at("20:00")
    platform = ScriptedPlatform(HOUR)
    state = harvester(service, platform, tmp_path, maxPeriodsPerPoll=3).poll()
    assert state.cursor == at("11:00") and len(platform.requests) == 3


@integration
def test_the_harvester_s_requests_hold_no_platform_credential(service, tmp_path):
    configure(service)
    service.time = at("09:30")
    sent = []
    secret = "platform-password-that-must-stay-local"
    harvester(service, ScriptedPlatform(HOUR), tmp_path, log=sent, platform={"password": secret}).poll()
    assert sent and secret not in json.dumps(sent)
    assert secret not in (tmp_path / "state.json").read_text()


@integration
def test_the_scope_must_be_the_harvester_s_own(service, tmp_path):
    configure(service)
    service.time = at("09:30")
    kit = Harvester(config(tmp_path), ScriptedPlatform(HOUR), caller(service, actor="issuer"), clock=lambda: service.time)
    with pytest.raises(HarvestError):
        kit.poll()
