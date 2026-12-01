"""Regression tests for the M5 code review findings C1, H1 and M1 to M6 (docs/m5-code-review.md)."""

from copy import deepcopy
import json
import random
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from glineage import projection
from glineage.api import create_app
from glineage.auth import Actor
from glineage.contracts import ContractError
from glineage.deliveries import _schema_fields
from glineage.models import stable_key
from glineage.sdk import run_event
from test_api_and_conformance import _component_validator
from test_m1_service import ENDPOINTS, Harness, authentication, endpoint, register_source
from test_m2_service import declare, get_report, history, issue, submit, transition
from test_m3_service import (
    CUSTOMER, DIAGNOSTICS, JOBS, NAMESPACE, PRODUCER, PROVIDER, REDUCE, apply_correction, configure, configure_transit,
    correction, data, event, facet, graph, ingest, lineage, normalized, output, rebuild,
)
from test_m4_service import SOURCE, clock, record, scope, utc


pytestmark = pytest.mark.integration
REGISTRY = "/api/v1/registry/commands"
STATUS = "/api/v1/operator/status"


@pytest.fixture
def service(empty_schema):
    auth = authentication({
        "monitor": {"permissions": ["coverage:write"], "sourceId": SOURCE},
        "provider": {"permissions": ["agreement:write"], "partyIds": ["test-team"]},
        "issuer": {"permissions": ["report:issue"]},
        "maintainer": {"permissions": ["evidence:correct", "projection:rebuild", "evidence:retain"]},
        "operations": {"permissions": ["operator:read"]},
    })
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        configure(harness)
        register_source(harness)
        yield harness


def schema_facet(levels):
    field = {"name": "leaf", "type": "string"}
    for index in range(levels):
        field = {"name": f"level{index}", "type": "struct", "fields": [field]}
    return {"schema": facet("https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json", fields=[field])}


def nested(depth):
    value = "leaf"
    for _ in range(depth):
        value = {"next": value}
    return value


def legacy_ingest(service, update):
    """Write an event the way an earlier release admitted it, before the admission bounds."""
    actor = Actor("producer", frozenset({"ingest:write"}), SOURCE)
    status, receipt = service.store.ingest(actor, update, json.dumps(update).encode())
    assert status == 201, receipt
    return receipt


