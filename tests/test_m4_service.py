from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
import json
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
import pytest

from conftest import CONFORMANCE
from glineage.auth import Actor
from glineage.storage import _append, _head
from test_api_and_conformance import _component_validator
from test_m1_service import END, OBSERVATIONS, REPORT, Harness, authentication, endpoint, mapping, register_source
from test_m2_service import declare, get_report, history, issue, submit
from test_m3_service import (
    CONSUMER, CUSTOMER, JOBS, NAMESPACE, PROVIDER, REDUCE, apply_correction, configure, configure_transit,
    correction, data, event, facet, ingest, normalized, output, rebuild,
)


pytestmark = pytest.mark.integration
COVERAGE = "/api/v1/coverage/commands"
START = "2026-11-23T07:00:00Z"
SOURCE = "airflow-fixture"


def utc(time):
    return f"2026-11-23T{time}:00Z"


def clock(service, time):
    service.time = datetime.fromisoformat(utc(time) if len(time) == 5 else time)


@pytest.fixture
def service(empty_schema):
    auth = authentication({
        "monitor": {"permissions": ["coverage:write"], "sourceId": SOURCE},
        "second-monitor": {"permissions": ["coverage:write"], "sourceId": "other-source"},
        "crm-monitor": {"permissions": ["coverage:write"], "sourceId": "crm-monitor"},
        "crm-steward": {"permissions": ["agreement:write"], "partyIds": ["crm-team", "billing-team"]},
        "provider": {"permissions": ["agreement:write"], "partyIds": ["test-team"]},
        "issuer": {"permissions": ["report:issue"]},
        "maintainer": {"permissions": ["evidence:correct", "projection:rebuild", "evidence:retain"]},
    })
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def prereqs(service):
    configure(service)
    register_source(service)
    register_source(service, "other-source")


def scope(service, identifier="share", **overrides):
    document = {"scopeId": identifier, "sourceId": SOURCE, "endpointId": PROVIDER, "direction": "outbound",
                "dataset": {"namespace": NAMESPACE, "name": CUSTOMER},
                "counterpartyEndpointIds": [CONSUMER], "effectiveFrom": START, **overrides}
    return service.register("register_scope", {key: value for key, value in document.items() if value is not None})


def agreement(service, **changes):
    return declare(service, at=START, validFrom=START, selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}],
                   cadenceSeconds=14400, cadenceTolerance=0, **changes)


def command(kind, scope_id="share", interval=None, **values):
    result = {"commandId": str(uuid4()), "kind": kind, "scopeId": scope_id, **values}
    if interval:
        result["interval"] = dict(zip(("start", "end"), (utc(part) if len(part) == 5 else part for part in interval), strict=True))
    return result


def record(service, kind, scope_id="share", interval=None, *, at=None, actor="monitor", expected=201, **values):
    if at:
        clock(service, at)
    body = command(kind, scope_id, interval, **values)
    response = service.request("POST", COVERAGE, actor, json=body)
    assert response.status_code == expected, response.text
    return response.json()


def view(service, **options):
    service.advance()
    return service.report(**options)


def one(service, **options):
    result, = view(service, **options)["rows"]
    return result


