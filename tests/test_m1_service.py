from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from conftest import CONFORMANCE
from glineage.api import create_app
from glineage.auth import AuthConfig, Authenticator
from glineage.projection import project_batch
from glineage.query import _snapshot
from glineage.storage import Store


pytestmark = pytest.mark.integration
LINEAGE = "/api/v1/lineage"
REGISTRY = "/api/v1/registry/commands"
OBSERVATIONS = "/api/v1/observations"
ENDPOINTS = "/api/v1/endpoints"
EDGES = "/api/v1/edges"
REPORT = "/api/v1/reports/preview"
END = "2026-11-23T12:00:00Z"


def token(actor):
    return "m1-disposable-test-credential-" + actor


def headers(actor):
    return {"Authorization": f"Bearer {token(actor)}"}


def authentication(extra_principals=None):
    principals = {
        "operator": {"permissions": ["registry:write", "diagnostics:read"]},
        "reader": {"permissions": ["graph:read"]},
        "producer": {"permissions": ["ingest:write"], "sourceId": "airflow-fixture"},
        "rotated": {"permissions": ["ingest:write"], "sourceId": "airflow-fixture"},
        "other": {"permissions": ["ingest:write"], "sourceId": "other-source"},
        "monitor": {"permissions": ["coverage:write"], "sourceId": "monitor-source"},
        "steward": {"permissions": ["report:issue"]},
    }
    principals.update(extra_principals or {})
    return Authenticator(AuthConfig.model_validate({
        "mode": "development", "principals": principals, "tokens": {token(actor): actor for actor in principals},
    }))


class Harness:
    def __init__(self, dsn, auth=None, **options):
        self.dsn = dsn
        self.time = datetime.fromisoformat(END)
        self.store = Store(dsn, clock=lambda: self.time)
        self.app = create_app(dsn, auth or authentication(), run_projector=False, clock=lambda: self.time, **options)

    def request(self, method, path, actor="reader", **kwargs):
        return self.client.request(method, path, headers=headers(actor), **kwargs)

    def register(self, kind, data, command_id=None):
        response = self.request("POST", REGISTRY, "operator", json={
            "version": 1, "commandId": command_id or str(uuid4()), "kind": kind, "data": data,
        })
        assert response.status_code in (200, 201), response.text
        return response.json()

    def ingest(self, event, actor="producer"):
        return self.request("POST", LINEAGE, actor, json=event)

    def advance(self, batch_size=64):
        while project_batch(self.store, batch_size):
            pass

    def report(self, **options):
        response = self.request("POST", REPORT, json={"reportEnd": END, **options})
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture
def service(empty_schema):
    server = Harness(empty_schema)
    with TestClient(server.app) as client:
        server.client = client
        yield server


def endpoint(endpoint_id, kind="data_store", environment="production", **changes):
    return {"endpointId": endpoint_id, "endpointType": kind, "environment": environment, "partyId": "test-team", **changes}


def mapping(kind, namespace, name, endpoint_id):
    return {"entityKind": kind, "namespace": namespace, "name": name, "endpointId": endpoint_id}


def register_source(service, source_id="airflow-fixture", **changes):
    return service.register("register_source", {
        "sourceId": source_id, "environment": "production", "jobScopes": [{"namespace": "glineage-m0-airflow", "name": "*"}],
        **changes,
    })


def configure(service, *, producer_environment="production"):
    service.register("register_endpoint", endpoint("store://crm", environment=producer_environment))
    service.register("register_endpoint", endpoint("app://billing", "application"))
    service.register("register_mapping", mapping("dataset", "postgresql://warehouse", "crm.public.customer", "store://crm"))
    service.register("register_mapping", mapping("job", "glineage-m0-airflow", "glineage_m0.read_customers", "app://billing"))
    return register_source(service)


def test_browser_root_identifies_running_service(service):
    root = service.client.get("/")
    assert root.status_code == 200
    assert root.json() == {"service": "GLineage", "status": "ok"}
    assert service.client.get("/healthz").json() == {"status": "ok"}
    assert service.client.get(ENDPOINTS).status_code == 401


