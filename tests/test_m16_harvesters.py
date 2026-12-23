"""M16 steps 4 and 5: the kit tests every harvester passes, against the service, for each kind of harvester (AC-38).

Each kind gives a case: a way to record history, make it final through a time, lose its start, and break it. The
tests then run the same harvest against each: the file harvester on a log, and the Snowflake harvester on the rows
its query returns, played back through a stand-in for the driver's connection.
"""

from datetime import datetime, timedelta
import json

from fastapi.testclient import TestClient
import pytest

from glineage.harvest import Harvester
from glineage.harvest.file import FilePlatform
from glineage.harvest.snowflake import QUERY, RETENTION, SnowflakePlatform
from harvest_support import (
    CUSTOMER, DASHBOARD, DATASETS, ORDERS, SCOPE, SOURCE, agree, at, caller, config, configure, ledger, principals,
    query, utc_text,
)
from test_m1_service import OBSERVATIONS, Harness


pytestmark = pytest.mark.integration


class FileCase:
    """The file harvester, reading a JSON Lines log the case writes."""

    kind = "file"

    def __init__(self, tmp_path):
        self.path = tmp_path / "access.jsonl"
        self.reads, self.final, self.available, self.broken = [], None, None, False

    def record(self, reads=None, *, final=None, available=None, broken=None):
        self.reads = self.reads if reads is None else list(reads)
        self.final = final or self.final
        self.available = available or self.available
        self.broken = self.broken if broken is None else broken
        lines = []
        if self.available:
            lines.append({"availableFrom": utc_text(self.available)})
        for read in self.reads:
            line = {"queryId": read.query_id, "at": utc_text(read.at), "objects": [
                {"namespace": item.namespace, "name": item.name, "columns": list(item.columns)} for item in read.objects]}
            line.update({key: getattr(read, key) for key in ("user", "role", "tag") if getattr(read, key)})
            lines.append(line)
        if self.final:
            lines.append({"finalThrough": utc_text(self.final)})
        text = "".join(json.dumps(line) + "\n" for line in lines)
        self.path.write_text(text + ("{not json\n" if self.broken else ""), encoding="utf-8")

    def now(self, final):
        """A clock time at which history is final through `final`."""
        return final + timedelta(minutes=20)

    def platform(self):
        return FilePlatform({"path": self.path.name}, self.path.parent)


class Recorded:
    """A stand-in for a Snowflake connection, which answers the harvester's query from rows a case keeps."""

    def __init__(self, case):
        self.case = case
        self.closed = False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        if self.case.broken:
            raise RuntimeError("000604 (57014): Statement reached its statement or warehouse timeout")
        assert sql == QUERY
        start, end = (datetime.fromisoformat(params[key]) for key in ("start", "end"))
        self.result = [row for row in self.case.rows if start <= row[1] < end]

    def fetchall(self):
        return self.result

    def close(self):
        self.closed = True


class SnowflakeCase:
    """The Snowflake harvester, on the rows its query would return for the recorded reads."""

    kind = "snowflake"

    def __init__(self, tmp_path):
        self.reads, self.final, self.available, self.broken = [], None, None, False

    def record(self, reads=None, *, final=None, available=None, broken=None):
        self.reads = self.reads if reads is None else list(reads)
        self.final = final or self.final
        self.available = available or self.available
        self.broken = self.broken if broken is None else broken

    @property
    def rows(self):
        """One row for each column a read named, or one with no column, in the query's column order."""
        return [(read.query_id, read.at, read.user, read.role, read.tag, item.name, "TABLE", column)
                for read in self.reads for item in read.objects for column in (item.columns or (None,))]

    def now(self, final):
        """Snowflake's history is final through the present less its stated latency of three hours."""
        return final + timedelta(hours=3, minutes=20)

    def platform(self):
        # The account's namespace is the one the service maps, snowflake://acme-analytics.
        settings = {"account": "ACME-ANALYTICS", "user": "GLINEAGE_HARVESTER", "role": "GLINEAGE_HARVESTER",
                    "warehouse": "GLINEAGE_XS", "privateKeyFile": "harvester.p8"}
        # History before `available` has passed Snowflake's retention.
        clock = (lambda: self.available + RETENTION) if self.available else (lambda: at("23:00"))
        return SnowflakePlatform(settings, connect=lambda: Recorded(self), clock=clock)


