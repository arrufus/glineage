from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg.types.json import Jsonb
import pytest

from glineage import projection
from glineage.auth import Actor
from glineage.contracts import FACET_SCHEMA, RUN_SCHEMA_URL, parse_json_document
from glineage.models import PROVISIONAL_PREFIX
from glineage.query import _snapshot
from glineage.storage import _append, _head
from test_api_and_conformance import _component_validator
from test_m1_service import EDGES, ENDPOINTS, OBSERVATIONS, REGISTRY, Harness, authentication, endpoint, mapping, register_source
from test_m2_service import declare, get_report, history, issue, proposal, submit, transition


pytestmark = pytest.mark.integration
CORRECT = "/api/v1/operator/event-corrections"
REPLAY = "/api/v1/operator/projection/rebuild"
REDUCE = "/api/v1/operator/evidence/reduce-raw"
DIAGNOSTICS = "/api/v1/projection-diagnostics"
NAMESPACE = "warehouse"
PROVIDER = "store://crm"
CUSTOMER = "crm.customer"
CONSUMER = "app://billing"
JOBS = "glineage-m0-airflow"
PRODUCER = "https://glineage.example/tests"


@pytest.fixture
def service(empty_schema):
    auth = authentication({
        "maintainer": {"permissions": ["evidence:correct", "projection:rebuild", "evidence:retain"]},
        "provider": {"permissions": ["agreement:write"], "partyIds": ["test-team"]},
        "issuer": {"permissions": ["report:issue"]},
    })
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        yield harness


def facet(schema, **values):
    return {"_producer": PRODUCER, "_schemaURL": schema, **values}


def data(name, *, direction="inputs", delivery=None, period=None, claim=None, counterpart=None, facets=None, count=None):
    item = {"namespace": NAMESPACE, "name": name}
    if facets:
        item["facets"] = facets
    side, side_type = ("inputFacets", "Input") if direction == "inputs" else ("outputFacets", "Output")
    base = FACET_SCHEMA["$id"]
    if delivery is not None or period or counterpart:
        fields = {"purpose": "billing"}
        if delivery is not None:
            fields["deliveryId"] = delivery
        if period:
            fields["period"] = {"start": period[0], "end": period[1]}
        if counterpart:
            fields["counterpartEndpointId"] = counterpart
        item[side] = {"glineage_share": facet(f"{base}#/$defs/GlineageShare{side_type}DatasetFacet", **fields)}
    if claim:
        item.setdefault(side, {})["glineage_agreement"] = facet(
            f"{base}#/$defs/GlineageAgreement{side_type}DatasetFacet", agreementId=claim,
        )
    if count is not None:
        item.setdefault(side, {})["outputStatistics"] = facet(
            "https://openlineage.io/spec/facets/1-0-0/OutputStatisticsOutputDatasetFacet.json", rowCount=count,
        )
    return item


def event(at="11:00", *, kind="COMPLETE", job="billing", run=None, inputs=(), outputs=(), processing=None):
    update = {
        "schemaURL": RUN_SCHEMA_URL, "producer": PRODUCER, "eventType": kind,
        "eventTime": f"2026-11-23T{at}:00Z" if len(at) == 5 else at,
        "run": {"runId": run or str(uuid4())}, "job": {"namespace": JOBS, "name": job},
        "inputs": list(inputs), "outputs": list(outputs),
    }
    if processing:
        update["job"]["facets"] = {"jobType": facet(
            "https://openlineage.io/spec/facets/2-0-4/JobTypeJobFacet.json", processingType=processing,
        )}
    return update


def ingest(service, update, actor="producer"):
    response = service.ingest(update, actor)
    assert response.status_code == 201, response.text
    return response.json()


def alias(service, source, target):
    return service.register("set_alias", {"fromEndpointId": source, "toEndpointId": target})


def configure(service, **policy):
    service.register("register_endpoint", endpoint(PROVIDER))
    service.register("register_endpoint", endpoint(CONSUMER, "application"))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
    service.register("register_mapping", {**mapping("job", JOBS, "billing", CONSUMER), **policy})


def graph(service, path=OBSERVATIONS):
    response = service.request("GET", path)
    assert response.status_code == 200, response.text
    return response.json()


def correction(target, replacement=None, **values):
    result = {"commandId": str(uuid4()), "supersedesReceiptId": target["receiptId"], "reason": "Validated source evidence",
              "action": "replace" if replacement is not None else "withdraw", **values}
    if replacement is not None:
        result["replacement"] = replacement
    return result


def apply_correction(service, command, expected=201):
    result = service.request("POST", CORRECT, "maintainer", json=command)
    assert result.status_code == expected, result.text
    return result.json()


def rebuild(service):
    response = service.request("POST", REPLAY, "maintainer")
    assert response.status_code == 200, response.text
    return response.json()


def normalized(service, receipt):
    return service.request("GET", f"/api/v1/evidence/{receipt['receiptId']}").raise_for_status().json()