def test_execute_plain_airflow_conformance_through_http(service, airflow_events):
    case = json.loads(CONFORMANCE.joinpath("plain-airflow.case.json").read_text())
    for step in case["steps"]:
        service.time = datetime.fromisoformat(step["at"])
        expected = step["expect"]
        if step["op"] == "registry":
            result = service.request("POST", REGISTRY, "operator", json=step["payload"])
        elif step["op"] == "ingest":
            result = service.ingest(airflow_events[step["eventRef"]["index"]])
        else:
            pending = service.request("POST", REPORT, json=step["payload"])
            assert pending.status_code == 202
            assert pending.headers["retry-after"] == "1"
            service.advance(batch_size=1)
            result = service.request("POST", REPORT, json=step["payload"])
        assert result.status_code == expected["status"], result.text
        body = result.json()
        assert body["checkpoint"] == expected["checkpoint"]
        if "report" not in expected:
            continue
        report = expected["report"]
        assert body["reportEnd"] == report["T"]
        assert body["checkpoint"] == report["K"]
        assert body["coverage"]["lowEdgeCoverage"] is True
        for group, counts in report["coverage"].items():
            assert {key: body["coverage"][group][key] for key in counts} == counts
        assert len(body["rows"]) == len(report["rows"])
        for actual, expected_row in zip(body["rows"], report["rows"], strict=True):
            assert actual["primary"] == expected_row["primary"]
            assert {key: actual["edge"][key] for key in expected_row["edge"]} == expected_row["edge"]
            assert len(actual["evidenceReceipts"]) == 2
        observations = service.request("GET", OBSERVATIONS).json()
        assert len(observations["items"]) == report["observationCount"]
        assert observations["items"][0]["receipts"] == body["rows"][0]["evidenceReceipts"]
        assert len(service.request("GET", EDGES).json()["items"]) == 1


def test_dedup_is_source_scoped_and_compares_normalized_json(service, airflow_events):
    configure(service)
    event = airflow_events[0]
    first = service.ingest(event)
    assert first.status_code == 201
    repeat = dict(reversed(list(deepcopy(event).items())))
    repeat["eventTime"] = repeat["eventTime"].replace("+00:00", "Z")
    service.time = datetime.fromisoformat("2026-11-23T12:01:00Z")
    retry = service.ingest(repeat, "rotated")
    assert retry.status_code == 200
    assert retry.json() == first.json()

    repeat["producer"] = "https://example.org/different"
    conflict = service.ingest(repeat)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "event_conflict"
    assert conflict.json()["checkpoint"] == first.json()["checkpoint"] + 1

    register_source(service, "other-source")
    other = service.ingest(event, "other")
    assert other.status_code == 201
    assert other.json()["receiptId"] != first.json()["receiptId"]
    assert service.ingest(airflow_events[1], "other").status_code == 201
    service.advance()
    source = service.request("GET", OBSERVATIONS).json()["items"][0]
    assert source["sourceId"] == "other-source"
    assert first.json()["receiptId"] not in source["receipts"]


def test_unknown_facet_numeric_values_round_trip_and_deduplicate_exactly(service, airflow_events):
    configure(service)
    event = airflow_events[0]
    event["run"]["facets"]["other_precision"] = {
        "_producer": "https://example.org/source", "_schemaURL": "https://example.org/remote-schema", "value": "replace-me",
    }
    wire = json.dumps(event).replace('"replace-me"', "0.123456789012345678901")
    submitted = service.request("POST", LINEAGE, "producer", content=wire)
    assert submitted.status_code == 201
    equivalent = wire.replace("0.123456789012345678901", "1.23456789012345678901e-1")
    retried = service.request("POST", LINEAGE, "producer", content=equivalent)
    assert retried.status_code == 200
    assert retried.json() == submitted.json()
    evidence = service.request("GET", f"/api/v1/evidence/{submitted.json()['receiptId']}")
    assert "0.123456789012345678901" in evidence.text


def test_same_run_uuid_on_different_jobs_never_combines_dataset_metadata(service, airflow_events):
    configure(service)
    assert service.ingest(airflow_events[0]).status_code == 201
    airflow_events[1]["job"]["name"] = "another-job"
    assert service.ingest(airflow_events[1]).status_code == 201
    service.advance()
    assert service.request("GET", OBSERVATIONS).json()["items"] == []


