"""M16 step 5: the Snowflake harvester's own behaviour, on recorded access-history rows, and live when configured.

The recorded rows in conformance/snowflake-access-history.json are what the harvester's query returns. The shared
kit tests, in test_m16_harvesters.py, run the Snowflake harvester against the service. The live test runs only when
GLINEAGE_SNOWFLAKE_CONFIG names a harvester configuration with credentials, and is skipped otherwise.
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import types

import pytest

from glineage.harvest import Config, HarvestError, HistoryUnavailable, ObjectRead, consumer_name, platform_for
from glineage.harvest.snowflake import QUERY, RETENTION, VERIFY, SnowflakePlatform


ROOT = Path(__file__).resolve().parents[1]
RECORDED = json.loads((ROOT / "conformance" / "snowflake-access-history.json").read_text(encoding="utf-8"))
SETTINGS = {"account": "ACME-ANALYTICS", "user": "GLINEAGE_HARVESTER", "role": "GLINEAGE_HARVESTER",
            "warehouse": "GLINEAGE_XS", "privateKeyFile": "keys/harvester.p8"}
START = datetime(2026, 11, 23, 8, tzinfo=timezone.utc)
NOW = datetime(2026, 11, 23, 23, tzinfo=timezone.utc)


class Connection:
    """Answers the harvester's query with recorded rows, and records what it was asked."""

    def __init__(self, rows=None, error=None):
        self.rows = RECORDED["rows"] if rows is None else rows
        self.error = error
        self.executed = []
        self.closed = False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self.error:
            raise self.error
        if sql == VERIFY:
            self.result = [("01b9a1c2-0000-7a1b-0000-000100010001",)]
            return
        start, end = (datetime.fromisoformat(params[key]) for key in ("start", "end"))
        self.result = [row for row in self.rows if start <= datetime.fromisoformat(row[1]) < end]

    def fetchall(self):
        return self.result

    def close(self):
        self.closed = True


def platform(connection=None, *, clock=lambda: NOW, **settings):
    connections = [connection or Connection()]
    made = []

    def connect():
        made.append(connections[min(len(made), len(connections) - 1)])
        return made[-1]
    result = SnowflakePlatform({**SETTINGS, **settings}, connect=connect, clock=clock)
    result.made = made
    return result


def test_the_recorded_rows_give_each_query_its_tables_and_views_and_columns():
    reads = platform(queryTagKey="node").reads(START, START + timedelta(hours=2))
    namespace = "snowflake://acme-analytics"
    assert [(read.query_id[-2:], read.at.isoformat(), read.user, read.role, read.tag, read.objects) for read in reads] == [
        ("01", "2026-11-23T08:05:12.481000+00:00", "LOOKER_SVC", "BI_READER", "finance-dashboard",
         (ObjectRead(namespace, "CRM.PUBLIC.CUSTOMER", ("ID", "SEGMENT")),)),
        ("02", "2026-11-23T08:30:40.002000+00:00", "LOOKER_SVC", "BI_READER", "finance-dashboard",
         (ObjectRead(namespace, "CRM.PUBLIC.CUSTOMER", ("ID",)), ObjectRead(namespace, "CRM.PUBLIC.ORDERS", ("TOTAL",)))),
        # dbt's JSON tag names the model under its node key. The stage it also read isn't a dataset GLineage governs.
        ("03", "2026-11-23T08:41:03.117000+00:00", "DBT_SVC", "TRANSFORMER", "model.finance.revenue",
         (ObjectRead(namespace, "CRM.PUBLIC.ORDERS", ("TOTAL",)),)),
        # A read through a view records the view, which is what the consumer named.
        ("04", "2026-11-23T08:52:59.990000+00:00", "ANALYST", "ANALYST", None,
         (ObjectRead(namespace, "CRM.REPORTING.CUSTOMER_SEGMENTS", ("SEGMENT",)),)),
        # A read that named no columns, such as SELECT COUNT(*), still reads the table.
        ("05", "2026-11-23T08:55:00+00:00", "ANALYST", "ANALYST", None,
         (ObjectRead(namespace, "CRM.PUBLIC.CUSTOMER", ()),)),
        # Query 6 read only the SNOWFLAKE database, which the harvester leaves out by default, so it isn't a read.
        ("07", "2026-11-23T09:10:00.250000+00:00", "LOOKER_SVC", "BI_READER", "finance-dashboard",
         (ObjectRead(namespace, "CRM.PUBLIC.CUSTOMER", ("ID", "EMAIL")),)),
        # The query history row hadn't arrived, or held no role: the user names the consumer.
        ("08", "2026-11-23T09:20:00+00:00", "ANALYST", None, None,
         (ObjectRead(namespace, "CRM.PUBLIC.CUSTOMER", ("ID",)),)),
    ]
    assert [consumer_name(read, ("tag", "role", "user")) for read in reads] == [
        "tag:finance-dashboard", "tag:finance-dashboard", "tag:model.finance.revenue", "role:ANALYST", "role:ANALYST",
        "tag:finance-dashboard", "user:ANALYST"]


