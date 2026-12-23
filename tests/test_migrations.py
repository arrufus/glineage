from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest

from glineage import db


pytestmark = pytest.mark.integration


MIGRATIONS = ["0001_ledger.sql", "0002_ingest_projection.sql", "0003_agreements_reports.sql", "0004_projection_replay.sql",
              "0005_coverage.sql", "0006_review_fixes.sql", "0007_contract_registry.sql",
              "0008_contract_projection.sql", "0009_column_evidence.sql", "0010_source_registrations.sql",
              "0011_classification.sql", "0012_transit_keys.sql", "0013_discovery.sql",
              "0014_register_indexes.sql", "0015_policies_schedules.sql"]


def test_clean_postgres_install_and_idempotent_retry(empty_schema):
    assert db.migrate(empty_schema) == MIGRATIONS
    assert db.migrate(empty_schema) == []
    with psycopg.connect(empty_schema) as connection:
        assert connection.execute("SELECT position FROM ledger_head").fetchall() == [(0,)]
        assert connection.execute("SELECT count(*) FROM ledger_entry").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM schema_migrations").fetchone() == (len(MIGRATIONS),)
        assert connection.execute("SELECT position FROM projection_checkpoint").fetchone() == (0,)


def test_concurrent_bootstrap_is_serialized(empty_schema):
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(db.migrate, [empty_schema, empty_schema]))
    assert sorted(results) == [[], MIGRATIONS]


def test_changed_migration_is_rejected(empty_schema):
    db.migrate(empty_schema)
    with psycopg.connect(empty_schema) as connection:
        connection.execute("UPDATE schema_migrations SET checksum = 'changed'")
    with pytest.raises(ValueError, match="Applied migration changed"):
        db.migrate(empty_schema)


def test_unknown_migration_history_is_rejected(empty_schema):
    db.migrate(empty_schema)
    with psycopg.connect(empty_schema) as connection:
        connection.execute("INSERT INTO schema_migrations (name, checksum) VALUES ('9999.sql', 'changed')")
    with pytest.raises(ValueError, match="not a prefix"):
        db.migrate(empty_schema)