@pytest.mark.parametrize("terminal", ["FAIL", "ABORT"])
def test_non_successful_terminal_does_not_create_share(service, airflow_events, terminal):
    configure(service)
    assert service.ingest(airflow_events[0]).status_code == 201
    service.advance()
    assert service.request("GET", OBSERVATIONS).json()["items"] == []
    airflow_events[1]["eventType"] = terminal
    attempted = service.ingest(airflow_events[1])
    assert attempted.status_code == 201
    service.advance()
    assert service.request("GET", OBSERVATIONS).json()["items"] == []
    evidence = service.request("GET", f"/api/v1/evidence/{attempted.json()['receiptId']}")
    assert evidence.json()["normalized"]["eventType"] == terminal


def test_late_start_backfills_and_conflicting_terminal_retracts_share(service, airflow_events):
    configure(service)
    assert service.ingest(airflow_events[1]).status_code == 201
    service.advance()
    assert service.request("GET", OBSERVATIONS).json()["items"] == []
    assert service.ingest(airflow_events[0]).status_code == 201
    service.advance()
    assert len(service.request("GET", OBSERVATIONS).json()["items"]) == 1
    airflow_events[1]["eventType"] = "ABORT"
    assert service.ingest(airflow_events[1]).status_code == 201
    service.advance()
    assert service.request("GET", OBSERVATIONS).json()["items"] == []


def test_output_orientation_and_self_edges(service, airflow_events):
    configure(service)
    service.register("register_mapping", mapping("dataset", "postgresql://warehouse", "crm.self", "app://billing"))
    airflow_events[0]["inputs"].append({"namespace": "postgresql://warehouse", "name": "crm.self"})
    airflow_events[1]["outputs"] = [{"namespace": "postgresql://warehouse", "name": "crm.public.customer"}]
    for event in airflow_events:
        assert service.ingest(event).status_code == 201
    service.advance()
    pairs = {(item["providerId"], item["consumerId"]) for item in service.request("GET", EDGES).json()["items"]}
    assert pairs == {("store://crm", "app://billing"), ("app://billing", "store://crm")}


def test_mapping_revision_is_anchored_and_exact_wins_over_prefix(service, airflow_events):
    configure(service)
    service.register("register_endpoint", endpoint("store://prefix"))
    service.register("register_endpoint", endpoint("store://new"))
    service.register("register_mapping", mapping("dataset", "postgresql://warehouse", "crm.*", "store://prefix"))
    assert service.ingest(airflow_events[0]).status_code == 201
    service.register("register_mapping", mapping("dataset", "postgresql://warehouse", "crm.public.customer", "store://new"))
    follow_up = deepcopy(airflow_events[1])
    follow_up["inputs"] = [{"namespace": "postgresql://warehouse", "name": "crm.late"}]
    service.register("register_mapping", mapping("dataset", "postgresql://warehouse", "crm.late", "store://new"))
    assert service.ingest(follow_up).status_code == 201
    service.advance()
    edges = service.request("GET", EDGES).json()["items"]
    assert {row["dataset"]["name"]: row["providerId"] for row in edges} == {
        "crm.public.customer": "store://crm", "crm.late": "store://prefix",
    }


def test_unmatched_locations_get_stable_different_ids(service, airflow_events):
    register_source(service)
    ids = set()
    for _ in range(2):
        events = deepcopy(airflow_events)
        run_id = str(uuid4())
        for event in events:
            event["run"]["runId"] = run_id
            assert service.ingest(event).status_code == 201
        service.advance()
        observations = service.request("GET", OBSERVATIONS).json()["items"]
        ids.add((observations[-1]["edge"]["providerId"], observations[-1]["edge"]["consumerId"]))
    endpoints = service.request("GET", ENDPOINTS).json()["items"]
    assert len(ids) == 1
    assert len(endpoints) == 2
    assert all(not item["registered"] and item["endpointId"].startswith("urn:glineage:unregistered:") for item in endpoints)


def test_changed_source_settings_recheck_scope_but_keep_the_run_environment(service, airflow_events):
    register_source(service)
    airflow_events[0]["inputs"] = []
    assert service.ingest(airflow_events[0]).status_code == 201
    airflow_events[1]["inputs"] = [{"namespace": "warehouse", "name": "new-dataset"}]
    register_source(service, environment="test", jobScopes=[])
    assert service.ingest(airflow_events[1]).status_code == 403
    register_source(service, environment="test")
    assert service.ingest(airflow_events[1]).status_code == 201
    service.advance()
    assert service.request("GET", ENDPOINTS, params={"environment": "test"}).json()["items"] == []
    assert len(service.request("GET", ENDPOINTS).json()["items"]) == 2
    edges = service.request("GET", EDGES).json()["items"]
    assert edges[0]["providerEnvironment"] == edges[0]["consumerEnvironment"] == "production"