def test_batch_event_time_order_run_isolation_attempts_and_terminal_correction(service):
    configure(service)
    register_source(service, "other-source")
    run = str(uuid4())
    complete = ingest(service, event(run=run))
    running = ingest(service, event(kind="RUNNING", run=run, inputs=[data(CUSTOMER, delivery="running")]))
    other = ingest(service, event(kind="OTHER", run=run, inputs=[data(CUSTOMER, delivery="other")]))
    start = ingest(service, event("10:50", kind="START", run=run, inputs=[data(CUSTOMER)]))
    ingest(service, event("11:05", kind="OTHER", run=run, inputs=[data("crm.later")]))
    ingest(service, event("11:04", job="different-job", run=run, inputs=[data("crm.other_job")]))
    ingest(service, event("11:07", run=run, inputs=[data("crm.other_source")]), "other")
    ingest(service, event("11:15", kind="FAIL", inputs=[data("crm.failed")]))
    ingest(service, event("11:16", kind="ABORT", inputs=[data("crm.aborted")]))
    service.advance(batch_size=1)
    items = graph(service)["items"]
    assert [item["edge"]["dataset"]["name"] for item in items] == [CUSTOMER, "crm.other_job", "crm.other_source"]
    assert items[0]["receipts"] == [receipt["receiptId"] for receipt in (complete, running, other, start)]
    assert items[0]["deliveredForms"][0]["share"]["deliveryId"] == "running"

    conflict = ingest(service, event("11:03", kind="ABORT", run=run))
    service.advance()
    assert [item["edge"]["dataset"]["name"] for item in graph(service)["items"]] == ["crm.other_job", "crm.other_source"]
    diagnostics = graph(service, DIAGNOSTICS)["items"]
    assert {item["eventType"] for item in diagnostics if item["code"] == "run_attempt"} == {"FAIL", "ABORT"}
    assert next(item for item in diagnostics if item["code"] == "terminal_conflict")["terminalReceipts"] == [
        complete["receiptId"], conflict["receiptId"],
    ]

    withdrawal = apply_correction(service, correction(conflict))
    pending = service.request("GET", OBSERVATIONS, params={"minCheckpoint": withdrawal["checkpoint"]})
    assert pending.status_code == 202
    service.advance()
    assert graph(service)["items"] == items
    assert normalized(service, withdrawal)["correction"]["originalReceiptId"] == conflict["receiptId"]


def test_stream_marker_deduplication_preserves_earliest_delivery_and_late_mentions(service):
    configure(service, processingType="streaming", requireDeliveryMarker=True)
    run = str(uuid4())
    later = ingest(service, event("10:21", kind="RUNNING", run=run, inputs=[data(CUSTOMER, delivery="id")]))
    earlier = ingest(service, event("10:20", kind="RUNNING", run=run, inputs=[data(CUSTOMER, delivery="id"),
                                                                             data("crm.second", delivery="id")]))
    interval = ("2026-11-23T10:20:00Z", "2026-11-23T10:25:00Z")
    period = ingest(service, event("10:25", kind="RUNNING", run=run, inputs=[data(CUSTOMER, period=interval)]))
    repeat = ingest(service, event("10:26", kind="RUNNING", run=run, inputs=[data(
        CUSTOMER, period=("2026-11-23T11:20:00+01:00", "2026-11-23T10:25:00.000Z"),
    )]))
    missing = ingest(service, event("10:45", kind="RUNNING", run=run, inputs=[data(CUSTOMER)]))
    ingest(service, event("11:00", run=run, inputs=[data(CUSTOMER, delivery="explicit-final"),
                                                      data("crm.second", delivery="id"), data("crm.unidentified")]))
    ingest(service, event("11:01", kind="RUNNING", run=run, inputs=[data(CUSTOMER, delivery="too-late")]))
    service.advance()
    customers = [item for item in graph(service)["items"] if item["edge"]["dataset"]["name"] == CUSTOMER]
    assert [item["eventTime"] for item in customers] == [
        "2026-11-23T10:20:00Z", "2026-11-23T10:25:00Z", "2026-11-23T11:00:00Z",
    ]
    assert customers[0]["receipts"] == [later["receiptId"], earlier["receiptId"]]
    assert customers[1]["receipts"] == [period["receiptId"], repeat["receiptId"]]
    assert len(graph(service)["items"]) == 4
    assert any(item["receipts"] == [missing["receiptId"]] for item in graph(service, DIAGNOSTICS)["items"])

    conflict = ingest(service, event("10:25", kind="FAIL", run=run))
    service.advance()
    assert sorted(item["eventTime"] for item in graph(service)["items"]) == [
        "2026-11-23T10:20:00Z", "2026-11-23T10:20:00Z", "2026-11-23T10:25:00Z",
    ]
    apply_correction(service, correction(conflict))
    service.advance()
    assert [item for item in graph(service)["items"] if item["edge"]["dataset"]["name"] == CUSTOMER] == customers