def test_fixed_clock_checkpoint_conformance_runs_against_real_report(service, openapi_contract):
    fixture = json.loads(CONFORMANCE.joinpath("checkpoint-completeness.case.json").read_text())
    paths = {"registry": "/api/v1/registry/commands", "coverage": COVERAGE, "preview": REPORT}
    for step in fixture["steps"]:
        clock(service, step["at"])
        if step["op"] == "preview":
            service.advance(batch_size=1)
        response = service.request("POST", paths[step["op"]], step["actor"], json=step["payload"])
        expected = step["expect"]
        assert response.status_code == expected["status"], response.text
        report = response.json()
        assert report["checkpoint"] == expected["checkpoint"]
        if step["op"] == "preview":
            _component_validator(openapi_contract, "Report").validate(report)
            facts = expected["report"]
            row, = report["rows"]
            assert report["reportEnd"] == facts["T"]
            assert row["primary"] == facts["rows"][0]["primary"]
            assert len(row["observations"]) == facts["observationCount"]
            assert {key: row["edge"][key] for key in facts["rows"][0]["edge"]} == facts["rows"][0]["edge"]
            if "coverageThrough" in facts["rows"][0]:
                assert row["coverage"]["through"] == facts["rows"][0]["coverageThrough"]
                assert row["coverage"]["pending"] == {"start": utc("11:00"), "end": END}
            else:
                assert row["findingDetails"][0]["reasonCode"] == "coverage_gap"
            assert {group: {key: report["coverage"][group][key] for key in counts}
                    for group, counts in facts["coverage"].items()} == facts["coverage"]


def test_monitor_binding_idempotency_future_receipt_and_audit(service, openapi_contract):
    prereqs(service)
    registration = scope(service)
    assert normalized(service, registration)["normalized"]["heartbeatSeconds"] == 86400
    request = command("checkpoint", interval=("07:00", "11:00"))
    clock(service, "10:59")
    assert service.request("POST", COVERAGE, "monitor", json=request).json()["code"] == "coverage_future"
    assert service.request("POST", COVERAGE, "second-monitor", json=request).json()["code"] == "scope_forbidden"
    assert service.request("POST", COVERAGE, "producer", json=request).status_code == 403
    assert service.request("POST", COVERAGE, "reader", json=request).status_code == 403
    assert service.request("GET", OBSERVATIONS, "monitor").status_code == 403
    clock(service, "11:00")
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(lambda _: service.request("POST", COVERAGE, "monitor", json=request), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 201]
    original = responses[0].json()
    assert original == responses[1].json()
    assert service.request("POST", COVERAGE, "second-monitor", json=request).status_code == 403
    assert service.request("POST", COVERAGE, "monitor", json={**request, "reason": "changed"}).json()["code"] == "command_conflict"
    normalized_record = normalized(service, original)
    _component_validator(openapi_contract, "Evidence").validate(normalized_record)
    assert normalized_record["sourceId"] == SOURCE
    assert normalized_record["normalized"]["subject"] == "monitor"
    assert normalized_record["normalized"]["interval"] == request["interval"]
    assert service.request("POST", COVERAGE, "monitor", json=command("heartbeat", observedAt=utc("11:01"))).json()["code"] == "heartbeat_out_of_bounds"
    assert service.request("POST", COVERAGE, "monitor", json=command("checkpoint", interval=("06:00", "07:00"))).json()["code"] == "coverage_out_of_scope"


@pytest.mark.parametrize("shape", [
    {"counterpartyEndpointIds": []}, {"allCounterparties": True, "counterpartyEndpointIds": [CONSUMER]},
    {"counterpartyEndpointIds": None}, {"effectiveTo": START}, {"heartbeatSeconds": 0},
    {"direction": "any"}, {"counterpartyEndpointIds": ["store://unknown"]}, {"sourceId": "unknown-source"},
])
def test_scope_rejects_bad_selectors_endpoints_and_bindings(service, shape):
    prereqs(service)
    data = {"scopeId": "bad", "sourceId": SOURCE, "endpointId": PROVIDER, "direction": "outbound",
            "dataset": {"namespace": NAMESPACE, "name": CUSTOMER}, "counterpartyEndpointIds": [CONSUMER],
            "effectiveFrom": START, **shape}
    response = service.request("POST", "/api/v1/registry/commands", "operator", json={
        "version": 1, "commandId": "invalid-scope", "kind": "register_scope", "data": data,
    })
    assert response.status_code == 422


