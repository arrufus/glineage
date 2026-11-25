"""Measure the packaged service against a named workload profile.

`conformance/reference-workload.json` holds the profiles. `local-reference` qualifies the package locally and in CI.
`pilot` encodes the pilot owner's targets: until its status is `agreed`, a run reports its measurements but never
qualifies the pilot.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import chain
import json
from math import ceil
import os
from pathlib import Path
import platform
from threading import Event
from time import monotonic, perf_counter, sleep
from uuid import uuid4

import httpx
import psycopg

from check_m5 import EMITTER, LINEAGE, Project, ROOT, headers_by_role, require
from glineage.quickstart import JOB, SOURCE
from glineage.sdk import run_event, share_facet


QUALIFYING_STATUSES = ("reference", "agreed")


def load_profile(path, name):
    """Return one workload profile with its name, from a version 2 profile set or a version 1 single profile."""
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if document.get("version") == 1:
        if name not in (None, document["profile"]):
            raise ValueError(f"{path} holds only the {document['profile']} profile")
        return {"status": "reference", **document}
    if document.get("version") != 2 or name not in document.get("profiles", {}):
        raise ValueError(f"{path} has no workload profile named {name}")
    profile = document["profiles"][name]
    if profile.get("status") not in ("reference", "proposed", "agreed"):
        raise ValueError(f"Profile {name} needs a status of reference, proposed or agreed")
    if profile["status"] == "agreed" and not (profile.get("decision") or {}).get("agreedAt"):
        raise ValueError(f"Agreed profile {name} must record when the pilot owner agreed it")
    return {"profile": name, **profile}


def _write(client, path, headers, body):
    return client.post(path, json=body, headers=headers).raise_for_status().json()


def fixture(client, headers, scope_id, start):
    environment = f"reference-{scope_id}"
    warehouse = f"warehouse://{environment}"
    provider, consumer = f"store://{environment}", f"app://{environment}"
    job_names = ("reference-batch", "reference-stream")
    jobs = [{"namespace": JOB["namespace"], "name": f"{kind}-{scope_id}"} for kind in job_names]

    def registry(kind, name, data, actor="operator"):
        return _write(client, "/api/v1/registry/commands", headers[actor], {
            "kind": kind, "version": 1, "commandId": f"{environment}:{kind}:{name}", "data": data,
        })

    for endpoint, kind in ((provider, "data_store"), (consumer, "application")):
        registry("register_endpoint", endpoint, {
            "endpointId": endpoint, "endpointType": kind, "environment": environment, "partyId": "quickstart-crm",
        })
    registry("register_mapping", "data", {
        "entityKind": "dataset", "namespace": warehouse, "name": "crm.*", "endpointId": provider,
    })
    for job, processing in zip(jobs, ("batch", "streaming"), strict=True):
        registry("register_mapping", processing, {
            "entityKind": "job", **job, "endpointId": consumer, "processingType": processing,
        })
    # A transit store between two applications, in its own environment, exercises transit projection beside a scope.
    transit_environment = f"{environment}-transit"
    hub, writer, reader = (f"store://{transit_environment}-hub", f"app://{transit_environment}-writer",
                           f"app://{transit_environment}-reader")
    for endpoint, kind, transit in ((hub, "data_store", True), (writer, "application", False), (reader, "application", False)):
        registry("register_endpoint", endpoint, {"endpointId": endpoint, "endpointType": kind, "environment": transit_environment,
                                                 "partyId": "quickstart-crm", "transit": transit})
    hub_namespace = f"warehouse://{transit_environment}"
    registry("register_mapping", "hub", {"entityKind": "dataset", "namespace": hub_namespace, "name": "handoff.*",
                                         "endpointId": hub})
    relay_jobs = [{"namespace": JOB["namespace"], "name": f"reference-{role}-{scope_id}"} for role in ("writer", "reader")]
    for job, endpoint in zip(relay_jobs, (writer, reader), strict=True):
        registry("register_mapping", job["name"], {"entityKind": "job", **job, "endpointId": endpoint})
    registry("register_source", "source", {"sourceId": SOURCE, "environment": "production",
                                           "jobScopes": [JOB, *jobs, *relay_jobs]})
    selection = {"namespace": warehouse, "name": "crm.*"}
    registry("register_scope", "scope", {"scopeId": environment, "sourceId": SOURCE, "endpointId": provider,
             "direction": "outbound", "dataset": selection, "counterpartyEndpointIds": [consumer], "effectiveFrom": start.isoformat()})
    registry("propose_agreement", "proposal", {"agreementId": environment, "revisionId": "v1", "purpose": "Reference workload",
             "providerId": provider, "consumerId": consumer, "selectors": [selection], "validFrom": start.isoformat(),
             "cadenceSeconds": 3600, "cadenceTolerance": 0}, "steward")
    registry("activate_agreement", "activate",
             {"agreementId": environment, "revisionId": "v1", "effectiveAt": start.isoformat()}, "steward")
    transit = {"environment": transit_environment, "namespace": hub_namespace, "jobs": relay_jobs}
    return environment, warehouse, jobs, transit


def handoffs(count, transit, event_at):
    """Writer and reader runs that hand one delivery each through the transit store."""
    writer, reader = transit["jobs"]
    events = []
    for index in range(count):
        dataset = {"namespace": transit["namespace"], "name": "handoff.reference"}
        delivery = f"handoff-{index}"
        at = event_at + timedelta(seconds=10 * index)
        written = {**dataset, "outputFacets": {"glineage_share": share_facet(EMITTER, "output", delivery_id=delivery)}}
        read = {**dataset, "inputFacets": {"glineage_share": share_facet(EMITTER, "input", delivery_id=delivery)}}
        events.append(run_event(EMITTER, event_type="COMPLETE", event_time=at.isoformat(), run_id=uuid4(), job=writer,
                                outputs=[written]))
        events.append(run_event(EMITTER, event_type="COMPLETE", event_time=(at + timedelta(seconds=5)).isoformat(),
                                run_id=uuid4(), job=reader, inputs=[read]))
    return events


def confirmed_observations(client, headers, environment, checkpoint):
    total, cursor = 0, None
    while True:
        params = {"environment": environment, "minCheckpoint": checkpoint, **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/v1/observations", params=params, headers=headers).raise_for_status().json()
        if page.get("status") == "pending":
            return None
        total += sum(item["strength"] == "confirmed" for item in page["items"])
        if not (cursor := page.get("cursor")):
            return total


def updates(index, datasets, event_at, warehouse, jobs):
    dataset = {"namespace": warehouse, "name": f"crm.dataset-{index % datasets:03}"}
    streaming = index % 2 == 1
    job = jobs[int(streaming)]
    if streaming:
        dataset["inputFacets"] = {"glineage_share": share_facet(EMITTER, "input", delivery_id=f"delivery-{index}")}
    run_id = uuid4()
    pairs = (("RUNNING", [dataset]), ("RUNNING", [dataset])) if streaming else (("START", [dataset]), ("COMPLETE", []))
    return [run_event(EMITTER, event_type=kind, event_time=(event_at + timedelta(milliseconds=2 * index + offset)).isoformat(),
                      run_id=run_id, job=job, inputs=inputs) for offset, (kind, inputs) in enumerate(pairs)]


def sample(dsn, finished, seconds):
    points = []
    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as connection:
        while not finished.is_set():
            points.append(connection.execute("""
                SELECT l.position - p.position,
                       (SELECT count(*) FROM pg_stat_activity
                         WHERE datname = current_database() AND wait_event_type = 'Lock'
                           AND query LIKE 'SELECT position FROM ledger_head%')
                FROM ledger_head l CROSS JOIN projection_checkpoint p
            """).fetchone())
            finished.wait(seconds)
    return points


def percentile(values, fraction):
    if not values:
        raise RuntimeError("The reference workload did not collect latency samples")
    return round(sorted(values)[ceil(len(values) * fraction) - 1], 3)


def measure(project, dsn, profile):
    runs, datasets, writers, readers = (profile[key] for key in ("runs", "datasets", "writers", "reportReaders"))
    transit_count = profile.get("transitHandoffs", 0)
    require(all(type(item) is int and item > 0 for item in (runs, datasets, writers, readers)) and runs >= datasets
            and type(transit_count) is int and transit_count >= 0,
            "Reference workload needs positive counts and at least one run per dataset")
    anchor = datetime.now(timezone.utc).replace(microsecond=0)
    state_start = anchor - timedelta(hours=1)
    plan = anchor - timedelta(minutes=15)
    report_at = anchor + timedelta(minutes=2)
    headers = headers_by_role(project.auth())
    finished = Event()

    def open_client():
        return httpx.Client(base_url=project.base, timeout=20, trust_env=False)

    with open_client() as client:
        environment, warehouse, jobs, transit = fixture(client, headers, uuid4().hex[:10], state_start)
        scope = {"environment": environment, "reportEnd": report_at.isoformat(), "lookbackSeconds": 3600}
        baseline = client.get("/api/v1/operator/status", headers=headers["operator"]).raise_for_status().json()

        def ingest(indices):
            times, receipts = [], []
            with open_client() as session:
                for index in indices:
                    for event in updates(index, datasets, plan, warehouse, jobs):
                        before = perf_counter()
                        receipts.append(_write(session, LINEAGE, headers["producer"], event))
                        times.append((perf_counter() - before) * 1000)
            return times, receipts

        def read():
            times = []
            with open_client() as session:
                while not finished.is_set():
                    before = perf_counter()
                    _write(session, "/api/v1/reports/preview", headers["reader"], scope)
                    times.append((perf_counter() - before) * 1000)
                    finished.wait(0.05)
            return times

        with ThreadPoolExecutor(max_workers=writers + readers + 1) as pool:
            sampler = pool.submit(sample, dsn, finished, profile["lockSampleSeconds"])
            query_workers = [pool.submit(read) for _ in range(readers)]
            started = monotonic()
            try:
                work = [pool.submit(ingest, range(shard, runs, writers)) for shard in range(writers)]
                measured = [worker.result() for worker in work]
            finally:
                finished.set()
            elapsed = monotonic() - started
            query = list(chain.from_iterable(worker.result() for worker in query_workers))
            points = sampler.result()

        ingest_times = list(chain.from_iterable(times for times, _ in measured))
        receipts = list(chain.from_iterable(receipts for _, receipts in measured))
        require(len({receipt["receiptId"] for receipt in receipts}) == 2 * runs, "An expected ingest receipt was lost or reused")
        target = max(receipt["checkpoint"] for receipt in receipts)
        before = monotonic()
        status = {"checkpoint": -1}
        catchup_budget = profile["budgets"]["projectionCatchupSeconds"]
        while monotonic() - before < catchup_budget and status["checkpoint"] < target:
            response = client.get("/api/v1/observations", params={"environment": environment, "minCheckpoint": target},
                                  headers=headers["reader"])
            response.raise_for_status()
            status = response.json()
            if status["checkpoint"] < target:
                sleep(0.05)
        catchup = monotonic() - before
        require(status["checkpoint"] >= target, "The projector exceeded the reference catch-up budget")
        checkpoint = _write(client, "/api/v1/coverage/commands", headers["monitor"], {
            "commandId": f"{environment}:completed", "kind": "checkpoint", "scopeId": environment,
            "interval": {"start": state_start.isoformat(), "end": anchor.isoformat()},
        })
        require(checkpoint["checkpoint"] > target, "Checkpoint was written before all receipts were durable")
        elapsed_checkpoint = monotonic()
        while True:
            report = _write(client, "/api/v1/reports/preview", headers["reader"], {**scope, "minCheckpoint": checkpoint["checkpoint"]})
            if report.get("status") != "pending":
                break
            require(monotonic() - elapsed_checkpoint < catchup_budget, "Checkpoint did not enter the report")
            sleep(0.05)
        final = client.get("/api/v1/operator/status", headers=headers["operator"]).raise_for_status().json()
        require(final["ingest"]["accepted"] - baseline["ingest"]["accepted"] == 2 * runs, "Ingest counters diverged")
        observations = sum(len(row["observations"]) for row in report["rows"])
        require(observations == runs and len(report["rows"]) == datasets, "Delivery counts diverged after projection")
        require(report["coverage"]["edges"]["instrumented"] == datasets, "The checkpoint did not qualify all selected edges")

        # Transit handoffs follow the main workload and must project within their own budget.
        transit_started = monotonic()
        transit_receipts = [_write(client, LINEAGE, headers["producer"], event) for event in handoffs(transit_count, transit, plan)]
        transit_sent = monotonic()
        transit_target = max((receipt["checkpoint"] for receipt in transit_receipts), default=0)
        confirmed = None
        while monotonic() - transit_sent < profile["budgets"].get("transitCatchupSeconds", catchup_budget):
            confirmed = confirmed_observations(client, headers["reader"], transit["environment"], transit_target)
            if confirmed is not None:
                break
            sleep(0.05)
        transit_catchup = monotonic() - transit_sent
        require(confirmed == transit_count, "Transit handoffs did not project as confirmed deliveries within the budget")
        after = client.get("/api/v1/operator/status", headers=headers["operator"]).raise_for_status().json()
        require(after["ingest"]["accepted"] - baseline["ingest"]["accepted"] == 2 * runs + 2 * transit_count,
                "Ingest counters diverged after transit handoffs")

    require(points, "The reference workload did not collect projection and lock samples")
    result = {
        "profile": profile["profile"], "configuration": profile, "measuredAt": datetime.now(timezone.utc).isoformat(),
        "host": {"os": platform.system(), "architecture": platform.machine()}, "serviceVersion": final["version"],
        "ingest": {"accepted": len(receipts), "seconds": round(elapsed, 3), "eventsPerSecond": round(len(receipts) / elapsed, 3),
                   "p50Milliseconds": percentile(ingest_times, 0.5), "p95Milliseconds": percentile(ingest_times, 0.95)},
        "reports": {"samples": len(query), "p50Milliseconds": percentile(query, 0.5), "p95Milliseconds": percentile(query, 0.95)},
        "projection": {"observations": observations, "maxSampledLagEntries": max(lag for lag, _ in points),
                       "catchupSeconds": round(catchup, 3), "finalLagEntries": final["projectionLag"]},
        "transit": {"handoffs": transit_count, "events": len(transit_receipts),
                    "sendSeconds": round(transit_sent - transit_started, 3), "catchupSeconds": round(transit_catchup, 3),
                    "confirmedObservations": confirmed},
        "ledgerLock": {"samples": len(points), "samplesWithWaitingWriters": sum(waiting > 0 for _, waiting in points),
                       "peakWaitingWriters": max(waiting for _, waiting in points)},
    }
    budgets = profile["budgets"]
    result["withinReferenceBudgets"] = (
        result["ingest"]["p95Milliseconds"] <= budgets["ingestP95Milliseconds"]
        and result["reports"]["p95Milliseconds"] <= budgets["reportP95Milliseconds"]
        and catchup <= catchup_budget and final["projectionLag"] == 0
        and transit_catchup <= budgets.get("transitCatchupSeconds", catchup_budget)
    )
    result["targetStatus"] = profile["status"]
    result["qualifies"] = result["withinReferenceBudgets"] and profile["status"] in QUALIFYING_STATUSES
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="Name of the disposable Compose project")
    parser.add_argument("--port", type=int, default=int(os.environ.get("GLINEAGE_QUICKSTART_PORT", "8088")))
    parser.add_argument("--profile", type=Path, default=ROOT / "conformance/reference-workload.json",
                        help="Workload profile file")
    parser.add_argument("--profile-name", default="local-reference", help="Profile to run from the file")
    parser.add_argument("--results", type=Path)
    options = parser.parse_args()
    dsn = os.environ.get("GLINEAGE_TEST_DSN")
    if not dsn:
        parser.error("Set GLINEAGE_TEST_DSN to the disposable quickstart database")
    try:
        selected = load_profile(options.profile, options.profile_name)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    result = measure(Project(options.project, options.port), dsn, selected)
    output = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if options.results:
        options.results.write_text(output)
    print(output, end="")
    if not result["withinReferenceBudgets"]:
        parser.exit(1, f"The {selected['profile']} workload exceeded its budget\n")
    if not result["qualifies"]:
        parser.exit(1, f"The {selected['profile']} targets are {selected['status']}, not agreed, so this run cannot qualify the pilot\n")