def test_long_running_metadata_final_only_and_registration_precedence(service):
    configure(service, processingType="batch")
    batch_run = str(uuid4())
    ingest(service, event("10:30", kind="RUNNING", run=batch_run, processing="SERVICE", inputs=[data(CUSTOMER)]))
    service.register("register_mapping", {**mapping("job", JOBS, "billing", CONSUMER), "processingType": "streaming"})
    ingest(service, event("10:35", run=batch_run, processing="SERVICE"))
    service_run = str(uuid4())
    ingest(service, event("10:40", kind="RUNNING", job="service", run=service_run, processing="SERVICE", inputs=[data(CUSTOMER)]))
    ingest(service, event("10:50", job="service", run=service_run))
    new_run = str(uuid4())
    ingest(service, event("11:00", run=new_run, processing="BATCH", inputs=[data(CUSTOMER, delivery="final-only")]))
    service.advance()
    assert [(item["runId"], item["eventTime"]) for item in graph(service)["items"]] == [
        (batch_run, "2026-11-23T10:35:00Z"), (service_run, "2026-11-23T10:40:00Z"), (new_run, "2026-11-23T11:00:00Z"),
    ]


def test_period_flags_half_open_authority_change_and_observation_uses_event_time(service):
    configure(service, processingType="long_running")
    declare(service, names=(CUSTOMER,), selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}])
    submit(service, "propose_agreement", proposal(revision_id="v2", selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}]))
    submit(service, "amend_agreement", transition(revision_id="v2", at="2026-11-23T10:30:00Z",
                                                  expectedPredecessorRevisionId="v1"))
    run = str(uuid4())
    receipt = ingest(service, event("11:00", kind="RUNNING", run=run, inputs=[data(
        CUSTOMER, period=("2026-11-23T10:15:00Z", "2026-11-23T10:45:00Z"), claim="agreement",
    )]))
    ingest(service, event("10:29", kind="RUNNING", run=run, inputs=[data(
        CUSTOMER, period=("2026-11-23T10:15:00Z", "2026-11-23T10:30:00Z"),
    )]))
    service.advance()
    prior, assessed = service.report()["rows"][0]["observations"]
    assert "periodAuthorityChanges" not in prior
    assert assessed["agreement"]["revisionId"] == "v2"
    assert assessed["claimStatus"] == "matched" and assessed["claim"]["receiptId"] == receipt["receiptId"]
    change, = assessed["periodAuthorityChanges"]
    assert change["at"] == "2026-11-23T10:30:00Z"
    assert [change["previous"]["revisionId"], change["next"]["revisionId"]] == ["v1", "v2"]


def configure_transit(service):
    configure(service)
    for identity, kind in (("store://filter", "data_store"), ("store://analytics", "data_store"),
                           ("app://relay-a", "application"), ("app://relay-b", "application")):
        service.register("register_endpoint", endpoint(identity, kind, transit=identity.startswith("app")))
    for dataset, identity in (("filter", "store://filter"), ("middle", "app://relay-a"),
                              ("loop", "app://relay-b"), ("final.*", "store://analytics")):
        service.register("register_mapping", mapping("dataset", NAMESPACE, dataset, identity))
    for job in ("relay-a", "relay-b"):
        service.register("register_mapping", mapping("job", JOBS, job, f"app://{job}"))


def lineage(direct=(), indirect=(), untyped=()):
    def field(name, kind=None):
        item = {"namespace": NAMESPACE, "name": name, "field": "id"}
        if kind:
            item["transformations"] = [{"type": kind}]
        return item

    return {"columnLineage": facet(
        "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json",
        fields={"id": {"inputFields": [*(field(name, "DIRECT") for name in direct), *(field(name) for name in untyped)]}},
        dataset=[field(name, "INDIRECT") for name in indirect],
    )}


def output(name, *, delivery=None, pair=None, claim=None, count=None):
    return data(name, direction="outputs", delivery=delivery, facets=pair, claim=claim, count=count)


def test_transit_groups_final_forms_preserves_filter_and_checks_only_path_end_claims(service, openapi_contract):
    configure_transit(service)
    submit(service, "propose_agreement", proposal(
        providerId=PROVIDER, consumerId="store://analytics", selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}],
    ))
    submit(service, "activate_agreement", transition())
    service.register("register_mapping", mapping("dataset", NAMESPACE, "own", CONSUMER))
    ingest(service, event(job="billing", inputs=[data("own")]))
    stage = ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER, claim="agreement"), data("filter")],
                                  outputs=[output("middle", delivery="handoff", pair=lineage((CUSTOMER,), ("filter",)),
                                                  claim="intermediate-claim", count=44)]))
    final = ingest(service, event("11:00", job="relay-b", inputs=[data("middle", delivery="handoff", claim="another-leg")],
                                  outputs=[output("final.csv", delivery="result", pair=lineage(("middle",)),
                                                  claim="agreement", count=42),
                                           output("final.json", delivery="result", pair=lineage(("middle",)), count=42)]))
    service.advance()
    item, = graph(service)["items"]
    _component_validator(openapi_contract, "Observation").validate(item)
    assert item["strength"] == "confirmed" and item["eventTime"] == "2026-11-23T11:00:00Z"
    assert (item["edge"]["providerId"], item["edge"]["consumerId"], item["edge"]["dataset"]["name"]) == (
        PROVIDER, "store://analytics", CUSTOMER,
    )
    assert item["receipts"] == [stage["receiptId"], final["receiptId"]]
    assert [part["dataset"]["name"] for part in item["deliveredForms"]] == ["final.csv", "final.json"]
    assert "rowCount" not in item
    assert len(item["transitPaths"]) == 2
    for path in item["transitPaths"]:
        assert path["legs"][0]["indirectDependencies"][0]["dataset"]["name"] == "filter"
        assert path["legs"][0]["output"]["claim"]["agreementId"] == "intermediate-claim"
        assert path["legs"][1]["input"]["claim"]["agreementId"] == "another-leg"
    report = service.report()
    row, = report["rows"]
    assert row["primary"] == "governed_flow"
    assessment, = row["observations"]
    assert {part["agreementId"] for part in assessment["claims"]} == {"agreement"}
    assert rebuild(service)["matchesActive"] is True
    assert graph(service)["items"] == [item]