def test_union_clip_gap_partial_repair_and_checkpoint_supersession(service):
    prereqs(service)
    agreement(service)
    scope(service, counterpartyEndpointIds=None, allCounterparties=True)
    old = record(service, "checkpoint", interval=("06:00", "09:00"), at="09:02")
    record(service, "checkpoint", interval=("09:00", "11:00"), at="11:01")
    complete = one(service)
    assert complete["primary"] == "dormant_agreement"
    assert complete["inactivityWindow"] == {"start": START, "end": END}
    assert len(complete["coverage"]["evidenceReceipts"]) == 2
    gap = record(service, "gap", interval=("08:00", "09:00"), reason="Missing receipts")
    record(service, "heartbeat", at="11:40")
    uncertain = one(service)
    assert uncertain["primary"] == "unverified_agreement"
    assert uncertain["coverage"]["latestSignal"] == utc("11:40")
    assert uncertain["coverage"]["evidenceReceipts"] == [gap["receiptId"]]
    part = record(service, "repair", interval=("08:00", "08:30"), reason="First half restored",
                  supersedesReceiptId=gap["receiptId"])
    assert one(service)["primary"] == "unverified_agreement"
    rest = record(service, "repair", interval=("08:30", "09:00"), reason="Second half restored",
                  supersedesReceiptId=gap["receiptId"])
    recovered = one(service)
    assert recovered["primary"] == "dormant_agreement"
    assert all(item["receiptId"] in recovered["coverage"]["evidenceReceipts"] for item in (part, rest))
    assert recovered["coverage"]["through"] == utc("11:00")
    record(service, "checkpoint", interval=("07:30", "09:00"), reason="Narrowed the attestation",
           supersedesReceiptId=old["receiptId"])
    assert one(service)["findingDetails"][0]["reasonCode"] == "incomplete_checkpoints"
    record(service, "checkpoint", interval=("07:00", "09:00"), supersedesReceiptId=old["receiptId"], expected=409)


@pytest.mark.parametrize("case,reason", [
    ("counterparty", "no_matching_scope"), ("dataset", "no_matching_scope"),
    ("silent", "scope_silent"), ("recent", "recent_activation"), ("two_sources", "incomplete_checkpoints"),
])
def test_inactivity_reasons_preserve_own_scope_and_effective_interval(service, case, reason):
    prereqs(service)
    if case == "recent":
        declare(service, at=utc("10:00"), validFrom=START, cadenceSeconds=14400, cadenceTolerance=0,
                selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}])
    else:
        agreement(service)
    params = {}
    if case == "counterparty":
        service.register("register_endpoint", endpoint("app://other"))
        params["counterpartyEndpointIds"] = ["app://other"]
    if case == "dataset":
        params["dataset"] = {"namespace": NAMESPACE, "name": "inventory"}
    if case == "silent":
        params["heartbeatSeconds"] = 1800
    scope(service, **params)
    if case == "two_sources":
        scope(service, "other", sourceId="other-source")
        record(service, "checkpoint", interval=("07:00", "09:00"))
        record(service, "checkpoint", "other", interval=("09:00", "11:00"), actor="second-monitor", at="11:01")
    else:
        record(service, "checkpoint", interval=("07:00", "11:00"), at="11:01")
    row = one(service)
    assert row["primary"] == "unverified_agreement"
    assert row["findingDetails"][0]["reasonCode"] == reason
    if case == "silent":
        assert row["coverage"]["level"] == "silent"


def test_positive_after_watermark_and_outside_lookback_are_preserved(service):
    prereqs(service)
    agreement(service)
    scope(service)
    record(service, "checkpoint", interval=("07:00", "11:00"), at="11:05")
    record(service, "heartbeat", at="11:30")
    receipt = ingest(service, event("11:30", inputs=[data(CUSTOMER)]))
    positive = one(service)
    assert positive["primary"] == "governed_flow"
    assert positive["coverage"]["through"] == utc("11:00")
    assert positive["coverage"]["pending"] == {"start": utc("11:00"), "end": END}
    outside = one(service, lookbackSeconds=900)
    assert outside["primary"] is None
    assert outside["observations"] == []
    assert outside["activityOutsideWindow"][0]["evidenceReceipts"] == [receipt["receiptId"]]