def test_environment_filter_keeps_cross_environment_observation(service, airflow_events):
    configure(service, producer_environment="test")
    for event in airflow_events:
        assert service.ingest(event).status_code == 201
    service.advance()
    for environment in ("test", "production"):
        report = service.report(environment=environment)
        assert report["coverage"]["endpoints"]["total"] == 1
        assert report["coverage"]["edges"]["total"] == 1
        assert report["rows"][0]["edge"]["providerEnvironment"] == "test"
        assert report["rows"][0]["edge"]["consumerEnvironment"] == "production"
    assert service.report(environment="staging")["coverage"]["lowEdgeCoverage"] is None
    filtered = service.request("POST", REPORT, params={"finding": "governed_flow"}, json={}).json()
    assert filtered["rows"] == []
    assert filtered["coverage"]["edges"]["total"] == 1


def test_window_boundaries_preserve_nanosecond_instants(service, airflow_events):
    configure(service)
    airflow_events[0]["eventTime"] = "2026-11-23T11:59:59.000000009Z"
    airflow_events[1]["eventTime"] = "2026-11-23T12:00:00.000000009Z"
    for event in airflow_events:
        assert service.ingest(event).status_code == 201
    service.advance()
    for end, count in [("2026-11-23T12:00:00.000000009Z", 0), ("2026-11-23T12:00:00.000000010Z", 1)]:
        assert len(service.report(reportEnd=end, lookbackSeconds=1)["rows"]) == count
    assert len(service.report(reportEnd="2026-11-23T12:00:01.000000009Z", lookbackSeconds=1)["rows"]) == 1


@pytest.mark.parametrize("actor", ["reader", "operator", "monitor", "steward"])
def test_ingest_requires_a_producer_grant(service, airflow_events, actor):
    rejected = service.ingest(airflow_events[0], actor)
    assert rejected.status_code == 403
    assert "receiptId" not in rejected.json()


def test_unauthorized_job_is_diagnosed_without_reserving_the_event_key(service, airflow_events):
    register_source(service, jobScopes=[{"namespace": "glineage-m0-airflow", "name": "other"}])
    rejected = service.ingest(airflow_events[0])
    assert rejected.status_code == 403
    assert rejected.json()["code"] == "job_out_of_scope"
    receipt_id = rejected.json()["receiptId"]
    diagnostic_url = f"/api/v1/operator/diagnostics/{receipt_id}"
    assert service.request("GET", diagnostic_url, "producer").status_code == 403
    assert service.request("GET", diagnostic_url).status_code == 403
    assert service.request("GET", diagnostic_url, "operator").json()["code"] == "job_out_of_scope"
    assert service.request("GET", ENDPOINTS, "producer").status_code == 403
    assert service.request("GET", f"/api/v1/evidence/{receipt_id}").status_code == 404
    assert service.client.get(ENDPOINTS).status_code == 401
    service.advance()
    assert service.request("GET", ENDPOINTS).json()["items"] == []
    register_source(service)
    assert service.ingest(airflow_events[0]).status_code == 201


def test_endpoint_claim_requires_authority_and_registry_consistency(service, airflow_events):
    service.register("register_endpoint", endpoint("app://billing", "application"))
    register_source(service)
    variants = json.loads(CONFORMANCE.joinpath("facet-examples.json").read_text())
    claim = {**variants[0]["valid"], "endpointId": "app://billing"}
    airflow_events[0]["job"]["facets"]["glineage_endpoint"] = claim
    refused = service.ingest(airflow_events[0])
    assert refused.status_code == 403
    assert refused.json()["code"] == "endpoint_claim_unscoped"
    register_source(service, jobScopes=[], jobEndpointIds=["app://billing"])
    assert service.ingest(airflow_events[0]).status_code == 201
    claim["environment"] = "test"
    changed = service.ingest(airflow_events[0])
    assert changed.status_code == 403
    assert changed.json()["code"] == "endpoint_claim_conflict"
    assert service.ingest(airflow_events[1]).status_code == 201