def test_failed_script_rolls_back_migrations_and_initial_schema(empty_schema, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_MIGRATIONS", tmp_path)
    tmp_path.joinpath("0001_good.sql").write_text("CREATE TABLE test_table (id int);", encoding="utf-8")
    tmp_path.joinpath("0002_bad.sql").write_text("CREATE INDEX ON absent_table (id);", encoding="utf-8")
    with pytest.raises(psycopg.errors.UndefinedTable):
        db.migrate(empty_schema)
    with psycopg.connect(empty_schema) as connection:
        assert connection.execute("SELECT to_regclass('test_table'), to_regclass('schema_migrations')").fetchone() == (None, None)


def test_upgrade_from_m0_ledger(empty_schema, tmp_path, monkeypatch):
    packaged = db._MIGRATIONS
    first = MIGRATIONS[0]
    tmp_path.joinpath(first).write_bytes(packaged.joinpath(first).read_bytes())
    with monkeypatch.context() as patch:
        patch.setattr(db, "_MIGRATIONS", tmp_path)
        assert db.migrate(empty_schema) == [first]
    assert db.migrate(empty_schema) == MIGRATIONS[1:]
    assert db.migrate(empty_schema) == []


def test_upgrade_preserves_m1_receipts_and_projection_checkpoint(empty_schema, tmp_path, monkeypatch):
    packaged = db._MIGRATIONS
    for script in MIGRATIONS[:2]:
        tmp_path.joinpath(script).write_bytes(packaged.joinpath(script).read_bytes())
    with monkeypatch.context() as patch:
        patch.setattr(db, "_MIGRATIONS", tmp_path)
        assert db.migrate(empty_schema) == MIGRATIONS[:2]
    receipt_id = uuid4()
    with psycopg.connect(empty_schema) as connection:
        connection.execute("INSERT INTO ledger_entry VALUES (1, 'register_endpoint', now(), '{}')")
        connection.execute("UPDATE ledger_head SET position = 1")
        connection.execute("INSERT INTO receipt (id, position, subject, status_code) VALUES (%s, 1, 'operator', 201)", (receipt_id,))
        connection.execute("UPDATE projection_checkpoint SET position = 1")
    assert db.migrate(empty_schema) == MIGRATIONS[2:]
    with psycopg.connect(empty_schema) as connection:
        assert connection.execute("SELECT id, position, revision_id FROM receipt").fetchone() == (receipt_id, 1, None)
        assert connection.execute("SELECT position FROM projection_checkpoint").fetchone() == (1,)


def test_m2_upgrade_replays_preexisting_stream_receipts_and_preserves_issued_report(empty_schema, tmp_path, monkeypatch):
    from datetime import datetime, timezone
    import json

    from psycopg import sql
    from psycopg.types.json import Jsonb

    from glineage.auth import Actor
    from glineage.models import Instant, stable_key
    from glineage.projection import project_batch
    from glineage.query import graph_page, read_evidence
    from glineage.report_history import read_report
    from glineage.storage import Store, _head
    from test_m3_service import CONSUMER, CUSTOMER, JOBS, NAMESPACE, PROVIDER, data, event
    from test_m1_service import endpoint, mapping

    packaged = db._MIGRATIONS
    for name in MIGRATIONS[:3]:
        tmp_path.joinpath(name).write_bytes(packaged.joinpath(name).read_bytes())
    with monkeypatch.context() as patch:
        patch.setattr(db, "_MIGRATIONS", tmp_path)
        assert db.migrate(empty_schema) == MIGRATIONS[:3]

    at = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
    store = Store(empty_schema, clock=lambda: at)
    operator = Actor("operator", frozenset({"registry:write"}), None)
    producer = Actor("producer", frozenset({"ingest:write"}), "airflow-fixture")
    provider = endpoint(PROVIDER)
    consumer = endpoint(CONSUMER, "application")
    commands = [
        ("register_endpoint", provider), ("register_endpoint", consumer),
        ("register_mapping", mapping("dataset", NAMESPACE, CUSTOMER, PROVIDER)),
        ("register_mapping", mapping("job", JOBS, "billing", CONSUMER)),
        ("register_source", {"sourceId": producer.source_id, "environment": "production",
                             "jobScopes": [{"namespace": JOBS, "name": "*"}],
                             "jobEndpointIds": [], "delegatedEndpointIds": []}),
    ]
    # Today's registry writer maintains ingest counters. Give it those columns while it writes the M2 ledger,
    # then remove them so the upgrade starts from the M2 schema.
    counters = ("accepted_events", "rejected_submissions")
    with psycopg.connect(empty_schema) as connection:
        for column in counters:
            connection.execute(sql.SQL("ALTER TABLE ledger_head ADD COLUMN {} bigint NOT NULL DEFAULT 0").format(sql.Identifier(column)))
    for index, (kind, document) in enumerate(commands):
        command = {"commandId": f"registry-{index}", "version": 1, "kind": kind, "data": document}
        store.register(operator, command, document, json.dumps(command))
    with psycopg.connect(empty_schema) as connection:
        for column in counters:
            connection.execute(sql.SQL("ALTER TABLE ledger_head DROP COLUMN {}").format(sql.Identifier(column)))

    update = event("11:00", kind="RUNNING", processing="STREAMING", inputs=[data(CUSTOMER)])
    run_id = update["run"]["runId"]
    run_key = stable_key(producer.source_id, JOBS, "billing", run_id)
    instant = Instant.parse(update["eventTime"])
    report_id = uuid4()
    report = {"reportId": str(report_id), "ruleVersion": "mvp-draft-1", "rows": []}

    with store.connect() as connection, connection.cursor() as cursor:
        prior = _head(cursor)
        admission = {"sourceId": producer.source_id, "runId": run_id, "jobEndpoint": {**consumer, "registered": True},
                     "sourceEnvironment": "production", "mappingCheckpoint": prior,
                     "datasets": [{"direction": "inputs", "namespace": NAMESPACE, "name": CUSTOMER,
                                   "endpoint": {**provider, "registered": True}}]}
        # The M2 ledger had no ingest counters, so this writes the entry as M2 did.
        position = cursor.execute("UPDATE ledger_head SET position = position + 1 RETURNING position").fetchone()["position"]
        receipt_id = uuid4()
        cursor.execute("INSERT INTO ledger_entry VALUES (%s, 'run_event', %s, %s)",
                       (position, at, Jsonb({"event": update, "admission": admission})))
        cursor.execute("INSERT INTO receipt (id, position, subject, source_id, status_code) VALUES (%s, %s, %s, %s, 201)",
                       (receipt_id, position, producer.subject, producer.source_id))
        cursor.execute("INSERT INTO raw_submission VALUES (%s, %s)", (receipt_id, json.dumps(update).encode()))
        original = {"receiptId": str(receipt_id), "checkpoint": position}
        cursor.execute("INSERT INTO run_identity VALUES (%s, %s, 'production', %s)",
                       (run_key, prior, Jsonb(admission["jobEndpoint"])))
        cursor.execute("INSERT INTO dataset_identity VALUES (%s, %s, %s)",
                       (run_key, stable_key(NAMESPACE, CUSTOMER), Jsonb(admission["datasets"][0]["endpoint"])))
        cursor.execute("INSERT INTO accepted_event VALUES (%s, %s, 'RUNNING', %s, %s, %s)", (
            stable_key(run_key, "RUNNING", str(instant.second), instant.fraction), run_key, instant.second,
            instant.fraction, original["checkpoint"],
        ))
        for item in (provider, consumer):
            cursor.execute(sql.SQL("INSERT INTO graph_endpoint VALUES (%s, %s, %s)"),
                           (item["endpointId"], "production", Jsonb({**item, "registered": True})))
        cursor.execute("UPDATE projection_checkpoint SET position = %s", (original["checkpoint"],))
        cursor.execute("INSERT INTO issued_report VALUES (%s, 'm2-series', %s, %s, 'issuer', %s)",
                       (report_id, original["checkpoint"], at, Jsonb(report)))

    assert db.migrate(empty_schema) == MIGRATIONS[3:]
    # No further ingest is needed. The upgraded projector reinterprets the existing committed prefix.
    assert project_batch(store) == 0
    view = graph_page(store, "observations", "production")
    assert view["checkpoint"] == original["checkpoint"]
    observed, = view["items"]
    assert observed["receipts"] == [original["receiptId"]]
    assert json.loads(read_evidence(store, original["receiptId"]))["admission"] == admission
    # A read adds finding counts, computed from the stored document, to reports issued before they existed.
    served = read_report(store, report_id, None)
    assert {key: value for key, value in served.items() if key != "findingCounts"} == report
    assert (served["findingCounts"]["rows"], served["findingCounts"]["agreementResults"]) == (0, 0)