def test_one_query_reads_one_period_and_the_bounds_are_the_period():
    connection = Connection()
    reads = platform(connection).reads(START, START + timedelta(hours=1))
    assert [read.query_id[-2:] for read in reads] == ["01", "02", "03", "04", "05"]
    (sql, params), = connection.executed
    assert sql == QUERY and params == {"start": "2026-11-23T08:00:00+00:00", "end": "2026-11-23T09:00:00+00:00"}
    # The query names the access history columns, and joins the query history only for each query's role and tag.
    for text in ("snowflake.account_usage.access_history", "direct_objects_accessed", '"objectName"',
                 '"objectDomain"', '"columnName"', "snowflake.account_usage.query_history", "q.role_name",
                 "q.query_tag"):
        assert text in QUERY


def test_a_json_tag_is_kept_whole_unless_a_key_is_named():
    reads = platform().reads(START, START + timedelta(hours=1))
    assert reads[2].tag == '{"app": "dbt", "node": "model.finance.revenue"}'
    # A JSON tag without the key, or a plain tag, falls back to the next identity, or to the plain tag.
    rows = [["q1", "2026-11-23T08:01:00+00:00", "DBT_SVC", "TRANSFORMER", '{"app": "dbt"}', "CRM.PUBLIC.ORDERS", "Table",
             "TOTAL"],
            ["q2", "2026-11-23T08:02:00+00:00", "LOOKER_SVC", "BI_READER", "finance-dashboard", "CRM.PUBLIC.ORDERS",
             "Table", "TOTAL"]]
    tagged = platform(Connection(rows), queryTagKey="node").reads(START, START + timedelta(hours=1))
    assert [(read.tag, consumer_name(read, ("tag", "role", "user"))) for read in tagged] == [
        (None, "role:TRANSFORMER"), ("finance-dashboard", "tag:finance-dashboard")]


def test_object_domains_compare_in_any_case_and_can_be_narrowed():
    rows = [["q1", "2026-11-23T08:01:00+00:00", "A", "R", None, "CRM.PUBLIC.ORDERS", "TABLE", "TOTAL"],
            ["q2", "2026-11-23T08:02:00+00:00", "A", "R", None, "CRM.PUBLIC.ORDERS_V", "VIEW", "TOTAL"],
            ["q3", "2026-11-23T08:03:00+00:00", "A", "R", None, "CRM.PUBLIC.ORDERS_MV", "Materialized view", "TOTAL"],
            ["q4", "2026-11-23T08:04:00+00:00", "A", "R", None, "CRM.PUBLIC.ORDERS_X", "EXTERNAL_TABLE", "TOTAL"],
            ["q5", "2026-11-23T08:05:00+00:00", "A", "R", None, "CRM.PUBLIC.ORDERS_S", "Stream", None],
            ["q6", "2026-11-23T08:06:00+00:00", "A", "R", None, "CRM.PUBLIC.LOOKUP", "Function", None]]
    every = platform(Connection(rows)).reads(START, START + timedelta(hours=1))
    assert [read.query_id for read in every] == ["q1", "q2", "q3", "q4"]
    tables = platform(Connection(rows), objectDomains=["table"]).reads(START, START + timedelta(hours=1))
    assert [read.query_id for read in tables] == ["q1"]
    kept = platform(Connection(rows), excludeDatabases=[]).reads(START, START + timedelta(hours=1))
    assert [read.query_id for read in kept] == ["q1", "q2", "q3", "q4"]