@pytest.mark.parametrize("upstream,downstream,pair,extra,strength,reason", [
    ("id", "id", False, None, "inferred", "transit_pair_untyped"),
    ("id", "id", True, None, "confirmed", None),
    (None, "id", True, None, "inferred", "transit_delivery_id_missing"),
    ("id", None, True, None, "inferred", "transit_delivery_id_missing"),
    ("a", "b", True, None, None, "transit_delivery_id_conflict"),
    ("id", "id", True, "same", "inferred", "transit_delivery_ambiguous"),
    ("id", "id", True, "stale", "inferred", "transit_delivery_ambiguous"),
    (None, None, True, "too-late", None, "transit_handoff_unresolved"),
    (None, None, True, "stale-only", None, "transit_handoff_unresolved"),
    ("id", "id", True, "future", "confirmed", None),
])
def test_transit_correlation_requires_a_unique_causal_delivery_id(
    service, upstream, downstream, pair, extra, strength, reason,
):
    configure_transit(service)
    at = {"too-late": "11:10", "stale-only": "2026-11-22T10:00:00Z"}.get(extra, "10:30")
    if extra in ("same", "stale", "future"):
        second = {"same": "10:35", "stale": "2026-11-22T10:00:00Z", "future": "11:10"}[extra]
        ingest(service, event(second, job="relay-a", inputs=[data(CUSTOMER)], outputs=[
            output("middle", delivery=upstream, pair=lineage((CUSTOMER,))),
        ]))
    ingest(service, event(at, job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("middle", delivery=upstream, pair=lineage((CUSTOMER,))),
    ]))
    version = {"version": facet("https://openlineage.io/spec/facets/1-0-0/DatasetVersionDatasetFacet.json",
                                datasetVersion="shared")}
    middle = data("middle", delivery=downstream, facets=version)
    ingest(service, event("11:00", job="relay-b", inputs=[middle],
                          outputs=[output("final.csv", pair=lineage(("middle",)) if pair else None, count=0)]))
    service.advance()
    items = graph(service)["items"]
    if strength == "confirmed":
        assert len(graph(service, EDGES)["items"]) == 1
        assert len(service.report()["rows"]) == 1
        assert items[0]["rowCount"] == 0
    else:
        assert graph(service, EDGES)["items"] == []
        assert service.report()["rows"] == []
    assert [item["strength"] for item in items] == ([strength] if strength else [])
    if strength == "inferred":
        assert "rowCount" not in items[0]
        assert all(reason in path["reasons"] for path in items[0]["transitPaths"])
    elif reason:
        assert reason in {entry["code"] for entry in graph(service, DIAGNOSTICS)["items"]}


def test_transit_cycle_and_unresolved_dependencies_are_diagnostic_only(service, openapi_contract):
    configure_transit(service)
    ingest(service, event(job="relay-a", inputs=[data("loop", delivery="to-a")],
                          outputs=[output("middle", delivery="to-b", pair=lineage(("loop", "not-listed")))]))
    ingest(service, event(job="relay-b", inputs=[data("middle", delivery="to-b")],
                          outputs=[output("loop", delivery="to-a", pair=lineage(("middle",))),
                                   output("final.json", pair=lineage(("middle",)))]))
    service.advance()
    assert graph(service)["items"] == []
    diagnostics = graph(service, DIAGNOSTICS)["items"]
    for diagnostic in diagnostics:
        _component_validator(openapi_contract, "ProjectionDiagnostic").validate(diagnostic)
    assert {"transit_cycle", "transit_unresolved_reference"} <= {item["code"] for item in diagnostics}


def test_transit_evidence_remains_unattributable_when_multiple_origins_share_a_count(service):
    configure_transit(service)
    ingest(service, event(job="relay-a", inputs=[data(CUSTOMER), data("filter")],
                          outputs=[output("final.json", pair=lineage((CUSTOMER, "filter")), count=42)]))
    service.advance()
    items = graph(service)["items"]
    assert len(items) == 2 and {item["strength"] for item in items} == {"confirmed"}
    assert all("rowCount" not in item for item in items)