def test_late_delivery_outside_movement_window_invalidates_until_repaired_even_after_withdrawal(service):
    prereqs(service)
    agreement(service)
    scope(service)
    checkpoint = record(service, "checkpoint", interval=("07:00", "11:00"), at="11:04")
    assert one(service, lookbackSeconds=900)["primary"] == "dormant_agreement"
    run = str(uuid4())
    clock(service, "11:35")
    ingest(service, event("07:30", run=run))
    assert one(service, lookbackSeconds=900)["primary"] == "dormant_agreement"
    late = ingest(service, event("07:15", kind="START", run=run, inputs=[data(CUSTOMER)]))
    needs = one(service, lookbackSeconds=900)
    assert needs["primary"] == "unverified_agreement"
    assert needs["coverage"]["interruptions"] == [
        {"code": "late_delivery", "eventTime": utc("07:30"), "scopeId": "share", "receiptId": late["receiptId"]},
    ]
    with service.store.connect() as connection:
        stored = connection.execute("SELECT data FROM projection_coverage_notice WHERE position = %s", (late["checkpoint"],)).fetchone()["data"]
    assert stored["checkpointReceipts"] == [checkpoint["receiptId"]]
    apply_correction(service, correction(late))
    assert one(service, lookbackSeconds=900)["coverage"]["interruptions"] == needs["coverage"]["interruptions"]
    assert rebuild(service)["matchesActive"]
    repair = record(service, "repair", supersedesReceiptId=late["receiptId"], reason="Source reconciled the late receipt", at="11:42")
    covered = one(service, lookbackSeconds=900)
    assert covered["primary"] == "dormant_agreement"
    assert repair["receiptId"] in covered["coverage"]["evidenceReceipts"]


def test_scoped_rejection_and_terminal_conflict_are_durable_but_out_of_scope_rejection_isolated(service):
    prereqs(service)
    agreement(service)
    scope(service)
    clock(service, "08:20")
    invalid = event("08:20", inputs=[data(CUSTOMER)])
    invalid["schemaURL"] = "https://example.invalid/unsupported"
    foreign = service.ingest(invalid, "other").json()
    actor_with_mismatched_job = deepcopy(invalid)
    actor_with_mismatched_job["job"]["namespace"] = "foreign"
    distinct = service.ingest(actor_with_mismatched_job).json()
    scoped = service.ingest(invalid).json()
    run = str(uuid4())
    ingest(service, event("08:45", run=run, inputs=[data(CUSTOMER)]))
    aborted = ingest(service, event("08:46", kind="ABORT", run=run))
    service.advance()
    record(service, "checkpoint", interval=("07:00", "11:00"), at="11:02")
    report = one(service)
    assert {item["receiptId"] for item in report["coverage"]["interruptions"]} == {scoped["receiptId"], aborted["receiptId"]}
    assert {item["code"] for item in report["coverage"]["interruptions"]} == {"in_scope_rejection", "run_conflict"}
    for receipt in (foreign, distinct):
        assert record(service, "repair", reason="wrong scope", supersedesReceiptId=receipt["receiptId"], expected=404)["code"] == "coverage_evidence_not_found"
    reduction = service.request("POST", REDUCE, "maintainer", params={"before": utc("11:03")})
    assert reduction.status_code == 200 and reduction.json()["removed"] == 5
    assert rebuild(service)["matchesActive"]
    assert one(service) == report