def test_the_snowflake_database_is_left_out_by_default_and_others_can_be():
    hour = (START, START + timedelta(hours=1))
    assert "01b9a1c2-0000-7a1b-0000-000100010006" not in {read.query_id for read in platform().reads(*hour)}
    every = platform(excludeDatabases=[]).reads(*hour)
    assert ObjectRead("snowflake://acme-analytics", "SNOWFLAKE.ACCOUNT_USAGE.LOGIN_HISTORY", ("USER_NAME",)) in {
        item for read in every for item in read.objects}
    # The setting replaces the default, so a list that leaves out SNOWFLAKE keeps its reads.
    assert {read.query_id[-2:] for read in platform(excludeDatabases=["crm"]).reads(*hour)} == {"06"}
    assert platform(excludeDatabases=["crm", "SNOWFLAKE"]).reads(*hour) == []


def test_history_older_than_retention_is_unavailable_and_not_queried():
    connection = Connection()
    lost = platform(connection, clock=lambda: START + RETENTION + timedelta(seconds=1))
    with pytest.raises(HistoryUnavailable):
        lost.reads(START, START + timedelta(hours=1))
    assert connection.executed == []
    platform(connection, clock=lambda: START + RETENTION).reads(START, START + timedelta(hours=1))
    assert len(connection.executed) == 1


def test_a_failed_query_drops_the_connection_so_the_next_read_signs_in_again():
    broken, working = Connection(error=RuntimeError("390114 (08001): Authentication token has expired")), Connection()
    harvester = platform(broken)
    harvester._connect = iter([broken, working]).__next__
    with pytest.raises(RuntimeError):
        harvester.reads(START, START + timedelta(hours=1))
    assert broken.closed
    assert len(harvester.reads(START, START + timedelta(hours=1))) == 5


def test_verify_names_the_edition_and_grant_when_history_cant_be_read():
    assert platform().verify() is None
    denied = platform(Connection(error=RuntimeError("002003 (02000): SQL compilation error: Object "
                                                    "'SNOWFLAKE.ACCOUNT_USAGE.ACCESS_HISTORY' does not exist or not "
                                                    "authorized.")))
    with pytest.raises(HarvestError, match="Enterprise edition and the SNOWFLAKE.GOVERNANCE_VIEWER database role"):
        denied.verify()


def test_the_final_history_trails_the_present_by_three_hours_and_the_margin_by_fifteen_minutes():
    snowflake = platform()
    assert (snowflake.latency_seconds, snowflake.default_margin_seconds) == (10800, 900)
    assert snowflake.final_through(NOW) == NOW - timedelta(hours=3)


@pytest.mark.parametrize("settings, message", [
    ({"account": "acme"}, "platform/account"),
    ({"warehouse": ""}, "platform/warehouse"),
    # A passphrase never sits in the configuration, only the name of the variable holding it.
    ({"privateKeyPassphrase": "secret"}, "Additional properties"),
    ({"privateKeyPassphraseEnv": "not a name"}, "platform/privateKeyPassphraseEnv"),
    ({"password": "secret"}, "Additional properties"),
])
def test_settings_are_checked_and_hold_no_secrets(settings, message):
    with pytest.raises(ValueError, match=message) as raised:
        SnowflakePlatform({**SETTINGS, **settings})
    assert "secret" not in str(raised.value)


def test_a_configuration_names_the_snowflake_kind(tmp_path):
    config = Config.from_document({"kind": "snowflake", "scopeId": "warehouse-reads", "namespace": "harvest://acme",
                                   "start": "2026-11-23T08:00:00Z", "state": "state.json", "platform": SETTINGS},
                                  base=tmp_path)
    made = platform_for(config)
    assert isinstance(made, SnowflakePlatform) and made.base == tmp_path
    assert made.namespace == "snowflake://acme-analytics"
    assert SnowflakePlatform({**SETTINGS, "namespace": "snowflake://acme-eu"}).namespace == "snowflake://acme-eu"


@pytest.fixture
def driver(monkeypatch):
    """A stand-in for snowflake-connector-python, which records the connection it was asked for."""
    calls = []
    connector = types.ModuleType("snowflake.connector")
    connector.connect = lambda **values: calls.append(values) or Connection()
    package = types.ModuleType("snowflake")
    package.connector = connector
    monkeypatch.setitem(sys.modules, "snowflake", package)
    monkeypatch.setitem(sys.modules, "snowflake.connector", connector)
    return calls