CASES = [FileCase, SnowflakeCase]


@pytest.fixture(params=CASES, ids=lambda case: case.kind)
def case(request, tmp_path):
    return request.param(tmp_path)


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, principals())
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def run(service, case, tmp_path, **values):
    kit = Harvester(config(tmp_path, kind=case.kind, **values), case.platform(), caller(service),
                    clock=lambda: service.time)
    return kit.poll()


HISTORY = [query("q1", "08:05", tag="finance-dashboard"),
           query("q2", "08:30", tag="finance-dashboard", tables=((CUSTOMER, ("ID",)), (ORDERS, ("TOTAL",)))),
           query("q3", "09:10", tag="finance-dashboard", tables=((CUSTOMER, ("ID", "EMAIL")),)),
           query("q4", "09:20", user="ANALYST")]


def test_ac38_a_dashboard_appears_as_a_harvested_consumer_with_the_columns_it_read(service, case, tmp_path):
    configure(service)
    agree(service)
    case.record(HISTORY, final=at("10:00"))
    service.time = case.now(at("10:00"))
    state = run(service, case, tmp_path)
    assert state.cursor == at("10:00") and state.gaps == []
    service.advance()
    observations = service.request("GET", OBSERVATIONS).json()["items"]
    dashboard = sorted((item["eventTime"], item["edge"]["dataset"]["name"], item.get("readCount"),
                        [field["name"] for field in item["deliveredForms"][0]["schema"]["fields"]])
                       for item in observations if item["edge"]["consumerId"] == DASHBOARD)
    assert dashboard == [("2026-11-23T08:00:00Z", CUSTOMER, 2, ["ID", "SEGMENT"]),
                         ("2026-11-23T08:00:00Z", ORDERS, 1, ["TOTAL"]),
                         ("2026-11-23T09:00:00Z", CUSTOMER, 1, ["EMAIL", "ID"])]
    # The report looks back over both hours. Coverage reads the agreement's cadence window, an hour.
    report = service.report(reportEnd=service.time.isoformat(), lookbackSeconds=86400)
    rows = {(row["edge"]["consumerId"], row["edge"]["dataset"]["name"]): row for row in report["rows"]}
    governed = rows[DASHBOARD, CUSTOMER]
    assert governed["coverage"]["level"] == "harvested"
    # The agreement permits ID and SEGMENT. The dashboard read EMAIL in the second hour.
    assert governed["primary"] == "out_of_scope_attributes"
    assert rows[DASHBOARD, ORDERS]["primary"] == "undeclared_flow"
    # Undeclared edges read the default lookback of a week, which a harvest from 08:00 can't cover yet.
    edges = report["coverage"]["edges"]
    assert {key: edges[key] for key in ("total", "harvested", "unobserved")} == {"total": 3, "harvested": 1,
                                                                                "unobserved": 2}


def test_reading_the_same_window_again_changes_nothing(service, case, tmp_path):
    configure(service)
    case.record(HISTORY, final=at("10:00"))
    service.time = case.now(at("10:00"))
    run(service, case, tmp_path)
    service.advance()
    before = ([entry for entry in ledger(service) if entry != ("coverage_command", "heartbeat")],
              service.report(reportEnd=service.time.isoformat())["rows"])
    (tmp_path / "state.json").unlink()
    run(service, case, tmp_path)
    service.advance()
    after = ([entry for entry in ledger(service) if entry != ("coverage_command", "heartbeat")],
             service.report(reportEnd=service.time.isoformat())["rows"])
    assert after == before