def test_scoped_run_signals_require_timely_receipt_and_exact_retries_do_not_refresh(service):
    prereqs(service)
    scope(service, heartbeatSeconds=900)
    clock(service, "11:40")
    first = event("11:35", inputs=[data(CUSTOMER)])
    accepted = ingest(service, first)
    clock(service, "11:59")
    assert service.ingest(first).json() == accepted
    ingest(service, event("11:00", inputs=[data(CUSTOMER)]))
    ingest(service, event("11:59", inputs=[data(CUSTOMER)]), "other")
    report = view(service)
    assert report["coverage"]["endpoints"]["silent"] == 1
    assert report["rows"][0]["coverage"]["latestSignal"] == utc("11:40")
    assert report["rows"][0]["coverage"]["level"] == "silent"
    newer = ingest(service, event("11:59", inputs=[data(CUSTOMER)]))
    assert newer["receivedAt"].startswith(utc("11:59")[:-1])
    assert view(service)["coverage"]["endpoints"]["instrumented"] == 1


def test_m3_gap_fixture_is_interpreted_by_a_later_scope_and_replayed(service):
    prereqs(service)
    agreement(service)
    clock(service, "11:01")
    with service.store.connect() as connection, connection.cursor() as cursor:
        _head(cursor)
        gap = _append(cursor, Actor("seed-fixture", frozenset(), SOURCE), service.time, "coverage_gap", Jsonb({
            "sourceId": SOURCE, "scopeId": "share", "status": "unresolved", "reason": "Prior known loss",
            "interval": {"start": utc("08:00"), "end": utc("09:00")},
        }))
    scope(service)
    record(service, "checkpoint", interval=("07:00", "11:00"), at="11:02")
    before = one(service)
    assert before["primary"] == "unverified_agreement"
    assert before["coverage"]["evidenceReceipts"] == [gap["receiptId"]]
    assert rebuild(service)["matchesActive"]
    assert one(service) == before
    record(service, "repair", reason="Gap investigated", supersedesReceiptId=gap["receiptId"])
    assert one(service)["primary"] == "dormant_agreement"


def test_inferred_declared_edge_needs_verification_and_other_candidates_are_excluded(service):
    configure_transit(service)
    register_source(service)
    analytics = "store://analytics"
    scope(service, counterpartyEndpointIds=[analytics])
    declare(service, at=START, validFrom=START, consumerId=analytics, cadenceSeconds=14400, cadenceTolerance=0,
            selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}, {"namespace": NAMESPACE, "name": "unmatched.*"}])
    record(service, "checkpoint", interval=("07:00", "11:00"), at="11:10")
    clock(service, "11:30")
    ingest(service, event("11:15", job="relay-a", inputs=[data(CUSTOMER), data("unmatched.customer")],
                          outputs=[output("final.csv")]))
    report = view(service)
    row, = report["rows"]
    assert row["primary"] == "unverified_agreement"
    assert row["findingDetails"][0]["reasonCode"] == "inferred_activity"
    evidence, = row["inferredObservations"]
    assert evidence["strength"] == "inferred" and evidence["transitPaths"]
    candidate, = report["inferredCandidates"]
    assert candidate["edge"]["dataset"]["name"] == "unmatched.customer"
    assert len(report["unmatchedSelectors"]) == 1
    assert report["coverage"]["edges"]["total"] == 1
    assert report["coverage"]["endpoints"]["total"] == 6


def test_historical_cadence_can_drift_when_monitor_is_silent_and_predecessor_is_outside_window(service):
    prereqs(service)
    scope(service, heartbeatSeconds=1800)
    declare(service, at=START, validFrom=START, cadenceSeconds=3600, cadenceTolerance=0,
            selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}])
    clock(service, "07:02")
    prior = ingest(service, event("07:00", inputs=[data(CUSTOMER)]))
    clock(service, "09:02")
    later = ingest(service, event("09:00", inputs=[data(CUSTOMER)]))
    ingest(service, event("09:00", inputs=[data(CUSTOMER)]))
    before = one(service, lookbackSeconds=14400)
    assert before["cadenceChecks"][0]["status"] == "unknown"
    assert before["cadenceChecks"][0]["reasonCode"] == "incomplete_historical_coverage"
    checkpoint = record(service, "checkpoint", interval=("07:00", "09:00"), at="09:05")
    row = one(service, lookbackSeconds=14400)
    assert row["coverage"]["level"] == "silent"
    assert row["primary"] == "drift"
    check, = row["cadenceChecks"]
    assert check["elapsedSeconds"] == 7200 and check["maximumSeconds"] == 3600
    assert check["previousEvidenceReceipts"] == [prior["receiptId"]]
    assert check["coverage"]["evidenceReceipts"] == [checkpoint["receiptId"]]
    assert any(later["receiptId"] in item["evidenceReceipts"] for item in row["observations"])