def test_corrected_replay_preserves_original_evidence_diagnostics_gap_and_report_history(service, openapi_contract):
    configure(service)
    start = event("10:20", kind="START", inputs=[data(CUSTOMER, claim="original-claim")])
    finish = event("11:00", run=start["run"]["runId"])
    original = ingest(service, start)
    completed = ingest(service, finish)
    assert service.ingest(start).json() == original
    different = deepcopy(start)
    different["inputs"] = [data("crm.corrected", claim="corrected-claim")]
    conflict = service.ingest(different)
    assert conflict.status_code == 409 and conflict.json()["code"] == "event_conflict"
    malformed = service.request("POST", "/api/v1/lineage", "producer", content=b'not-json')
    assert malformed.status_code == 400
    unsupported = service.ingest({**start, "schemaURL": "https://openlineage.io/spec/10-0-0/OpenLineage.json"})
    assert unsupported.status_code == 422
    service.advance()
    first = issue(service)
    original_report = get_report(service, first)
    assert original_report["rows"][0]["observations"][0]["claim"]["agreementId"] == "original-claim"

    unauthorized = service.request("POST", CORRECT, "reader", json=correction(original, different))
    assert unauthorized.status_code == 403
    assert service.request("POST", REPLAY, "operator").status_code == 403
    assert service.request("POST", REDUCE, "maintainer", params={"before": "today"}).status_code == 422
    replace = correction(original, different)
    replacement = apply_correction(service, replace)
    assert apply_correction(service, replace, 200) == replacement
    assert apply_correction(service, {**replace, "reason": "Changed"}, 409)["code"] == "command_conflict"
    assert apply_correction(service, correction(original), 409)["code"] == "stale_evidence"
    assert service.ingest(start).json() == original
    assert service.ingest(different).json() == replacement

    gap_data = {"sourceId": "airflow-fixture", "scopeId": "crm-billing",
                "interval": {"start": "2026-11-23T09:00:00Z", "end": "2026-11-23T10:00:00Z"},
                "reason": "A delivery was lost", "status": "unresolved"}
    with service.store.connect() as connection, connection.cursor() as cursor:
        _head(cursor)
        gap = _append(cursor, Actor("monitor-fixture", frozenset(), "airflow-fixture"),
                      service.time, "coverage_gap", Jsonb(gap_data))
    service.advance()
    item, = graph(service)["items"]
    assert item["edge"]["dataset"]["name"] == "crm.corrected"
    assert item["receipts"] == [completed["receiptId"], replacement["receiptId"]]
    previous_finding = original_report["rows"][0]["findingDetails"][0]["id"]
    corrected_snapshot = issue(service)
    assert [item["status"] for item in history(service, previous_finding)] == ["issued", "withdrawn"]

    diagnostic_path = f"/api/v1/operator/diagnostics/{conflict.json()['receiptId']}"
    raw = service.request("GET", diagnostic_path, "operator").raise_for_status().json()
    assert json.loads(raw["rawPayload"]) == different
    assert service.request("POST", REDUCE, "operator", params={"before": "2026-11-24T00:00:00Z"}).status_code == 403
    cutoff = {"before": "2026-11-23T12:00:00Z"}
    assert service.request("POST", REDUCE, "maintainer", params=cutoff).json() == {"removed": 0}
    cutoff = {"before": "2026-11-23T12:00:00.0000001Z"}
    # Four run updates, the rejected conflict and the correction body.
    assert service.request("POST", REDUCE, "maintainer", params=cutoff).json() == {"removed": 6}
    assert service.request("POST", REDUCE, "maintainer", params=cutoff).json() == {"removed": 0}

    report_before = service.report()
    assert rebuild(service)["matchesActive"] is True
    assert graph(service)["items"] == [item]
    assert service.report() == report_before
    assert issue(service) == corrected_snapshot
    assert get_report(service, first) == original_report
    assert "rawPayload" not in service.request("GET", diagnostic_path, "operator").raise_for_status().json()
    assert service.request("GET", diagnostic_path, "operator").json()["code"] == "event_conflict"
    assert service.ingest(start).json() == original
    assert normalized(service, original)["normalized"] == start
    corrected = normalized(service, replacement)
    _component_validator(openapi_contract, "Evidence").validate(corrected)
    assert corrected["sourceId"] == "airflow-fixture"
    assert corrected["normalized"] == different
    assert corrected["correction"] == {"sourceId": "airflow-fixture", "action": "replace", "subject": "maintainer",
                                       "reason": replace["reason"], "originalReceiptId": original["receiptId"],
                                       "supersedesReceiptId": original["receiptId"]}
    with service.store.connect() as connection:
        assert connection.execute("SELECT * FROM projection_gap").fetchall() == [
            {"position": gap["checkpoint"], "data": gap_data},
        ]
        assert connection.execute("SELECT count(*) AS total FROM raw_submission").fetchone()["total"] == 0

    withdrawn = apply_correction(service, correction(replacement))
    service.advance()
    assert graph(service)["items"] == []
    withdrawal = normalized(service, withdrawn)
    _component_validator(openapi_contract, "Evidence").validate(withdrawal)
    assert withdrawal["normalized"] is None and withdrawal["correction"]["originalReceiptId"] == original["receiptId"]
    issue(service)
    new_finding = get_report(service, corrected_snapshot)["rows"][0]["findingDetails"][0]["id"]
    assert history(service, new_finding)[-1]["status"] == "withdrawn"