def test_nothing_is_read_or_attested_before_history_is_final(service, case, tmp_path):
    configure(service)
    case.record(HISTORY, final=at("09:00"))
    service.time = case.now(at("09:00"))
    state = run(service, case, tmp_path)
    assert state.cursor == at("09:00")
    service.advance()
    assert {item["eventTime"] for item in service.request("GET", OBSERVATIONS).json()["items"]} == {
        "2026-11-23T08:00:00Z"}


def test_history_the_platform_lost_becomes_a_gap(service, case, tmp_path):
    configure(service)
    case.record(HISTORY, final=at("10:00"), available=at("09:00"))
    service.time = case.now(at("10:00"))
    state = run(service, case, tmp_path)
    assert [(gap["start"], gap["code"]) for gap in state.gaps] == [("2026-11-23T08:00:00Z", "history_unavailable")]
    assert state.cursor == at("10:00")


def test_unreadable_history_waits_then_becomes_a_gap_that_a_complete_read_repairs(service, case, tmp_path):
    configure(service)
    # The cadence window covers both harvested hours, the first of which is the gap.
    agree(service, cadence=7200)
    case.record(HISTORY, final=at("10:00"), broken=True)
    service.time = case.now(at("10:00"))
    assert run(service, case, tmp_path).cursor == at("08:00")
    service.time += timedelta(hours=1)
    state = run(service, case, tmp_path)
    assert [gap["code"] for gap in state.gaps][:1] == ["history_unreadable"]
    case.record(broken=False)
    service.time += timedelta(minutes=15)
    state = run(service, case, tmp_path)
    assert state.gaps == []
    service.advance()
    row, = [row for row in service.report(reportEnd=service.time.isoformat())["rows"]
            if (row["edge"]["consumerId"], row["edge"]["dataset"]["name"]) == (DASHBOARD, CUSTOMER)]
    assert row["coverage"]["level"] == "harvested"


def test_history_that_changed_after_it_was_attested_becomes_a_gap(service, case, tmp_path):
    configure(service)
    case.record(HISTORY, final=at("10:00"))
    service.time = case.now(at("10:00"))
    run(service, case, tmp_path)
    (tmp_path / "state.json").unlink()
    case.record([*HISTORY, query("q5", "08:45", tag="finance-dashboard")])
    state = run(service, case, tmp_path)
    assert [(gap["start"], gap["code"]) for gap in state.gaps] == [("2026-11-23T08:00:00Z", "history_changed")]


def test_a_stopped_harvester_produces_a_gap_in_evidence_never_dormancy(service, case, tmp_path):
    configure(service, heartbeat=7200)
    agree(service)
    case.record(HISTORY[:1], final=at("10:00"))
    service.time = case.now(at("10:00"))
    run(service, case, tmp_path)
    service.time = at("18:00")
    service.advance()
    row, = [row for row in service.report(reportEnd="2026-11-23T18:00:00Z")["rows"]
            if row["edge"]["consumerId"] == DASHBOARD]
    assert row["coverage"]["level"] == "silent" and row["primary"] != "dormant_agreement"


def test_the_operator_status_gives_each_monitor_s_level(service, case, tmp_path, openapi_contract):
    from test_api_and_conformance import _component_validator

    configure(service)
    service.register("register_scope", {"scopeId": "instrumented-reads", "sourceId": SOURCE, "endpointId": DASHBOARD,
                                        "direction": "inbound", "dataset": {"namespace": DATASETS, "name": "*"},
                                        "allCounterparties": True, "effectiveFrom": "2026-11-23T00:00:00Z"})
    case.record(HISTORY, final=at("10:00"))
    service.time = case.now(at("10:00"))
    run(service, case, tmp_path)
    service.advance()
    status = service.request("GET", "/api/v1/operator/status", "watcher").json()
    _component_validator(openapi_contract, "OperatorStatus").validate(status)
    # The source's runs keep both its scopes live. A scope registered without a level is instrumented.
    assert {item["scopeId"]: (item["level"], item["status"]) for item in status["monitoring"]} == {
        SCOPE: ("harvested", "live"), "instrumented-reads": ("instrumented", "live")}