@pytest.mark.parametrize("body,status,code", [(b"{", 400, "malformed_event"), (b"\xff", 400, "malformed_event"),
                                             (b'{"schemaURL":"https://unavailable.example/spec"}', 422, "unsupported_schema")])
def test_quarantine_receipt_and_raw_evidence_are_separated(service, body, status, code):
    register_source(service)
    response = service.request("POST", LINEAGE, "producer", content=body)
    assert response.status_code == status
    assert response.json()["code"] == code
    diagnostic = service.request("GET", f"/api/v1/operator/diagnostics/{response.json()['receiptId']}", "operator")
    assert diagnostic.json()["code"] == code
    assert "rawPayload" in diagnostic.json()
    assert diagnostic.json().get("rawPayloadEncoding") == ("base64" if body == b"\xff" else None)
    service.advance()
    assert service.request("GET", OBSERVATIONS).json()["items"] == []


def test_jsonb_storage_failure_is_quarantined_and_does_not_reserve_event_key(service, airflow_events):
    configure(service)
    invalid = {**airflow_events[0], "extraMetadata": "\x00"}
    refused = service.ingest(invalid)
    assert refused.status_code == 400
    assert refused.json()["code"] == "malformed_event"
    accepted = service.ingest(airflow_events[0])
    assert accepted.status_code == 201
    assert accepted.json()["checkpoint"] == refused.json()["checkpoint"] + 1


def test_payload_limit_is_enforced_without_storing_the_oversized_body(empty_schema):
    harness = Harness(empty_schema, max_event_bytes=512)
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        for data in (b"x" * 513, iter([b"x" * 300, b"x" * 300])):
            response = harness.request("POST", LINEAGE, "producer", content=data)
            assert response.status_code == 413
            diagnosis = harness.request("GET", f"/api/v1/operator/diagnostics/{response.json()['receiptId']}", "operator")
            assert "rawPayload" not in diagnosis.json()


def test_registry_permission_and_idempotent_retry(service):
    command = {"version": 1, "commandId": "stable-command", "kind": "register_endpoint", "data": endpoint("store://crm")}
    assert service.request("POST", REGISTRY, "reader", json=command).status_code == 403
    first = service.request("POST", REGISTRY, "operator", json=command)
    duplicate = service.request("POST", REGISTRY, "operator", json=command)
    assert first.status_code == 201
    assert duplicate.status_code == 200
    assert duplicate.json() == first.json()
    command["data"]["environment"] = "test"
    conflict = service.request("POST", REGISTRY, "operator", json=command)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "command_conflict"
    command["commandId"] = "other-command"
    assert service.request("POST", REGISTRY, "operator", json=command).json()["code"] == "endpoint_conflict"


def test_graph_cursor_keeps_its_environment_and_continues_while_projection_advances(service):
    for index in range(101):
        service.register("register_endpoint", endpoint(f"store://page-{index:03d}"))
    service.advance()
    page = service.request("GET", ENDPOINTS).json()
    assert len(page["items"]) == 100
    next_query = {"cursor": page["cursor"]}
    next_page = service.request("GET", ENDPOINTS, params=next_query).json()
    assert next_page["checkpoint"] == page["checkpoint"]
    assert [item["endpointId"] for item in next_page["items"]] == ["store://page-100"]
    assert service.request("GET", ENDPOINTS, params={**next_query, "environment": "test"}).status_code == 422
    assert service.request("GET", ENDPOINTS, params={"cursor": "not-a-cursor"}).status_code == 422
    # Writes between pages move the checkpoint. The cursor continues after the last item it returned:
    # items sorting before it belong to pages already read, and items after it appear.
    for identity in ("store://new", "store://page-099a", "store://zone"):
        service.register("register_endpoint", endpoint(identity))
    service.advance()
    later = service.request("GET", ENDPOINTS, params=next_query).json()
    assert later["checkpoint"] > page["checkpoint"]
    assert [item["endpointId"] for item in later["items"]] == ["store://page-099a", "store://page-100", "store://zone"]