def test_correction_uses_original_binding_and_anchored_mapping(service):
    configure(service)
    delegated, unrelated, remapped = "store://original-delegate", "store://late-delegate", "store://new-mapping"
    for identity in (delegated, unrelated, remapped):
        service.register("register_endpoint", endpoint(identity))
    register_source(service, delegatedEndpointIds=[delegated])
    original_event = event(inputs=[data(CUSTOMER)])
    original = ingest(service, original_event)
    baseline = normalized(service, original)["admission"]
    service.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", remapped))
    register_source(service, jobScopes=[], delegatedEndpointIds=[unrelated])

    poison = {**original_event, "inputs": [data("unmapped", counterpart=unrelated)]}
    assert apply_correction(service, correction(original, poison), 403)["code"] == "endpoint_claim_unscoped"
    mismatch = {**original_event, "job": {"namespace": JOBS, "name": "other"}}
    assert apply_correction(service, correction(original, mismatch), 403)["code"] == "correction_run_mismatch"
    invalid = {**original_event, "schemaURL": "https://example.invalid/not-supported"}
    assert apply_correction(service, correction(original, invalid), 422)["path"] == "/replacement/schemaURL"

    replacement = {**original_event, "inputs": [data("crm.new"), data("can-name", counterpart=delegated)]}
    accepted = apply_correction(service, correction(original, replacement))
    updated = normalized(service, accepted)["admission"]
    assert updated["jobEndpoint"] == baseline["jobEndpoint"]
    assert updated["mappingCheckpoint"] == baseline["mappingCheckpoint"]
    assert [item["endpoint"]["endpointId"] for item in updated["datasets"]] == [PROVIDER, delegated]
    service.advance()
    assert {item["edge"]["providerId"] for item in graph(service)["items"]} == {PROVIDER, delegated}
    assert rebuild(service)["matchesActive"] is True


def test_replacements_cannot_collide_and_concurrent_corrections_cannot_fork(service):
    configure(service)
    run = str(uuid4())
    earlier = ingest(service, event("10:00", kind="START", run=run, inputs=[data(CUSTOMER)]))
    target = ingest(service, event("11:00", run=run))
    existing_key = event("10:00", kind="START", run=run, inputs=[data(CUSTOMER)])
    assert apply_correction(service, correction(target, existing_key), 409)["code"] == "event_conflict"
    moved_event = event("11:10", run=run)
    moved = apply_correction(service, correction(target, moved_event))
    duplicate = service.ingest(moved_event)
    assert duplicate.status_code == 200 and duplicate.json() == moved
    commands = [correction(moved), correction(moved, event("11:30", run=run))]
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(lambda command: service.request("POST", CORRECT, "maintainer", json=command), commands))
    assert sorted(result.status_code for result in responses) == [201, 409]
    assert next(result for result in responses if result.status_code == 409).json()["code"] == "stale_evidence"
    service.advance()
    if items := graph(service)["items"]:
        assert len(items) == 1 and items[0]["eventTime"] == "2026-11-23T11:30:00Z"
        assert earlier["receiptId"] in items[0]["receipts"]


def test_retry_of_withdrawn_replacement_cannot_restore_its_movement(service):
    configure(service)
    update = event(inputs=[data(CUSTOMER)])
    original = ingest(service, update)
    moved = {**update, "eventTime": "2026-11-23T11:20:00Z"}
    replaced = apply_correction(service, correction(original, moved))
    apply_correction(service, correction(replaced))
    service.advance()
    retry = service.ingest(moved)
    assert retry.status_code == 200 and retry.json() == replaced
    conflict = service.ingest({**moved, "inputs": [data("crm.other")]})
    assert conflict.status_code == 409
    service.advance()
    assert graph(service)["items"] == []


