"""M8 step 5: reports apply the current rule version, and reports issued under earlier rules stay as issued."""

from contextlib import contextmanager

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage import db, reconciliation, transit
from test_m1_service import Harness, authentication, mapping
from test_m2_service import CONSUMER, NAMESPACE, declare, flow, get_report, history, issue
from test_m3_service import REDUCE, rebuild
from test_m7_projection import _configure
from test_m8_attribute_checks import PRINCIPALS, observe
from test_m8_schema_checks import CUSTOMER_ID, EMAIL, field, register
from test_migrations import MIGRATIONS


pytestmark = pytest.mark.integration
ORDERS = "crm.public.orders"
AT = "2026-11-23T11:00:00Z"


@contextmanager
def running(dsn):
    harness = Harness(dsn, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def configure(harness):
    _configure(harness)
    harness.register("register_mapping", mapping("dataset", NAMESPACE, "billing.*", CONSUMER))


@pytest.fixture
def service(empty_schema):
    with running(empty_schema) as harness:
        configure(harness)
        harness.advance()
        yield harness


def contract_terms(service):
    """An agreement on the customer table that cites a contract and permits one attribute."""
    register(service, "2.1.0", CUSTOMER_ID, EMAIL)
    declare(service, permittedAttributes=["customer_id"],
            contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}])


def read_outside_terms(service, airflow_events):
    """A run that reads an unpermitted attribute and shows a schema without one of the contract's attributes."""
    observe(service, airflow_events, AT, lineage={"customer": ["customer_id"], "contact": ["email"]},
            schema=[field("customer_id", "bigint")])


def without_ids(row):
    """A report row without the finding IDs that issuance assigns within a series."""
    details = [{key: value for key, value in item.items() if key != "id"} for item in row["findingDetails"]]
    return {**row, "findingDetails": details}


def applied(dsn):
    with psycopg.connect(dsn) as connection:
        return [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")]


def histories(service, row):
    return [history(service, item["id"]) for item in row["findingDetails"]]


def test_ac21_issued_contract_findings_and_their_histories_survive_raw_reduction_and_rebuild(service, airflow_events):
    contract_terms(service)
    read_outside_terms(service, airflow_events)
    service.advance()
    receipt = issue(service)
    issued = get_report(service, receipt)
    assert issued["ruleVersion"] == reconciliation.RULE_VERSION
    row, = issued["rows"]
    assert row["findings"] == ["out_of_scope_attributes", "drift"]
    recorded = histories(service, row)

    assert service.request("POST", REDUCE, "maintainer", params={"before": "2026-11-24T00:00:00Z"}).json()["removed"] > 0
    assert rebuild(service)["matchesActive"] is True
    assert get_report(service, receipt) == issued
    assert histories(service, row) == recorded
    # Evaluating again finds the same contract findings, and issuing at the same checkpoint returns the same report.
    assert [without_ids(item) for item in service.report()["rows"]] == [without_ids(row)]
    assert issue(service) == receipt


def test_a_report_issued_before_m8_is_unchanged_and_reissuing_starts_a_series_under_the_new_rules(
        empty_schema, airflow_events, tmp_path, monkeypatch):
    earlier = [name for name in MIGRATIONS if name < "0009"]
    for name in earlier:
        tmp_path.joinpath(name).write_bytes(db._MIGRATIONS.joinpath(name).read_bytes())
    with monkeypatch.context() as patch:
        # The M7 schema, projection and rules: no column evidence, no contract checks and rule version mvp-draft-4.
        patch.setattr(db, "_MIGRATIONS", tmp_path)
        patch.setattr(transit, "column_evidence", lambda movements: None)
        patch.setattr(reconciliation, "RULE_VERSION", "mvp-draft-4")
        patch.setattr(reconciliation.SchemaChecks, "checks", lambda self, *args: [])
        patch.setattr(reconciliation, "attribute_check", lambda *args: None)
        with running(empty_schema) as harness:
            configure(harness)
            contract_terms(harness)
            declare(harness, "orders", names=(ORDERS,))
            read_outside_terms(harness, airflow_events)
            flow(harness, airflow_events, "2026-11-23T11:30:00Z", dataset=ORDERS)
            harness.advance()
            receipt = issue(harness)
            before = get_report(harness, receipt)
            recorded = [histories(harness, row) for row in before["rows"]]
    assert applied(empty_schema) == earlier and before["ruleVersion"] == "mvp-draft-4"
    assert [row["findings"] for row in before["rows"]] == [["governed_flow"], ["governed_flow"]]

    with running(empty_schema) as harness:
        harness.advance()
        assert applied(empty_schema) == MIGRATIONS
        assert get_report(harness, receipt) == before
        reissued = issue(harness)
        # In the same series and at the same checkpoint, issuing would return the earlier report.
        assert reissued["checkpoint"] == receipt["checkpoint"] and reissued["reportId"] != receipt["reportId"]
        after = get_report(harness, reissued)
        assert after["ruleVersion"] == reconciliation.RULE_VERSION
        customers, orders = after["rows"]
        assert customers["findings"] == ["out_of_scope_attributes", "drift"]
        # The agreement without contract terms has the same row under both rule versions.
        assert without_ids(orders) == without_ids(before["rows"][1])
        # The new series starts its own finding histories, and the earlier series' findings stay as issued.
        assert [[(len(items), "supersedesId" in items[0]) for items in histories(harness, row)] for row in after["rows"]] == [
            [(1, False), (1, False)], [(1, False)],
        ]
        assert [histories(harness, row) for row in before["rows"]] == recorded