def statistics(item, *, direction="input", **fields):
    item.setdefault(f"{direction}Facets", {})[f"{direction}Statistics"] = facet(
        f"https://openlineage.io/spec/facets/1-0-0/{direction.title()}Statistics{direction.title()}DatasetFacet.json",
        **fields,
    )
    return item


@pytest.mark.parametrize("limits,activity,expected", [
    ({"unit": "rows", "basis": "delivery", "min": 0, "max": 10},
     {"rowCount": 0}, ("within_tolerance", 0)),
    ({"unit": "rows", "basis": "delivery", "min": 3, "max": 10},
     {"rowCount": 10}, ("within_tolerance", 10)),
    ({"unit": "rows", "basis": "delivery", "min": 3, "max": 10, "tolerance": 2},
     {"rowCount": 12}, ("within_tolerance", 12)),
    ({"unit": "rows", "basis": "delivery", "min": 3, "max": 10, "tolerance": 2},
     {"rowCount": 13}, ("drift", 13)),
    ({"unit": "bytes", "basis": "delivery", "min": 5, "max": 10},
     {"size": 4}, ("drift", 4)),
    ({"unit": "bytes", "basis": "delivery", "min": 5, "max": 10},
     {"rowCount": 5}, ("unknown", "incompatible_measurement_unit")),
    ({"unit": "rows", "basis": "delivery", "min": 3, "max": 10},
     {"rowCount": 10, "cumulative": True}, ("unknown", "cumulative_statistics")),
    ({"unit": "rows", "basis": "interval", "min": 3, "max": 10},
     {"rowCount": 10}, ("unknown", "incompatible_measurement_basis")),
    ({"unit": "rows", "basis": "delivery", "min": 0, "max": 10},
     {"rowCount": -1}, ("unknown", "missing_or_unattributable_statistics")),
])
def test_volume_inclusive_tolerances_and_unknown_measurements(service, limits, activity, expected):
    prereqs(service)
    agreement(service, volumeLimits=limits)
    receipt = ingest(service, event("11:30", inputs=[statistics(data(CUSTOMER), **activity)]))
    row = one(service)
    check, = row["volumeChecks"]
    assert check["status"] == expected[0]
    assert check.get("measured", check.get("reasonCode")) == expected[1]
    assert row["primary"] == ("drift" if expected[0] == "drift" else "governed_flow")
    if expected[0] == "drift":
        assert row["findingDetails"][0]["evidenceReceipts"] == [receipt["receiptId"]]


def test_output_volume_per_reported_interval_keeps_incompatible_duplicate_unknown(service):
    prereqs(service)
    declare(service, at=START, validFrom=START, providerId=CONSUMER, consumerId=PROVIDER,
            selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}],
            volumeLimits={"unit": "bytes", "basis": "interval", "min": 0, "max": 512})
    period = (utc("10:00"), utc("11:00"))
    receipt = ingest(service, event("11:10", outputs=[
        statistics(data(CUSTOMER, direction="outputs", period=period), direction="output", size=750),
    ]))
    row = one(service)
    assert row["primary"] == "drift"
    check, = row["volumeChecks"]
    assert check["measured"] == 750 and check["period"] == {"start": period[0], "end": period[1]}
    assert check["measurementReceiptId"] == receipt["receiptId"]
    ingest(service, event("11:20", outputs=[
        statistics(data(CUSTOMER, direction="outputs", period=period), direction="output", size=750),
    ]))
    row = one(service)
    assert row["primary"] == "governed_flow"
    check, = row["volumeChecks"]
    assert check["reasonCode"] == "multiple_measurements_for_interval"