def await_value(action, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := action():
            return value
        time.sleep(0.1)
    raise AssertionError("Condition was not reached")


# C1 · One producer event halts projection and blocks restart

def test_admission_rejects_events_beyond_supported_depth_and_time_precision(service):
    deep = service.ingest(event(inputs=[data(CUSTOMER, facets=schema_facet(40))]))
    assert deep.status_code == 422 and deep.json()["code"] == "unsupported_value"
    diagnostic = service.request("GET", f"/api/v1/operator/diagnostics/{deep.json()['receiptId']}", "operator").json()
    assert diagnostic["code"] == "unsupported_value"

    precise = service.ingest(event("2026-11-23T11:00:00.1234567891Z"))
    assert precise.status_code == 422 and precise.json()["path"] == "/eventTime"
    # Nanoseconds, trailing zeros and moderately nested schemas remain valid.
    accepted = service.ingest(event("2026-11-23T11:00:00.123456789000Z", inputs=[data(CUSTOMER, facets=schema_facet(20))]))
    assert accepted.status_code == 201

    command = {"version": 1, "commandId": "deep", "kind": "register_endpoint", "data": {**endpoint("store://deep"),
                                                                                        "extra": nested(70)}}
    refused = service.request("POST", REGISTRY, "operator", json=command)
    assert refused.status_code == 422 and refused.json()["code"] == "unsupported_value"
    with pytest.raises(ContractError):
        run_event(PRODUCER, event_type="COMPLETE", event_time="2026-11-23T11:00:00Z", run_id=uuid4(),
                  job={"namespace": JOBS, "name": "billing"}, inputs=[data(CUSTOMER, facets=schema_facet(40))])


def test_schema_projection_is_iterative_and_bounded():
    projected = _schema_fields(schema_facet(5000)["schema"]["fields"])
    depth = 0
    while "fields" in projected[0]:
        projected, depth = projected[0]["fields"], depth + 1
    assert depth == 31 and projected[0]["fieldsTruncated"] is True


def test_unprojectable_run_is_isolated_reported_and_recoverable_with_a_scope(service, openapi_contract):
    scope(service)
    run = str(uuid4())
    ingest(service, event("10:00", kind="START", run=run, inputs=[data(CUSTOMER)]))
    digits = "".join(random.choice("123456789") for _ in range(8000))
    bad = legacy_ingest(service, event(f"2026-11-23T10:05:00.{digits}Z", run=run))
    deep = legacy_ingest(service, event("10:07", inputs=[data(CUSTOMER, facets=schema_facet(40))]))
    healthy = ingest(service, event("10:10", inputs=[data(CUSTOMER)]))
    for _ in range(70):
        record(service, "heartbeat")
    service.advance()

    observed = graph(service)["items"]
    assert {receipt for item in observed for receipt in item["receipts"]} == {deep["receiptId"], healthy["receiptId"]}
    truncated = next(item for item in observed if deep["receiptId"] in item["receipts"])
    fields = truncated["originDatasets"][0]["schema"]["fields"]
    for _ in range(31):
        fields = fields[0]["fields"]
    assert fields[0]["fieldsTruncated"] is True
    failure, = [item for item in graph(service, DIAGNOSTICS)["items"] if item["code"] == "run_projection_failed"]
    _component_validator(openapi_contract, "ProjectionDiagnostic").validate(failure)
    assert bad["receiptId"] in failure["receipts"] and failure["error"] == "ValueError"

    # More than a batch of entries and a monitoring scope no longer prevent recovery by correction.
    apply_correction(service, correction(bad, event("10:05", run=run)))
    service.advance()
    assert not any(item["code"] == "run_projection_failed" for item in graph(service, DIAGNOSTICS)["items"])
    assert len(graph(service)["items"]) == 3
    assert rebuild(service)["matchesActive"] is True


def test_projector_failures_surface_in_readiness_and_status_without_blocking_startup(empty_schema, monkeypatch):
    auth = authentication({"operations": {"permissions": ["operator:read"]}})
    healthy_batch = projection.project_batch

    def failing(_store, *args, **kwargs):
        raise RuntimeError("simulated projection failure")

    monkeypatch.setattr(projection, "project_batch", failing)
    app = create_app(empty_schema, auth)
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer m1-disposable-test-credential-operations"}
        assert client.get("/healthz").status_code == 200
        projector = await_value(lambda: (status := client.get(STATUS, headers=headers).json()["projector"])["state"] == "failing"
                                and status)
        assert projector["lastError"] == "RuntimeError" and projector["consecutiveFailures"] >= 3
        assert client.get("/readyz").status_code == 503
        monkeypatch.setattr(projection, "project_batch", healthy_batch)
        assert await_value(lambda: client.get("/readyz").status_code == 200)
        assert client.get(STATUS, headers=headers).json()["projector"]["state"] == "running"

    # Startup on a projected database waits for neither projection nor its failures.
    monkeypatch.setattr(projection, "project_batch", failing)
    with TestClient(create_app(empty_schema, auth)) as client:
        assert client.get("/readyz").json() == {"status": "ready"}
        failed = await_value(lambda: (response := client.get("/readyz")).status_code == 503 and response.json())
        assert failed["status"] == "projection_failing" and failed["lastError"] == "RuntimeError"


# H1 · Projection cost grows quadratically with transit endpoints

def test_incremental_projection_derives_only_runs_a_batch_can_reach(service, monkeypatch):
    configure_transit(service)
    scope(service)
    earlier = {}
    for day in ("20", "21", "22"):
        handoff = str(uuid4())
        earlier[day] = handoff
        ingest(service, event(f"2026-11-{day}T10:00:00Z", job="relay-a", run=handoff, inputs=[data(CUSTOMER)],
                              outputs=[output("middle", delivery=f"day-{day}", pair=lineage((CUSTOMER,)))]))
        ingest(service, event(f"2026-11-{day}T10:30:00Z", job="relay-b", inputs=[data("middle", delivery=f"day-{day}")],
                              outputs=[output("final.csv", pair=lineage(("middle",)))]))
    for minute in range(10, 20):
        ingest(service, event(f"11:{minute}", inputs=[data(CUSTOMER)]))
    service.advance()
    assert len(graph(service)["items"]) == 13

    calls = []
    derive = projection._derive

    def recording(cursor, checkpoint, resolve, window, runs, lookups):
        calls.append(None if runs is None else set(runs))
        return derive(cursor, checkpoint, resolve, window, runs, lookups)

    monkeypatch.setattr(projection, "_derive", recording)
    ingest(service, event("11:30", inputs=[data(CUSTOMER)]))
    service.advance()
    assert calls and all(runs is not None and len(runs) == 1 for runs in calls)

    calls.clear()
    ingest(service, event("2026-11-22T10:05:00Z", job="relay-a", inputs=[data(CUSTOMER)],
                          outputs=[output("middle", delivery="day-22", pair=lineage((CUSTOMER,)))]))
    service.advance()
    distant = {stable_key(SOURCE, JOBS, "relay-a", earlier[day]) for day in ("20", "21")}
    assert calls and all(runs is not None and len(runs) <= 4 and not runs & distant for runs in calls)
    assert [item["strength"] for item in graph(service)["items"] if item["eventTime"].startswith("2026-11-22")] == ["inferred"]
    monkeypatch.setattr(projection, "_derive", derive)
    assert rebuild(service)["matchesActive"] is True


# M1 · A withdrawal can never be reversed

def test_withdrawn_event_can_be_reinstated_by_a_replacement(service, openapi_contract):
    run = str(uuid4())
    ingest(service, event("10:00", kind="START", run=run, inputs=[data(CUSTOMER)]))
    complete_event = event("10:05", run=run)
    complete = ingest(service, complete_event)
    withdrawn = apply_correction(service, correction(complete))
    service.advance()
    assert graph(service)["items"] == []

    assert apply_correction(service, correction(withdrawn), 409)["code"] == "evidence_already_withdrawn"
    stale = apply_correction(service, correction(complete, complete_event), 409)
    _component_validator(openapi_contract, "Error").validate(stale)
    assert stale["code"] == "stale_evidence" and stale["currentReceiptId"] == withdrawn["receiptId"]

    reinstated = apply_correction(service, correction(withdrawn, complete_event))
    service.advance()
    item, = graph(service)["items"]
    assert reinstated["receiptId"] in item["receipts"]
    assert normalized(service, reinstated)["correction"]["supersedesReceiptId"] == withdrawn["receiptId"]
    assert service.ingest(complete_event).json() == complete
    assert rebuild(service)["matchesActive"] is True


# M2 · List cursors expire on any write

def test_cursor_continues_through_a_projection_rebuild(service):
    for index in range(101):
        service.register("register_endpoint", endpoint(f"store://page-{index:03d}"))
    service.advance()
    page = service.request("GET", ENDPOINTS).json()
    rebuild(service)
    following = service.request("GET", ENDPOINTS, params={"cursor": page["cursor"]}).json()
    listed = [item["endpointId"] for item in [*page["items"], *following["items"]]]
    assert listed == sorted(listed) and len(listed) == len(set(listed)) == 103 and "cursor" not in following


# M3 · Raw reduction leaves the full event in the ledger

def test_normalized_evidence_omits_unrelated_facets_that_raw_reduction_then_removes(service, openapi_contract):
    secret = "kept only in raw evidence"
    update = event(inputs=[data(CUSTOMER, claim="claimed", facets={
        "custom": facet("https://example.com/custom", secret=secret), **schema_facet(1),
    })])
    update["run"]["facets"] = {"vendor": facet("https://example.com/run", value=1)}
    accepted = ingest(service, update)
    evidence = normalized(service, accepted)
    _component_validator(openapi_contract, "Evidence").validate(evidence)
    retained = evidence["normalized"]["inputs"][0]
    assert set(retained["facets"]) == {"schema"} and "glineage_agreement" in retained["inputFacets"]
    assert evidence["normalized"]["run"] == {"runId": update["run"]["runId"]}
    assert evidence["original"] == update

    assert service.ingest(update).json() == accepted
    changed = deepcopy(update)
    changed["inputs"][0]["facets"]["custom"]["secret"] = "different"
    assert service.ingest(changed).status_code == 409

    replacement = deepcopy(update)
    replacement["inputs"][0]["facets"]["custom"]["secret"] = secret + " (corrected)"
    corrected = apply_correction(service, correction(accepted, replacement))
    assert normalized(service, corrected)["original"] == replacement
    service.advance()
    removed = service.request("POST", REDUCE, "maintainer", params={"before": "2099-01-01T00:00:00Z"}).json()["removed"]
    assert removed >= 3
    assert "original" not in normalized(service, accepted) and "original" not in normalized(service, corrected)
    assert service.ingest(replacement).json() == corrected
    assert service.ingest(changed).status_code == 409
    with service.store.connect() as connection:
        assert connection.execute("SELECT count(*) AS total FROM ledger_entry WHERE payload::text LIKE %s",
                                  (f"%{secret}%",)).fetchone()["total"] == 0


# M4 · Reports and status scan all history

def test_cadence_check_reaches_a_predecessor_before_the_bounded_window(service):
    declare(service, at="2026-11-10T00:00:00Z", validFrom="2026-11-10T00:00:00Z",
            selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}], cadenceSeconds=3600, cadenceTolerance=0)
    old = ingest(service, event("2026-11-12T10:00:00Z", inputs=[data(CUSTOMER)]))
    ingest(service, event("11:30", inputs=[data(CUSTOMER)]))
    service.advance()
    row, = service.report()["rows"]
    check, = [item for item in row["cadenceChecks"] if item.get("eventTime") == "2026-11-23T11:30:00Z"]
    assert check["reasonCode"] == "incomplete_historical_coverage"
    assert check["elapsedSeconds"] == 11 * 86_400 + 5_400
    assert check["previousEvidenceReceipts"] == [old["receiptId"]]