def test_alias_rebuild_joins_history_preserves_pre_alias_authority_and_rejects_cycles(service):
    configure(service)
    finance, canonical_id = "store://finance", "store://shared"
    service.register("register_endpoint", endpoint(finance))
    service.register("register_endpoint", endpoint(canonical_id, environment="test"))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "fin.*", finance))
    crm = ingest(service, event("10:30", inputs=[data(CUSTOMER)]))
    ledger_copy = normalized(service, crm)
    ingest(service, event("10:40", inputs=[data("fin.payments")]))
    unmatched_events = [ingest(service, event(at, inputs=[data("raw.customer")])) for at in ("10:50", "11:00")]
    service.advance()
    items = graph(service)["items"]
    provisional = items[-1]["edge"]["providerId"]
    assert provisional.startswith(PROVISIONAL_PREFIX) and items[-2]["edge"]["providerId"] == provisional
    assert [item["edge"]["providerId"] for item in items[:2]] == [PROVIDER, finance]

    declare(service, selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}])
    aliased = alias(service, PROVIDER, canonical_id)
    alias(service, provisional, PROVIDER)
    assert service.request("GET", OBSERVATIONS, params={"minCheckpoint": aliased["checkpoint"]}).status_code == 202
    with _snapshot(service.store, None) as (cursor, before):
        service.advance(batch_size=1)
        assert before < aliased["checkpoint"]
        providers = cursor.execute("SELECT DISTINCT provider_id FROM graph_observation").fetchall()
        assert {row["provider_id"] for row in providers} == {PROVIDER, finance, provisional}

    new = graph(service)["items"]
    assert [item["edge"]["providerId"] for item in new] == [canonical_id, finance, canonical_id, canonical_id]
    assert new[0]["edge"]["providerEnvironment"] == "test"
    assert new[0]["originDatasets"][0]["originalEndpointId"] == PROVIDER
    assert [normalized(service, receipt)["admission"]["datasets"][0]["endpoint"]["endpointId"]
            for receipt in unmatched_events] == [provisional, provisional]
    assert normalized(service, crm) == ledger_copy
    report = service.report()
    governed = next(row for row in report["rows"] if row["edge"]["dataset"]["name"] == CUSTOMER)
    assert governed["primary"] == "governed_flow"
    assert governed["edge"]["providerId"] == canonical_id
    revision = service.request("GET", "/api/v1/agreements/agreement").raise_for_status().json()["revisions"][0]
    assert revision["providerId"] == PROVIDER
    assert all(item["endpointId"] != PROVIDER for item in graph(service, ENDPOINTS)["items"])
    cycle = {"version": 1, "commandId": str(uuid4()), "kind": "set_alias",
             "data": {"fromEndpointId": canonical_id, "toEndpointId": PROVIDER}}
    forbidden = service.request("POST", REGISTRY, "producer", json=cycle)
    assert forbidden.status_code == 403
    rejected = service.request("POST", REGISTRY, "operator", json=cycle)
    assert rejected.status_code == 409 and rejected.json()["code"] == "alias_cycle"
    assert rebuild(service)["matchesActive"] is True
    assert graph(service)["items"] == new


def test_alias_and_future_activations_enforce_agreement_selector_and_interval_overlap(service):
    configure(service)
    secondary = "store://other-crm"
    service.register("register_endpoint", endpoint(secondary))
    a = {"namespace": NAMESPACE, "name": "crm.*"}
    b = {"namespace": NAMESPACE, "name": CUSTOMER}
    declare(service, "left", selectors=[a], validTo="2026-11-23T11:00:00Z")
    declare(service, "right", selectors=[b], providerId=secondary)
    command = {"version": 1, "commandId": "alias-two", "kind": "set_alias",
               "data": {"fromEndpointId": secondary, "toEndpointId": PROVIDER}}
    result = service.request("POST", REGISTRY, "operator", json=command)
    assert result.status_code == 409 and result.json()["code"] == "agreement_overlap"
    assert result.json()["conflictingAgreementId"] == "left"
    submit(service, "suspend_agreement", transition("right"))
    prior = alias(service, secondary, PROVIDER)
    assert service.request("POST", REGISTRY, "operator", json={**command, "commandId": "other"}).status_code == 409

    submit(service, "propose_agreement", proposal("third", providerId=secondary, selectors=[b]))
    overlap = {"version": 1, "commandId": str(uuid4()), "kind": "activate_agreement", "data": transition("third")}
    result = service.request("POST", REGISTRY, "provider", json=overlap)
    assert result.status_code == 409 and result.json()["conflictingAgreementId"] == "left"
    submit(service, "activate_agreement", transition("third", at="2026-11-23T11:00:00Z"))
    service.advance()
    assert rebuild(service)["checkpoint"] > prior["checkpoint"]


def test_online_rebuild_catches_up_before_atomic_cutover(service, monkeypatch):
    configure(service)
    ingest(service, event("10:30", inputs=[data(CUSTOMER)]))
    service.advance()
    expected = graph(service)
    stage = projection._stage
    replay_checkpoints = []

    def concurrent_append(cursor, checkpoint, window, *, create):
        stage(cursor, checkpoint, window, create=create)
        replay_checkpoints.append(checkpoint)
        if create:
            ingest(service, event("11:00", inputs=[data("crm.new")]))
            service.advance()

    monkeypatch.setattr(projection, "_stage", concurrent_append)
    with _snapshot(service.store, None) as (cursor, before):
        replayed = rebuild(service)
        assert before == expected["checkpoint"]
        assert cursor.execute("SELECT count(*) AS total FROM graph_observation").fetchone()["total"] == 1
    assert replay_checkpoints == [expected["checkpoint"], expected["checkpoint"] + 1]
    assert replayed["matchesActive"] is True and replayed["checkpoint"] == replay_checkpoints[-1]
    assert [item["edge"]["dataset"]["name"] for item in graph(service)["items"]] == [CUSTOMER, "crm.new"]