def test_finding_precedence_keeps_drift_version_lag_and_governed_evidence(service):
    prereqs(service)
    contract = {"type": "ODCS", "id": "billing", "version": "1.0"}
    agreement(service, volumeLimits={"unit": "rows", "basis": "delivery", "min": 1, "max": 5}, contractRefs=[contract])
    marked = submit(service, "supersede_contract_version", {"providerId": PROVIDER, **contract, "effectiveAt": utc("11:30")})
    ingest(service, event("11:25", inputs=[statistics(data(CUSTOMER, claim="wrong-agreement"), rowCount=10)]))
    governed = ingest(service, event("11:35", inputs=[statistics(data(CUSTOMER, claim="agreement"), rowCount=2)]))
    row = one(service)
    assert row["findings"] == ["claim_mismatch", "drift", "version_lag"]
    assert row["primary"] == "claim_mismatch"
    assert row["observations"][1]["evidenceReceipts"] == [governed["receiptId"]]
    assert row["observations"][1]["claimStatus"] == "matched"
    assert row["findingDetails"][-1]["evidenceReceipts"] == [marked["receiptId"]]


def test_denominators_keep_cross_environment_edges_isolated_endpoints_and_empty_selection(service):
    service.register("register_endpoint", endpoint(PROVIDER))
    service.register("register_endpoint", endpoint(CONSUMER, "application", environment="test"))
    service.register("register_endpoint", endpoint("store://isolated"))
    service.register("register_mapping", mapping("job", JOBS, "billing", CONSUMER))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
    register_source(service)
    agreement(service)
    ingest(service, event("11:30", inputs=[data(CUSTOMER)]))
    ingest(service, event("07:00", job="ephemeral", inputs=[data("other.customer")]))
    report = view(service, lookbackSeconds=1800)
    row, = report["rows"]
    assert row["edge"]["consumerEnvironment"] == "test"
    assert row["primary"] == "governed_flow"
    counts = report["coverage"]
    assert counts["lowEdgeCoverage"] and counts["endpoints"]["total"] == 2 and counts["edges"]["total"] == 1
    filtered = service.request("POST", REPORT, params={"finding": "drift"}, json={"reportEnd": END, "lookbackSeconds": 1800}).json()
    assert filtered["rows"] == [] and filtered["coverage"] == counts
    other = service.report(environment="test", lookbackSeconds=1800)
    assert other["rows"][0]["edge"] == row["edge"] and other["coverage"]["endpoints"]["total"] == 1
    empty = service.report(environment="none")
    assert empty["coverage"]["lowEdgeCoverage"] is None
    assert set(empty["coverage"]["edges"]["fractions"].values()) == {None}


def test_minimum_checkpoint_and_immutable_withdrawal_history_through_rebuild(service):
    prereqs(service)
    receipt = ingest(service, event("11:30", inputs=[data(CUSTOMER)]))
    params = {"minCheckpoint": receipt["checkpoint"]}
    assert service.request("GET", OBSERVATIONS, params=params).status_code == 202
    service.advance()
    assert service.request("GET", OBSERVATIONS, params=params).json()["items"][0]["receipts"] == [receipt["receiptId"]]
    original = issue(service)
    snapshot = get_report(service, original)
    issued_id = snapshot["rows"][0]["findingDetails"][0]["id"]
    service.register("register_endpoint", endpoint("store://isolated"))
    service.advance()
    second = issue(service)
    assert get_report(service, second)["rows"][0]["findingDetails"][0]["id"] == issued_id
    assert len(history(service, issued_id)) == 1
    apply_correction(service, correction(receipt))
    service.advance()
    withdrawn = issue(service)
    assert get_report(service, withdrawn)["rows"] == []
    chain = history(service, issued_id)
    assert [item["status"] for item in chain] == ["issued", "withdrawn"]
    assert chain[1]["supersedesId"] == issued_id
    for _ in range(2):
        assert rebuild(service)["matchesActive"]
        assert issue(service) == withdrawn
    assert get_report(service, original) == snapshot
    assert get_report(service, original, finding="drift")["rows"] == []
    assert history(service, issued_id) == chain