def test_operator_status_reads_committed_counters_and_projected_liveness(service, openapi_contract):
    scope(service)
    service.advance()
    ingest(service, event("10:00", inputs=[data(CUSTOMER)]))
    assert service.request("POST", "/api/v1/lineage", "producer", content=b"{").status_code == 400
    heartbeat = record(service, "heartbeat")
    pending = service.request("GET", STATUS, "operations").json()
    assert pending["ingest"] == {"accepted": 1, "rejected": 1} and pending["monitoring"][0]["latestSignal"] is None
    service.advance()
    current = service.request("GET", STATUS, "operations").json()
    _component_validator(openapi_contract, "OperatorStatus").validate(current)
    assert current["monitoring"][0]["latestSignal"] == heartbeat["receivedAt"].replace(".000000", "")
    assert current["projector"]["state"] == "disabled"


# M5 · Monitoring scopes cannot be ended or amended

def test_monitoring_scope_can_be_closed_and_amended(service):
    scope(service, heartbeatSeconds=1800)
    record(service, "heartbeat", at="09:00")
    clock(service, "12:00")
    service.advance()
    assert service.request("GET", STATUS, "operations").json()["monitoring"][0]["status"] == "silent"

    closure = {"version": 1, "commandId": "close-share", "kind": "close_scope",
               "data": {"scopeId": "share", "effectiveTo": utc("10:00")}}
    closed = service.request("POST", REGISTRY, "operator", json=closure)
    assert closed.status_code == 201
    assert service.request("POST", REGISTRY, "operator", json=closure).json() == closed.json()
    service.advance()
    assert service.request("GET", STATUS, "operations").json()["monitoring"][0]["status"] == "inactive"
    report = service.report()
    assert report["coverage"]["endpoints"]["silent"] == 0
    assert record(service, "heartbeat", at="11:00", expected=422, observedAt=utc("10:30"))["code"] == "heartbeat_out_of_bounds"

    clock(service, "12:00")
    service.register("close_scope", {"scopeId": "share", "effectiveTo": utc("13:00")})
    service.advance()
    assert service.request("GET", STATUS, "operations").json()["monitoring"][0]["status"] == "silent"
    unknown = service.request("POST", REGISTRY, "operator", json={**closure, "commandId": "unknown",
                                                                  "data": {"scopeId": "missing", "effectiveTo": utc("10:00")}})
    assert unknown.status_code == 404 and unknown.json()["code"] == "scope_not_found"
    early = service.request("POST", REGISTRY, "operator", json={**closure, "commandId": "early",
                                                                "data": {"scopeId": "share", "effectiveTo": utc("06:00")}})
    assert early.status_code == 422 and early.json()["code"] == "invalid_scope_end"