def test_rebuild_preserves_active_generation_if_publish_fails_and_repairs_materialized_loss(service):
    configure(service)
    ingest(service, event(inputs=[data(CUSTOMER)]))
    service.advance()
    expected = graph(service)

    with service.store.connect() as connection:
        generation = connection.execute("SELECT generation FROM projection_checkpoint").fetchone()
        connection.execute("""
            CREATE FUNCTION refuse_replay() RETURNS trigger LANGUAGE plpgsql AS
            $$ BEGIN RAISE EXCEPTION 'test publish failure'; END; $$;
            CREATE TRIGGER fail_replay BEFORE INSERT ON graph_observation
              FOR EACH ROW EXECUTE FUNCTION refuse_replay();
        """)
    with pytest.raises(psycopg.errors.RaiseException, match="test publish failure"):
        projection.rebuild_projection(service.store)
    assert graph(service) == expected
    with service.store.connect() as connection:
        assert connection.execute("SELECT generation FROM projection_checkpoint").fetchone() == generation
        connection.execute("DROP TRIGGER fail_replay ON graph_observation")
        connection.execute("DELETE FROM graph_observation")
    assert graph(service)["items"] == []
    assert rebuild(service)["matchesActive"] is False
    assert graph(service) == expected
    assert rebuild(service)["matchesActive"] is True


def test_replay_uses_recorded_configured_transit_window(service):
    from glineage.storage import Store

    service.store = Store(service.dsn, transit_window=600)
    configure_transit(service)
    ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER)],
                          outputs=[output("middle", pair=lineage((CUSTOMER,)))]))
    ingest(service, event("11:00", job="relay-b", inputs=[data("middle")],
                          outputs=[output("final.csv", pair=lineage(("middle",)))]))
    service.advance()
    assert graph(service)["items"] == []
    assert projection.rebuild_projection(service.store)["matchesActive"] is True
    with service.store.connect() as connection:
        assert connection.execute("SELECT transit_window_seconds FROM projection_checkpoint").fetchone() == {
            "transit_window_seconds": 600,
        }


def test_late_upstream_and_correction_rematerialize_an_existing_transit_delivery(service):
    configure_transit(service)
    final = ingest(service, event("11:00", job="relay-b", inputs=[data("middle", delivery="handoff")],
                                  outputs=[output("final.csv", pair=lineage(("middle",)))]))
    service.advance()
    assert graph(service)["items"] == []
    first = ingest(service, event("10:59", job="relay-a", inputs=[data(CUSTOMER)],
                                  outputs=[output("middle", delivery="handoff", pair=lineage((CUSTOMER,)))]))
    service.advance()
    confirmed, = graph(service)["items"]
    assert confirmed["strength"] == "confirmed"
    assert confirmed["receipts"] == [final["receiptId"], first["receiptId"]]
    ambiguous = ingest(service, event("10:58", job="relay-a", inputs=[data(CUSTOMER)],
                                      outputs=[output("middle", delivery="handoff", pair=lineage((CUSTOMER,)))]))
    service.advance()
    assert [item["strength"] for item in graph(service)["items"]] == ["inferred"]
    apply_correction(service, correction(ambiguous))
    service.advance()
    assert graph(service)["items"] == [confirmed]
    assert rebuild(service)["matchesActive"] is True


def test_opaque_large_numbers_survive_replay_without_entering_projection_json(service):
    configure(service)
    update = event(inputs=[data(CUSTOMER, facets={
        "opaque": facet("https://example.com/opaque-schema", value="placeholder"),
    })])
    raw = json.dumps(update).replace('"placeholder"', "1e6000")
    response = service.request("POST", "/api/v1/lineage", "producer", content=raw)
    assert response.status_code == 201
    service.advance()
    item, = graph(service)["items"]
    assert item["edge"]["dataset"]["name"] == CUSTOMER
    assert rebuild(service)["matchesActive"] is True
    evidence = parse_json_document(service.request("GET", f"/api/v1/evidence/{response.json()['receiptId']}").content)
    # The unrelated facet stays out of the normalized record and keeps its exact value in the raw original.
    assert "opaque" not in evidence["normalized"]["inputs"][0]["facets"]
    assert evidence["original"]["inputs"][0]["facets"]["opaque"]["value"] == Decimal("1e6000")


def test_concurrent_alias_and_agreement_activation_cannot_combine_conflicting_scopes(service):
    configure(service)
    secondary = "store://secondary"
    service.register("register_endpoint", endpoint(secondary))
    declare(service, "left", selectors=[{"namespace": NAMESPACE, "name": "crm.*"}])
    submit(service, "propose_agreement", proposal(
        "right", providerId=secondary, selectors=[{"namespace": NAMESPACE, "name": CUSTOMER}],
    ))
    commands = [
        ("operator", "set_alias", {"fromEndpointId": secondary, "toEndpointId": PROVIDER}),
        ("provider", "activate_agreement", transition("right")),
    ]

    def request(item):
        actor, kind, data = item
        return service.request("POST", REGISTRY, actor, json={
            "version": 1, "commandId": str(uuid4()), "kind": kind, "data": data,
        })

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(request, commands))
    assert sorted(result.status_code for result in responses) == [201, 409]
    assert next(result for result in responses if result.status_code == 409).json()["code"] == "agreement_overlap"