def test_concurrent_ingest_allocates_one_receipt_per_event(service, airflow_events):
    configured = configure(service)
    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(service.ingest, [*airflow_events] * 4))
    assert sorted(result.status_code for result in results) == [200] * 6 + [201] * 2
    assert len({result.json()["receiptId"] for result in results}) == 2
    with psycopg.connect(service.dsn) as connection:
        head = connection.execute("SELECT position FROM ledger_head").fetchone()[0]
        positions = [row[0] for row in connection.execute("SELECT position FROM ledger_entry ORDER BY position")]
        assert head == configured["checkpoint"] + 2
        assert positions == list(range(1, head + 1))
    service.advance()
    assert len(service.request("GET", OBSERVATIONS).json()["items"]) == 1


def test_admission_rolls_back_failed_write_and_retry_reuses_uncommitted_position(service, airflow_events):
    baseline = configure(service)["checkpoint"]
    with psycopg.connect(service.dsn) as connection:
        connection.execute("""
            CREATE FUNCTION abort_test_write() RETURNS trigger LANGUAGE plpgsql AS
            $$ BEGIN RAISE EXCEPTION 'induced failure'; END; $$;
            CREATE TRIGGER test_abort BEFORE INSERT ON accepted_event FOR EACH ROW EXECUTE FUNCTION abort_test_write();
        """)
    with pytest.raises(psycopg.errors.RaiseException):
        service.ingest(airflow_events[0])
    with psycopg.connect(service.dsn) as connection:
        assert connection.execute("SELECT max(position) FROM ledger_entry").fetchone() == (baseline,)
        assert connection.execute("SELECT count(*) FROM raw_submission").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM run_identity").fetchone() == (0,)
        connection.execute("DROP TRIGGER test_abort ON accepted_event")
    accepted = service.ingest(airflow_events[0])
    assert accepted.status_code == 201
    assert accepted.json()["checkpoint"] == baseline + 1


def test_projection_rolls_back_batch_and_checkpoint_then_catches_up(service, airflow_events):
    configure(service)
    service.advance()
    before = service.request("GET", OBSERVATIONS).json()["checkpoint"]
    for event in airflow_events:
        assert service.ingest(event).status_code == 201
    with psycopg.connect(service.dsn) as connection:
        connection.execute("""
            CREATE FUNCTION abort_test_projection() RETURNS trigger LANGUAGE plpgsql AS
            $$ BEGIN RAISE EXCEPTION 'induced failure'; END; $$;
            CREATE TRIGGER test_abort BEFORE INSERT ON graph_observation
                FOR EACH ROW EXECUTE FUNCTION abort_test_projection();
        """)
    with pytest.raises(psycopg.errors.RaiseException):
        project_batch(service.store)
    assert service.request("GET", OBSERVATIONS).json() == {"checkpoint": before, "items": []}
    with psycopg.connect(service.dsn) as connection:
        connection.execute("DROP TRIGGER test_abort ON graph_observation")
    service.advance()
    assert len(service.request("GET", OBSERVATIONS).json()["items"]) == 1


def test_report_read_snapshot_never_mixes_new_rows_with_old_checkpoint(service, airflow_events):
    configure(service)
    service.advance()
    for event in airflow_events:
        assert service.ingest(event).status_code == 201
    with _snapshot(service.store, None) as (cursor, before):
        service.advance()
        assert cursor.execute("SELECT count(*) AS count FROM graph_observation").fetchone()["count"] == 0
    after = service.request("GET", OBSERVATIONS).json()
    assert after["checkpoint"] == before + 2
    assert len(after["items"]) == 1


@pytest.mark.parametrize("mode", ["streaming", "transit"])
def test_unprojected_job_modes_keep_evidence_without_a_direct_batch_claim(service, airflow_events, mode):
    if mode == "transit":
        service.register("register_endpoint", endpoint("app://billing", "application", transit=True))
        service.register("register_mapping", mapping("job", "glineage-m0-airflow", "*", "app://billing"))
    else:
        airflow_events[0]["job"]["facets"]["jobType"]["processingType"] = "STREAMING"
        airflow_events[1]["job"]["facets"]["jobType"]["processingType"] = "STREAMING"
    register_source(service)
    for event in airflow_events:
        accepted = service.ingest(event)
        assert accepted.status_code == 201
        assert service.request("GET", f"/api/v1/evidence/{accepted.json()['receiptId']}").status_code == 200
    service.advance()
    assert service.request("GET", OBSERVATIONS).json()["items"] == []