# M6 · Version lag can go unreported

def test_version_lag_is_reported_for_an_agreement_without_a_matched_edge(service, openapi_contract):
    contract = {"type": "ODCS", "id": "exports", "version": "1.0.0"}
    declare(service, "unmatched", selectors=[{"namespace": NAMESPACE, "name": "exports.*"}], contractRefs=[contract])
    submit(service, "supersede_contract_version", {"providerId": PROVIDER, **contract, "effectiveAt": utc("10:30")})
    service.advance()
    preview = service.report()
    _component_validator(openapi_contract, "Report").validate(preview)
    assert preview["rows"] == [] and preview["unmatchedSelectors"][0]["agreementId"] == "unmatched"
    finding, = preview["agreementFindings"]
    assert finding["primary"] == "version_lag" and finding["agreement"]["agreementId"] == "unmatched"

    first = issue(service)
    report = get_report(service, first)
    finding_id = report["agreementFindings"][0]["findingDetails"][0]["id"]
    assert get_report(service, first, finding="version_lag")["agreementFindings"] == report["agreementFindings"]
    assert get_report(service, first, finding="drift")["agreementFindings"] == []

    submit(service, "terminate_agreement", transition("unmatched", "v1", utc("11:00")))
    service.advance()
    issue(service)
    revisions = history(service, finding_id)
    assert [item["status"] for item in revisions] == ["issued", "withdrawn"]
    for revision in revisions:
        _component_validator(openapi_contract, "FindingRevision").validate(revision)