def test_it_signs_in_with_a_key_pair_and_the_passphrase_from_the_environment(driver, monkeypatch, tmp_path):
    monkeypatch.setenv("GLINEAGE_SNOWFLAKE_KEY_PASSPHRASE", "correct horse")
    snowflake = SnowflakePlatform({**SETTINGS, "privateKeyPassphraseEnv": "GLINEAGE_SNOWFLAKE_KEY_PASSPHRASE"}, tmp_path)
    snowflake.reads(START, START + timedelta(hours=1))
    values, = driver
    assert values["authenticator"] == "SNOWFLAKE_JWT"
    assert values["private_key_file"] == str(tmp_path / "keys" / "harvester.p8")
    assert values["private_key_password"] == "correct horse"
    assert (values["account"], values["user"], values["role"], values["warehouse"]) == (
        "ACME-ANALYTICS", "GLINEAGE_HARVESTER", "GLINEAGE_HARVESTER", "GLINEAGE_XS")
    assert "password" not in values
    # The harvester's own queries carry a tag, so an account's own audit can tell them apart.
    assert values["session_parameters"] == {"QUERY_TAG": "glineage-harvester", "TIMEZONE": "UTC"}


def test_a_missing_passphrase_variable_stops_the_harvester_without_naming_a_secret(driver, monkeypatch):
    monkeypatch.delenv("GLINEAGE_SNOWFLAKE_KEY_PASSPHRASE", raising=False)
    snowflake = SnowflakePlatform({**SETTINGS, "privateKeyPassphraseEnv": "GLINEAGE_SNOWFLAKE_KEY_PASSPHRASE"})
    with pytest.raises(HarvestError, match="Set GLINEAGE_SNOWFLAKE_KEY_PASSPHRASE"):
        snowflake.reads(START, START + timedelta(hours=1))
    assert driver == []


def test_without_the_driver_the_harvester_says_which_extra_installs_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "snowflake.connector", None)
    with pytest.raises(HarvestError, match=r'pip install "glineage\[snowflake\]"'):
        SnowflakePlatform(SETTINGS).verify()


LIVE = os.environ.get("GLINEAGE_SNOWFLAKE_CONFIG")


@pytest.mark.skipif(not LIVE, reason="Set GLINEAGE_SNOWFLAKE_CONFIG to a Snowflake harvester configuration to run it")
def test_live_the_account_s_history_reads_and_gives_valid_events():
    """Reads the latest final hour of a real account, and checks the events it gives. Nothing is sent."""
    from glineage.harvest import events, period_start

    config = Config.load(Path(LIVE))
    snowflake = platform_for(config)
    try:
        snowflake.verify()
        end = period_start(snowflake.final_through(datetime.now(timezone.utc)), 3600)
        start = end - timedelta(hours=1)
        reads = snowflake.reads(start, end)
        documents = events(config, snowflake, start, end, reads)
    finally:
        snowflake.close()
    assert all(start <= read.at < end and read.objects for read in reads)
    assert all(item.namespace == snowflake.namespace and item.name.count(".") >= 2
               for read in reads for item in read.objects)
    assert len({document["run"]["runId"] for document in documents}) == len(documents)


def test_the_examples_load_and_the_setup_script_grants_one_read_only_role():
    examples = ROOT / "examples" / "harvest"
    snowflake = platform_for(Config.load(examples / "snowflake-harvester.json"))
    assert isinstance(snowflake, SnowflakePlatform) and snowflake.namespace == "snowflake://acme-analytics"
    file = Config.load(examples / "file-harvester.json")
    assert platform_for(file).final_through(NOW) == datetime(2026, 11, 23, 10, tzinfo=timezone.utc)
    script = (examples / "snowflake-setup.sql").read_text(encoding="utf-8")
    grants = [line.strip() for line in script.splitlines() if line.startswith("GRANT")]
    assert grants == ["GRANT DATABASE ROLE SNOWFLAKE.GOVERNANCE_VIEWER TO ROLE GLINEAGE_HARVESTER;",
                      "GRANT USAGE ON WAREHOUSE GLINEAGE_XS TO ROLE GLINEAGE_HARVESTER;",
                      "GRANT ROLE GLINEAGE_HARVESTER TO USER GLINEAGE_HARVESTER;"]
    statements = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("--")).upper()
    # The user signs in with its key alone.
    assert "TYPE = SERVICE" in statements and "RSA_PUBLIC_KEY" in statements and "PASSWORD" not in statements