def test_latest_live_complete_scope_wins_and_watermark_is_capped_at_report_end(service):
    prereqs(service)
    agreement(service)
    scope(service, "silent", heartbeatSeconds=7200)
    scope(service, "live", endpointId=CONSUMER, direction="inbound", counterpartyEndpointIds=None,
          allCounterparties=True, sourceId="other-source")
    record(service, "checkpoint", "silent", ("07:00", "11:45"), at="11:50")
    live = record(service, "checkpoint", "live", ("07:00", "11:00"), actor="second-monitor")
    heartbeat = record(service, "heartbeat", "live", actor="second-monitor", at="11:59")
    first = one(service)
    assert first["primary"] == "dormant_agreement"
    assert first["coverage"]["scopeId"] == "live" and first["coverage"]["checkpointReceiptId"] == live["receiptId"]
    assert first["coverage"]["latestSignalReceiptId"] == heartbeat["receiptId"]
    latest = record(service, "checkpoint", "live", ("07:00", "12:10"), actor="second-monitor", at="12:15")
    second = one(service)
    assert second["coverage"]["through"] == END
    assert second["coverage"]["checkpointReceiptId"] == latest["receiptId"]
    assert "pending" not in second["coverage"]


def test_metadata_only_failure_followed_by_complete_is_a_known_scope_conflict(service):
    prereqs(service)
    agreement(service)
    scope(service)
    run = str(uuid4())
    clock(service, "09:15")
    ingest(service, event("08:00", kind="FAIL", run=run))
    conflicting = ingest(service, event("08:30", run=run, inputs=[data(CUSTOMER)]))
    record(service, "checkpoint", interval=("07:00", "11:00"), at="11:01")
    row = one(service)
    assert row["primary"] == "unverified_agreement"
    assert row["observations"] == []
    interruptions = row["coverage"]["interruptions"]
    assert {item["eventTime"] for item in interruptions} == {utc("08:00"), utc("08:30")}
    assert {item["receiptId"] for item in interruptions} == {conflicting["receiptId"]}


def test_backdated_scope_preserves_preexisting_known_rejection(service):
    prereqs(service)
    agreement(service)
    clock(service, "08:20")
    invalid = event("08:20", inputs=[data(CUSTOMER)])
    invalid["schemaURL"] = "https://example.invalid/unsupported"
    rejected = service.ingest(invalid).json()
    service.advance()
    clock(service, "10:30")
    scope(service)
    record(service, "checkpoint", interval=("07:00", "11:00"), at="11:01")
    before = one(service)
    assert before["primary"] == "unverified_agreement"
    assert before["coverage"]["interruptions"][0]["receiptId"] == rejected["receiptId"]
    assert rebuild(service)["matchesActive"]
    assert one(service) == before


def test_closed_scope_supplies_recent_historical_coverage_clipped_to_its_end(service):
    prereqs(service)
    agreement(service)
    scope(service, effectiveTo=utc("11:00"))
    record(service, "checkpoint", interval=("07:00", "11:45"), at="11:50")
    report = view(service)
    row, = report["rows"]
    assert row["primary"] == "dormant_agreement" and row["coverage"]["through"] == utc("11:00")
    assert row["coverage"]["pending"] == {"start": utc("11:00"), "end": END}
    assert report["coverage"]["endpoints"]["instrumented"] == 0
    assert report["coverage"]["edges"]["instrumented"] == 1
