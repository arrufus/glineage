"""Build a long ledger at the pilot profile's rates in a disposable schema, and time projection and rebuild on it.

The ledger starts with the reference workload's fixture, then adds traffic hour by hour: runs over the profile's
datasets, transit hand-offs, and a checkpoint and heartbeat for the monitoring scope. The service's clock follows the
events, so receipts arrive as they would. Ingest runs in process with the projector off. Then the tool times live
projection as it catches up, in the projector's batches, and a full rebuild.

With --reads, it then times previews of each environment's report, and reads of a report issued for it, through the API
in process. With --discovery N, the last hour also carries N runs that read datasets no mapping covers, and a tenth as
many runs of jobs outside the source's scopes, and the tool times M12's discovery reads on the ledger. With --checks N,
it times M13's checks of registry commands N times each: proposals for the busiest edge and for every dataset in its
namespace, a revision with its activation or amendment, a classification override, a supersession and, with --discovery,
an endpoint group and a scope. It also times what awaits the ledger's party. With --browser, it also starts the service
on the ledger and times the report page, an edge's detail and the report's graph in a browser. The interface must be
built into the package, as for check_m10. With --index-costs, after the rebuild it drops the three indexes M14 adds,
rebuilds again without them, and times creating them as migration 0014 does, on the same ledger. With --registers N, it
registers two versions of a contract for the busiest dataset, which its agreement maps, adds boundary flows in the last
hour, and times M14's reads N times each: the consumer register for the busiest dataset and for its provider and
consumer, impact between the two versions and of an attribute change, the transfer register, and exports of the
dataset's register, the provider's and the consumer's, which are the largest, and the transfer register. With
--browser too, it times the dataset page, an endpoint's page, the impact view and the transfer register. With --policies
N, it registers a policy for the environment and times M15's checks N times each: of an issued report and of a preview,
each beside the preview itself. Then it schedules the environment's report hourly, and times N scheduled runs, from claim
to queued webhook, each beside issuing the same window by hand. With --browser too, it times a scheduled report's page,
an issued report's page and a preview's page, each with its policies, the operations page and a schedule's runs.
With --harvested N, before projection catches up, it registers a harvested scope over the environment's provider and N
dashboards, each reading three of the workload's datasets every hour, and runs M16's harvester kit over every hour of
the ledger, so the rebuild, the reads and the registers all carry harvested consumers. The last hour is a busy one, of
--busy-reads recorded reads, 100,000 by default, and its poll is timed on its own against the harvester's 15 minutes.

measure_m5 checks the profile's ingest, report and catch-up budgets. This tool checks the page-load and rebuild budgets,
pageP95Milliseconds, pageFirstOpenMilliseconds and rebuildSeconds, and holds checks, M14's reads and M15's check of an
issued report to reportP95Milliseconds, for those the profile sets. A check of a preview and a scheduled run may each add
at most 10% to the median of what they stand beside. It exits 1 when one is missed. Only a ledger as long as the
profile's period can show that a rebuild meets its budget.

An hour carries a share of the profile's peak hour, a tenth by default. At that share, 672 hours, 28 days, give about
350,000 ledger entries.
"""

import argparse
import cProfile
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import pstats
from secrets import token_urlsafe
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode
from uuid import uuid4

from fastapi.testclient import TestClient

from check_m1 import CONFORMANCE, running_service, test_schema
from check_m5 import headers_by_role
from glineage import db
from glineage.api import create_app
from glineage.auth import AuthConfig, Authenticator
from glineage.harvest import Config, Harvester, ObjectRead, Platform, Read
from glineage.projection import project_batch, rebuild_projection
from glineage.quickstart import SOURCE, _credentials
from glineage.schedules import Runner
from glineage.sdk import run_event, share_facet
from glineage.storage import Store
from glineage.webhooks import queue
from measure_m5 import EMITTER, LINEAGE, fixture, load_profile, percentile, updates


ROOT = Path(__file__).resolve().parents[1]


def tool_credentials():
    """The quickstart's principals, and one that checks every kind of write and reads what each would change."""
    result = _credentials()
    result["principals"]["checker"] = {
        "permissions": ["registry:write", "agreement:write", "contract:write", "classification:write", "graph:read",
                        "diagnostics:read"],
        "partyIds": ["quickstart-crm"],
    }
    result["tokens"][token_urlsafe(32)] = "checker"
    # Opens the operations page, which reads schedules under graph:read and deliveries under operator:read.
    result["principals"]["on-call"] = {"permissions": ["operator:read", "graph:read"]}
    result["tokens"][token_urlsafe(32)] = "on-call"
    # M16's harvester sends and attests under a source of its own.
    result["principals"]["harvester"] = {"permissions": ["ingest:write", "coverage:write"], "sourceId": HARVEST_SOURCE}
    result["tokens"][token_urlsafe(32)] = "harvester"
    return result


HARVEST_SOURCE, HARVEST_JOBS, HARVEST_SCOPE = "timing-harvest", "harvest://timing", "timing-harvest"


class History(Platform):
    """Access history the tool makes up: each dashboard reads three datasets once or more each hour. It is final
    through `final` when that is set, and otherwise through the ledger's clock."""

    kind, integration = "timing", "GLINEAGE_TIMING"

    def __init__(self, reads, clock):
        self.history, self.clock, self.final = reads, clock, None

    def final_through(self, now):
        return self.final or self.clock.at

    def reads(self, start, end):
        return [read for read in self.history if start <= read.at < end]


def harvest_flows(client, headers, clock, environment, profile, start, hours, dashboards, busy_reads):
    """Register a harvested scope over the environment's provider and `dashboards` dashboards, and harvest every hour
    of the ledger. The dashboards read the first of the workload's datasets, which measure_m5 names crm.dataset-000
    onwards. Returns how many requests the harvester sent and how long it took."""
    def registry(kind, data):
        response = client.post("/api/v1/registry/commands", headers=headers["operator"], json={
            "version": 1, "kind": kind, "data": data, "commandId": f"harvest:{kind}:{uuid4().hex[:12]}"})
        if response.status_code >= 300:
            raise RuntimeError(f"{kind} returned {response.status_code}: {response.text[:300]}")

    provider = f"store://{environment}"
    datasets = [{"dataset_namespace": f"warehouse://{environment}", "dataset_name": f"crm.dataset-{index:03}"}
                for index in range(min(9, profile["datasets"]))]
    for index in range(dashboards):
        endpoint = f"report://{environment}-dashboard-{index}"
        registry("register_endpoint", {"endpointId": endpoint, "endpointType": "report", "environment": environment,
                                       "partyId": "quickstart-crm"})
        registry("register_mapping", {"entityKind": "job", "namespace": HARVEST_JOBS, "name": f"tag:dashboard-{index}",
                                      "endpointId": endpoint})
    registry("register_source", {"sourceId": HARVEST_SOURCE, "environment": environment,
                                 "jobScopes": [{"namespace": HARVEST_JOBS, "name": "*"}],
                                 "inputSchemaShowsColumnsRead": True})
    # The heartbeat the M16 guide registers. A longer one lengthens every preview's horizon in the environment.
    registry("register_scope", {"scopeId": HARVEST_SCOPE, "sourceId": HARVEST_SOURCE, "endpointId": provider,
                                "direction": "outbound",
                                "dataset": {"namespace": datasets[0]["dataset_namespace"], "name": "*"},
                                "allCounterparties": True, "effectiveFrom": start.isoformat(),
                                "heartbeatSeconds": 18000, "coverageLevel": "harvested"})
    reads = []
    for hour in range(hours - 1):
        for index in range(dashboards):
            for offset in range(3):
                item = datasets[(index + offset) % len(datasets)]
                for refresh in range(1 + (index + hour) % 3):
                    at = start + timedelta(hours=hour, minutes=5 + 7 * offset + 17 * refresh, seconds=index)
                    reads.append(Read(f"q-{hour}-{index}-{offset}-{refresh}", at, (ObjectRead(
                        item["dataset_namespace"], item["dataset_name"], ("customer_id", f"column_{offset}")),),
                        tag=f"dashboard-{index}"))
    # The busy hour: every dashboard reads its three datasets, each query reading one, spread through the hour.
    busy = start + timedelta(hours=hours - 1)
    for number in range(busy_reads):
        index, offset = number % dashboards, (number // dashboards) % 3
        item = datasets[(index + offset) % len(datasets)]
        reads.append(Read(f"busy-{number}", busy + timedelta(microseconds=number * 3_600_000_000 // busy_reads),
                          (ObjectRead(item["dataset_namespace"], item["dataset_name"],
                                      ("customer_id", f"column_{offset}")),), tag=f"dashboard-{index}"))
    with TemporaryDirectory(prefix="glineage-harvest-") as folder:
        config = Config.from_document({"kind": "timing", "scopeId": HARVEST_SCOPE, "namespace": HARVEST_JOBS,
                                       "start": start.isoformat(), "state": "state.json", "marginSeconds": 0,
                                       "maxPeriodsPerPoll": 10000}, base=Path(folder))
        sent = []

        def call(method, path, raw=None):
            sent.append(path)
            response = client.request(method, path, content=raw,
                                      headers={**headers["harvester"], "Content-Type": "application/json"})
            return response.status_code, response.json()
        history = History(reads, clock)
        harvester = Harvester(config, history, call, clock=clock)
        began = time.perf_counter()
        history.final = busy
        state = harvester.poll()
        seconds = time.perf_counter() - began
        # The busy hour on its own, as one poll would read it once it is final.
        history.final, before = None, len(sent)
        began = time.perf_counter()
        state = harvester.poll(state)
        busy_seconds = time.perf_counter() - began
    if state.gaps or state.cursor < start + timedelta(hours=hours):
        raise RuntimeError(f"The harvest stopped at {state.cursor} with {len(state.gaps)} gaps")
    return {"dashboards": dashboards, "reads": len(reads), "requests": len(sent),
            "events": sum(path == LINEAGE for path in sent), "seconds": round(seconds, 1),
            "busyHour": {"reads": busy_reads, "requests": len(sent) - before,
                         "events": sum(path == LINEAGE for path in sent[before:]), "seconds": round(busy_seconds, 1),
                         "pollSeconds": config.poll_seconds, "passed": busy_seconds <= config.poll_seconds}}


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


def handoffs(first, count, transit, at):
    """Writer and reader runs that hand one delivery each through the transit store, with unique delivery IDs."""
    writer, reader = transit["jobs"]
    dataset = {"namespace": transit["namespace"], "name": "handoff.reference"}
    for index in range(first, first + count):
        delivery = f"handoff-{index}"
        sent = at + timedelta(seconds=10 * (index - first))
        yield run_event(EMITTER, event_type="COMPLETE", event_time=sent.isoformat(), run_id=uuid4(), job=writer, outputs=[
            {**dataset, "outputFacets": {"glineage_share": share_facet(EMITTER, "output", delivery_id=delivery)}}])
        yield run_event(EMITTER, event_type="COMPLETE", event_time=(sent + timedelta(seconds=5)).isoformat(), run_id=uuid4(),
                        job=reader, inputs=[{**dataset, "inputFacets": {
                            "glineage_share": share_facet(EMITTER, "input", delivery_id=delivery)}}])


STATISTICS = "https://openlineage.io/spec/facets/1-0-2/InputStatisticsInputDatasetFacet.json"
DISCOVERY_NAMESPACES, DISCOVERY_NAMES, REFUSED_JOBS = 4, 50, 20


def discovery_traffic(post, clock, batch_job, environment, runs, end):
    """In the hour before end: runs of the batch job that read datasets no mapping covers, with row counts, and runs of
    jobs outside the source's scopes, which are refused. Returns the number of events sent."""
    step = timedelta(seconds=3600 / (runs + 1))
    sent = 0
    for index in range(runs):
        at = end - timedelta(hours=1) + step * index
        read = {"namespace": f"discovery://{environment}-db-{index % DISCOVERY_NAMESPACES}",
                "name": f"sales.table-{index % DISCOVERY_NAMES:03}",
                "inputFacets": {"inputStatistics": {"_producer": EMITTER, "_schemaURL": STATISTICS, "rowCount": 100 + index % 7}}}
        run_id = uuid4()
        for offset, (kind, inputs) in enumerate((("START", [read]), ("COMPLETE", []))):
            clock.at = at + timedelta(seconds=offset + 1)
            post(LINEAGE, "producer", run_event(EMITTER, event_type=kind, event_time=(at + timedelta(seconds=offset)).isoformat(),
                                                run_id=run_id, job=batch_job, inputs=inputs))
            sent += 1
    for index in range(max(1, runs // 10)):
        at = end - timedelta(minutes=30) + timedelta(seconds=index)
        clock.at = at + timedelta(seconds=1)
        job = {"namespace": f"discovery-{environment}", "name": f"unscoped.job-{index % REFUSED_JOBS:02}"}
        post(LINEAGE, "producer", run_event(EMITTER, event_type="COMPLETE", event_time=at.isoformat(), run_id=uuid4(),
                                            job=job), refused=True)
        sent += 1
    clock.at = end
    return sent


def generate(client, clock, headers, profile, hours, share, start, transit_share=None, discovery=0):
    """Send the fixture and `hours` of traffic. Returns the environment names and the number of requests sent."""
    def post(path, role, body, refused=False):
        response = client.post(path, headers=headers[role], json=body)
        if refused != (response.status_code == 403) or not refused and response.status_code >= 300:
            raise RuntimeError(f"{path} returned {response.status_code}: {response.text[:300]}")
        return response.json()

    # An activation can't take effect after its receipt, so the fixture is received at the start.
    clock.at = start
    environment, warehouse, jobs, transit = fixture(client, headers, uuid4().hex[:10], start)
    runs, handed, sent = 0, 0, 0
    per_hour = max(1, round(profile["runs"] * share))
    handoffs_per_hour = round(profile.get("transitHandoffs", 0) * (share if transit_share is None else transit_share))
    for hour in range(hours):
        base = start + timedelta(hours=hour, minutes=1)
        for index in range(runs, runs + per_hour):
            events = updates(index, profile["datasets"], base + timedelta(seconds=3 * (index - runs)), warehouse, jobs)
            for event in events:
                clock.at = datetime.fromisoformat(event["eventTime"]) + timedelta(seconds=1)
                post(LINEAGE, "producer", event)
                sent += 1
        runs += per_hour
        for event in handoffs(handed, handoffs_per_hour, transit, base + timedelta(minutes=50)):
            clock.at = datetime.fromisoformat(event["eventTime"]) + timedelta(seconds=1)
            post(LINEAGE, "producer", event)
            sent += 1
        handed += handoffs_per_hour
        clock.at = base + timedelta(hours=1, minutes=1)
        post("/api/v1/coverage/commands", "monitor", {"commandId": f"{environment}:hour-{hour}", "kind": "checkpoint",
             "scopeId": environment, "interval": {"start": base.isoformat(), "end": (base + timedelta(hours=1)).isoformat()}})
        post("/api/v1/coverage/commands", "monitor", {"commandId": f"{environment}:beat-{hour}", "kind": "heartbeat",
             "scopeId": environment})
        sent += 2
        print(f"  hour {hour + 1} of {hours}: {sent} requests", file=sys.stderr, flush=True) if (hour + 1) % 24 == 0 else None
    result = {"environment": environment, "transitEnvironment": transit["environment"], "requests": sent}
    if discovery:
        result["discoveryRequests"] = discovery_traffic(post, clock, jobs[0], environment, discovery, clock.at)
        result["requests"] += result["discoveryRequests"]
    return result


def ledger_size(store):
    with store.connect() as connection:
        return connection.execute("SELECT count(*) AS n, max(position) AS last FROM ledger_entry").fetchone()


def catch_up(store, batch_size=64, every=5000):
    """Project the whole ledger as the projector does, and time each stretch of `every` entries."""
    stretches, done, began, mark = [], 0, time.perf_counter(), time.perf_counter()
    while (count := project_batch(store, batch_size)):
        done += count
        if done // every > len(stretches):
            now = time.perf_counter()
            stretches.append({"through": done, "seconds": round(now - mark, 2)})
            mark = now
    return {"entries": done, "seconds": round(time.perf_counter() - began, 2), "stretches": stretches}


def timed_rebuild(store, profile_path=None):
    profiler = cProfile.Profile() if profile_path else None
    began = time.perf_counter()
    if profiler:
        profiler.enable()
    result = rebuild_projection(store)
    if profiler:
        profiler.disable()
        profiler.dump_stats(profile_path)
    return {**result, "seconds": round(time.perf_counter() - began, 2)}


REGISTER_INDEXES = ("graph_observation_provider_edge", "graph_observation_consumer_edge",
                    "graph_observation_dataset_edge")


def index_costs(store):
    """What M14's indexes cost: a rebuild without them, on the same ledger, then creating them as migration 0014
    does on the observations the rebuild published."""
    with store.connect() as connection:
        connection.execute("DROP INDEX " + ", ".join(REGISTER_INDEXES))
    without = timed_rebuild(store)
    script = db._MIGRATIONS.joinpath("0014_register_indexes.sql").read_text(encoding="utf-8")
    with store.connect() as connection:
        observations = connection.execute("SELECT count(*) AS n FROM graph_observation").fetchone()["n"]
        began = time.perf_counter()
        connection.execute(script, prepare=False)
        connection.commit()
        migration = time.perf_counter() - began
    return {"rebuildWithoutSeconds": without["seconds"], "migrationSeconds": round(migration, 2),
            "observations": observations}


def _timed(action, samples):
    """Run `action` `samples` times. Returns the last response and the times in milliseconds."""
    times, response = [], None
    for _ in range(samples):
        began = time.perf_counter()
        response = action()
        times.append((time.perf_counter() - began) * 1000)
        if response.status_code >= 300:
            raise RuntimeError(f"{response.request.url} returned {response.status_code}: {response.text[:300]}")
    return response, times


def _summary(times, document):
    rows = document["rows"]
    return {"samples": len(times), "p50Milliseconds": round(percentile(times, 0.5)),
            "p95Milliseconds": round(percentile(times, 0.95)), "maxMilliseconds": round(max(times)),
            "rows": len(rows), "observations": sum(len(row["observations"]) for row in rows)}


def time_reads(client, headers, environments, report_end, samples):
    """Time previews and reads of an issued report for each environment. Returns the timings, and for each
    environment, the issued report and its edge with the most observations, for the browser to open."""
    timings, opened = [], []
    for environment in environments:
        scope = {"environment": environment, "reportEnd": report_end.isoformat()}
        previewed, previews = _timed(lambda: client.post("/api/v1/reports/preview", headers=headers["reader"], json=scope),
                                     samples)
        issued = client.post("/api/v1/reports", headers=headers["issuer"], json=scope)
        if issued.status_code >= 300:
            raise RuntimeError(f"Issuing a report returned {issued.status_code}: {issued.text[:300]}")
        report_id = issued.json()["reportId"]
        read, reads = _timed(lambda: client.get(f"/api/v1/reports/{report_id}", headers=headers["reader"]), samples)
        document = read.json()
        # The report's edge coverage, which shows how many edges a harvester attests.
        edges = {key: value for key, value in document["coverage"]["edges"].items() if key != "fractions"}
        timings.append({"environment": environment, "documentBytes": len(read.content), "rows": len(document["rows"]),
                        "edgeCoverage": edges, "preview": _summary(previews, previewed.json()),
                        "read": _summary(reads, document)})
        busiest = max(document["rows"], key=lambda row: len(row["observations"]))["edge"]
        opened.append({"environment": environment, "reportId": report_id, "rows": len(document["rows"]),
                       "edge": {"provider": busiest["providerId"], "consumer": busiest["consumerId"],
                                "namespace": busiest["dataset"]["namespace"], "name": busiest["dataset"]["name"]}})
    return timings, opened


def time_discovery(client, headers, environment, report_end, samples):
    """Time the endpoint groups, the scope suggestions, and the drafts of an issued report: all of them, and the draft
    with the most observations."""
    def summary(times):
        return {"samples": len(times), "p50Milliseconds": round(percentile(times, 0.5)),
                "p95Milliseconds": round(percentile(times, 0.95)), "maxMilliseconds": round(max(times))}

    groups, endpoint_times = _timed(lambda: client.get("/api/v1/discovery/endpoints", headers=headers["reader"]), samples)
    scopes, scope_times = _timed(lambda: client.get("/api/v1/discovery/scopes", params={"sourceId": SOURCE},
                                                    headers=headers["maintainer"]), samples)
    issued = client.post("/api/v1/reports", headers=headers["issuer"],
                         json={"environment": environment, "reportEnd": report_end.isoformat()})
    if issued.status_code >= 300:
        raise RuntimeError(f"Issuing a report returned {issued.status_code}: {issued.text[:300]}")
    request = {"reportId": issued.json()["reportId"]}
    drafts, draft_times = _timed(lambda: client.post("/api/v1/discovery/agreements", headers=headers["reader"],
                                                     json=request), samples)
    busiest = max(drafts.json()["drafts"], key=lambda item: item["observations"])
    one, one_times = _timed(lambda: client.post("/api/v1/discovery/agreements", headers=headers["reader"],
                                                json={**request, "draftIds": [busiest["draftId"]]}), samples)
    members = [member for group in groups.json()["groups"] for member in group["members"]]
    return {
        "endpoints": {**summary(endpoint_times), "groups": len(groups.json()["groups"]), "members": len(members)},
        "scopes": {**summary(scope_times), "suggestions": len(scopes.json()["suggestions"]),
                   "jobs": sum(len(item["jobs"]) for item in scopes.json()["suggestions"])},
        "drafts": {**summary(draft_times), "drafts": len(drafts.json()["drafts"]),
                   "observations": sum(item["observations"] for item in drafts.json()["drafts"])},
        "busiestDraft": {**summary(one_times), "observations": one.json()["drafts"][0]["observations"]},
    }


def time_checks(client, headers, environment, report_end, samples, discovery):
    """Time checks of registry commands for the busiest edge of an issued report, and of discovery's suggestions."""
    issued = client.post("/api/v1/reports", headers=headers["issuer"],
                         json={"environment": environment, "reportEnd": report_end.isoformat()})
    if issued.status_code >= 300:
        raise RuntimeError(f"Issuing a report returned {issued.status_code}: {issued.text[:300]}")
    report_id = issued.json()["reportId"]
    rows = client.get(f"/api/v1/reports/{report_id}", headers=headers["reader"]).json()["rows"]
    # Discovery's traffic gives edges from unregistered endpoints, which no agreement can name.
    registered = [row for row in rows if not any(row["edge"][key].startswith("urn:glineage:unregistered:")
                                                 for key in ("providerId", "consumerId"))]
    busiest = max(registered, key=lambda row: len(row["observations"]))
    edge, governing = busiest["edge"], busiest.get("activeAgreement")
    dataset = edge["dataset"]

    def proposal(name, agreement_id="timing", revision_id="v1"):
        return {"agreementId": agreement_id, "revisionId": revision_id, "providerId": edge["providerId"],
                "consumerId": edge["consumerId"], "purpose": "timing", "validFrom": report_end.isoformat(),
                "selectors": [{"namespace": dataset["namespace"], "name": name}]}

    def item(kind, data, basis=None):
        return {"kind": kind, "data": data, **({"basis": basis} if basis is not None else {})}

    # A revision activates a new agreement for the edge or, when one governs it, amends that one.
    if governing:
        revision = [item("propose_agreement", proposal(dataset["name"], governing["agreementId"], "timing")),
                    item("amend_agreement", {"agreementId": governing["agreementId"], "revisionId": "timing",
                                             "effectiveAt": report_end.isoformat(),
                                             "expectedPredecessorRevisionId": governing["revisionId"]})]
    else:
        revision = [item("propose_agreement", proposal(dataset["name"])),
                    item("activate_agreement", {"agreementId": "timing", "revisionId": "v1",
                                                "effectiveAt": report_end.isoformat()})]
    cases = {
        "proposal": ("checker", [item("propose_agreement", proposal(dataset["name"]))]),
        "namespaceProposal": ("checker", [item("propose_agreement", proposal("*", "timing-namespace"))]),
        "revision": ("checker", revision),
        "classification": ("checker", [item("set_dataset_classification", {**dataset, "classification": "internal",
                                                                           "reason": "timing"})]),
        "supersession": ("checker", [item("supersede_contract_version", {
            "providerId": edge["providerId"], "type": "ODCS", "id": "timing", "version": "1"})]),
    }
    if discovery:
        groups = client.get("/api/v1/discovery/endpoints", headers=headers["reader"]).json()
        group = max(groups["groups"], key=lambda group: len(group["members"]))
        cases["endpointGroup"] = ("checker", [
            item(command["kind"], {**command["data"], "partyId": "quickstart-crm"}
                 if command["kind"] == "register_endpoint" else command["data"], groups["checkpoint"])
            for command in group["commands"]])
        scopes = client.get("/api/v1/discovery/scopes", params={"sourceId": SOURCE},
                            headers=headers["maintainer"]).json()
        if scopes["suggestions"]:
            cases["scope"] = ("checker", [item(command["kind"], command["data"], scopes["checkpoint"])
                                           for command in scopes["suggestions"][0]["commands"]])
    timings = {}
    for name, (role, commands) in cases.items():
        body = {"commands": commands, "reportId": report_id}
        checked, times = _timed(lambda: client.post("/api/v1/registry/checks", headers=headers[role], json=body),
                                samples)
        outcomes = checked.json()["outcomes"]
        refused = [entry["refusal"] for entry in outcomes if entry["outcome"] != "accepted"]
        if refused:
            raise RuntimeError(f"The {name} check was refused: {refused[0]}")
        effect = outcomes[-1].get("effect", {})
        timings[name] = {"samples": len(times), "commands": len(commands),
                         "p50Milliseconds": round(percentile(times, 0.5)),
                         "p95Milliseconds": round(percentile(times, 0.95)), "maxMilliseconds": round(max(times)),
                         "edges": effect.get("edgeCount", 0)}
    return timings


def time_awaiting(client, headers, samples):
    """Time what awaits the quickstart's party, which owns every endpoint of the ledger."""
    read, times = _timed(lambda: client.get("/api/v1/awaiting", params={"partyId": "quickstart-crm"},
                                            headers=headers["reader"]), samples)
    body = read.json()
    return {"samples": len(times), "p50Milliseconds": round(percentile(times, 0.5)),
            "p95Milliseconds": round(percentile(times, 0.95)), "maxMilliseconds": round(max(times)),
            **{key: len(body[key]) for key in ("toActivate", "awaitingProvider", "lapsing")}}


CONTRACT = ("ODCS", "crm-customer")
EMAIL = ("      - name: email\n        logicalType: string\n        physicalType: text\n        required: true\n"
         "        classification: restricted\n")
GATEWAY, LANDING = "boundary://timing-gateway", "boundary://timing-landing"
EXPORT_JOB = {"namespace": "glineage-quickstart", "name": "export-timing"}


def register_flows(client, headers, store, clock, environment, start):
    """Register two versions of the CRM contract for the busiest dataset, the second without email, and map it by an
    amendment of the dataset's agreement. Add an outbound gateway that reads the dataset, and an inbound landing zone
    whose feed the busiest consumer reads, both in the last hour. Returns the subjects the reads time."""
    def post(path, role, body):
        response = client.post(path, headers=headers[role], json=body)
        if response.status_code >= 300:
            raise RuntimeError(f"{path} returned {response.status_code}: {response.text[:300]}")
        return response.json()

    def registry(kind, data, role="operator"):
        return post("/api/v1/registry/commands", role, {"version": 1, "kind": kind, "data": data,
                                                         "commandId": f"registers:{kind}:{uuid4().hex[:12]}"})

    provider = f"store://{environment}"
    with store.connect() as connection:
        busiest = connection.execute(
            """SELECT provider_id, consumer_id, dataset_namespace, dataset_name, count(*) AS n FROM graph_observation
                WHERE strength = 'confirmed' AND provider_id = %s GROUP BY 1, 2, 3, 4 ORDER BY n DESC, 1, 2, 3, 4 LIMIT 1""",
            (provider,)).fetchone()
        source = connection.execute("SELECT data FROM registry_source WHERE source_id = %s", (SOURCE,)).fetchone()["data"]
        job = connection.execute(
            "SELECT namespace, name FROM registry_mapping WHERE entity_kind = 'job' AND endpoint_id = %s ORDER BY name LIMIT 1",
            (busiest["consumer_id"],)).fetchone()
    dataset = {"namespace": busiest["dataset_namespace"], "name": busiest["dataset_name"]}
    end = clock.at
    case = json.loads((CONFORMANCE / "contract-adoption.case.json").read_text(encoding="utf-8"))
    document = next(step["payload"]["data"] for step in case["steps"]
                    if step["op"] == "registry" and step["payload"]["kind"] == "register_contract")
    later = document["document"].replace("version: 2.1.0", "version: 2.2.0").replace(EMAIL, "")
    for version, text in (("2.1.0", document["document"]), ("2.2.0", later)):
        registry("register_contract", {**document, "providerId": provider, "version": version, "document": text}, "steward")
    reference = {"type": CONTRACT[0], "id": CONTRACT[1], "version": "2.1.0",
                 "datasets": [{"contractDataset": "customers", **dataset}]}
    registry("propose_agreement", {"agreementId": environment, "revisionId": "registers", "purpose": "Reference workload",
                                   "providerId": provider, "consumerId": busiest["consumer_id"],
                                   "selectors": [{"namespace": dataset["namespace"], "name": "crm.*"}],
                                   "validFrom": start.isoformat(), "cadenceSeconds": 3600, "cadenceTolerance": 0,
                                   "contractRefs": [reference]}, "steward")
    registry("amend_agreement", {"agreementId": environment, "revisionId": "registers", "effectiveAt": end.isoformat(),
                                 "expectedPredecessorRevisionId": "v1"}, "steward")
    for endpoint, direction, counterparty in ((GATEWAY, "outbound", {"name": "Timing Bank", "type": "bank"}),
                                              (LANDING, "inbound", {"name": "Timing Vendor", "type": "vendor"})):
        registry("register_endpoint", {"endpointId": endpoint, "endpointType": "boundary", "environment": environment,
                                       "partyId": "quickstart-crm", "direction": direction, "counterparty": counterparty})
    feed = {"namespace": f"vendor://{environment}", "name": "feed"}
    registry("register_mapping", {"entityKind": "job", **EXPORT_JOB, "endpointId": GATEWAY})
    registry("register_mapping", {"entityKind": "dataset", "namespace": feed["namespace"], "name": "*", "endpointId": LANDING})
    registry("register_source", {**source, "jobScopes": [*source["jobScopes"], EXPORT_JOB]})
    for index in range(6):
        for reader, read in ((EXPORT_JOB, dataset), ({"namespace": job["namespace"], "name": job["name"]}, feed)):
            at = end - timedelta(minutes=55) + timedelta(minutes=10 * index, seconds=1 if reader is EXPORT_JOB else 2)
            clock.at = at + timedelta(seconds=1)
            post(LINEAGE, "producer", run_event(EMITTER, event_type="COMPLETE", event_time=at.isoformat(),
                                                run_id=uuid4(), job=reader, inputs=[read]))
    # The registers read a minute after the amendment, so it decides the busiest edge.
    clock.at = end + timedelta(minutes=1)
    return {"provider": provider, "consumer": busiest["consumer_id"], "dataset": dataset,
            "observations": busiest["n"]}


def time_registers(client, headers, subjects, samples):
    """Time each of M14's reads and exports `samples` times."""
    provider, dataset = subjects["provider"], subjects["dataset"]
    contract = {"providerId": provider, "type": CONTRACT[0], "id": CONTRACT[1], "fromVersion": "2.1.0",
                "toVersion": "2.2.0"}
    reads = {
        "datasetRegister": ("reader", "/api/v1/consumers", dataset, "items"),
        "providerRegister": ("reader", "/api/v1/consumers", {"endpointId": provider, "role": "provider"}, "items"),
        "consumerRegister": ("reader", "/api/v1/consumers", {"endpointId": subjects["consumer"], "role": "consumer"},
                             "items"),
        "contractImpact": ("reader", "/api/v1/impact", contract, "consumers"),
        "attributeImpact": ("reader", "/api/v1/impact", {"providerId": provider, **dataset, "attribute": "email"},
                            "consumers"),
        "transferRegister": ("reader", "/api/v1/transfers", {}, "items"),
        "datasetExport": ("reviewer", "/api/v1/exports/consumers", {**dataset, "format": "csv"}, None),
        # The busiest endpoint's registers are the largest exports.
        "providerExport": ("reviewer", "/api/v1/exports/consumers",
                           {"endpointId": provider, "role": "provider", "format": "csv"}, None),
        "consumerExport": ("reviewer", "/api/v1/exports/consumers",
                           {"endpointId": subjects["consumer"], "role": "consumer", "format": "json"}, "items"),
        "transferExport": ("reviewer", "/api/v1/exports/transfers", {"format": "json"}, "items"),
    }
    timings = {}
    for name, (role, path, params, items) in reads.items():
        read, times = _timed(lambda: client.get(path, params=params, headers=headers[role]), samples)
        body = None if items is None else read.json()
        timings[name] = {"samples": len(times), "p50Milliseconds": round(percentile(times, 0.5)),
                         "p95Milliseconds": round(percentile(times, 0.95)), "maxMilliseconds": round(max(times)),
                         "rows": len(read.text.splitlines()) - 1 if body is None else len(body[items]),
                         "documentBytes": len(read.content)}
        if body is not None and "count" in body:
            timings[name]["count"] = body["count"]
    return timings


def register_pages(subjects):
    """The register pages the browser times, and the marks each sets when it has shown its documents."""
    dataset, environment = subjects["dataset"], subjects["provider"].removeprefix("store://")
    contract = {"providerId": subjects["provider"], "type": CONTRACT[0], "id": CONTRACT[1], "fromVersion": "2.1.0",
                "toVersion": "2.2.0"}
    return [
        {"environment": environment, "page": "dataset page", "marks": ["glineage:dataset-shown"],
         "path": f"/datasets?{urlencode(dataset)}"},
        {"environment": environment, "page": "endpoint page",
         "marks": ["glineage:provides-shown", "glineage:consumes-shown"],
         "path": f"/endpoints?{urlencode({'endpointId': subjects['consumer']})}"},
        {"environment": environment, "page": "impact view", "marks": ["glineage:impact-shown"],
         "path": f"/impact?{urlencode(contract)}"},
        {"environment": environment, "page": "transfer register", "marks": ["glineage:transfers-shown"],
         "path": "/transfers"},
    ]


def time_pages(dsn, credentials, opened, samples, pages=()):
    """Start the service on the ledger and time its pages in a browser, with ui/e2e/scale.spec.ts."""
    with TemporaryDirectory(prefix="glineage-scale-") as temp:
        auth, output = Path(temp) / "auth.json", Path(temp) / "pages.json"
        auth.write_text(json.dumps(credentials))
        with running_service(dsn, auth, Path(temp) / "service.log") as (client, _):
            env = {**os.environ, "GLINEAGE_SCALE_UI": str(client.base_url).rstrip("/"),
                   "GLINEAGE_SCALE": json.dumps({"reports": opened, "pages": list(pages), "samples": samples,
                                                 "output": str(output)})}
            # Playwright's report goes to stderr, so stdout carries only this tool's JSON.
            code = subprocess.run([shutil.which("npx"), "playwright", "test", "scale.spec.ts"], cwd=ROOT / "ui", env=env,
                                  stdout=sys.stderr).returncode
        if code or not output.exists():
            raise RuntimeError("The browser timing failed")
        return json.loads(output.read_text())


POLICY_ID, SCHEDULE_ID = "timing-policy", "timing-hourly"
CHECKS, PREVIEW = "/api/v1/policy-checks", "/api/v1/reports/preview"
# A scheduled run's report reads the default period, a week. The report issued beside it reads a second more, so it is
# a series of its own and is issued afresh, not returned as the run's.
WEEK = 604_800


def _times(times):
    return {"samples": len(times), "p50Milliseconds": round(percentile(times, 0.5)),
            "p95Milliseconds": round(percentile(times, 0.95)), "maxMilliseconds": round(max(times))}


def time_policies(client, headers, store, clock, environment, samples):
    """Register a policy for the environment with each kind of rule, every row selected, and time M15's checks and
    scheduled runs `samples` times each. Returns the timings, and what the browser opens."""
    def post(path, role, body):
        response = client.post(path, headers=headers[role], json=body)
        if response.status_code >= 300:
            raise RuntimeError(f"{path} returned {response.status_code}: {response.text[:300]}")
        return response.json()

    def registry(kind, data):
        return post("/api/v1/registry/commands", "reviewer", {"version": 1, "kind": kind, "data": data,
                                                              "commandId": f"policies:{kind}:{uuid4().hex[:12]}"})

    def once(action):
        began = time.perf_counter()
        value = action()
        return value, (time.perf_counter() - began) * 1000

    registry("register_policy", {
        "policyId": POLICY_ID, "policyVersion": 1, "title": "Timing policy", "unknown": "fail",
        "environments": [environment], "rules": [
            {"ruleId": "no-undeclared", "kind": "no_findings", "codes": ["undeclared_flow", "expired_but_flowing"]},
            {"ruleId": "edge-coverage", "kind": "edge_coverage", "minimum": 0.5},
            {"ruleId": "current-pins", "kind": "current_pins", "maxDays": 30},
            {"ruleId": "outbound-authority", "kind": "outbound_authority"}]})
    catch_up(store)
    end = clock.at.replace(microsecond=0)
    scope = {"environment": environment, "reportEnd": end.isoformat()}
    report = post("/api/v1/reports", "reviewer", scope)["reportId"]
    checked, issued_checks = _timed(lambda: client.post(CHECKS, headers=headers["reader"],
                                                        json={"policyId": POLICY_ID, "reportId": report}), samples)
    rules = {rule["ruleId"]: rule["result"] for rule in checked.json()["rules"]}
    # A preview and its check, side by side, so both see the same caches.
    previews, preview_checks = [], []
    for _ in range(samples):
        previews.append(once(lambda: client.post(PREVIEW, headers=headers["reader"], json=scope))[1])
        preview_checks.append(once(lambda: client.post(CHECKS, headers=headers["reader"],
                                                       json={"policyId": POLICY_ID, "preview": scope}))[1])
    # An hourly schedule from the next hour. Each run is timed when it falls due, beside issuing its window by hand.
    start = end.replace(minute=0, second=0) + timedelta(hours=1)
    registry("register_schedule", {"scheduleId": SCHEDULE_ID, "revision": 1, "environment": environment,
                                   "lookbackSeconds": WEEK, "startsAt": start.isoformat(), "intervalSeconds": 3600,
                                   "settleSeconds": 60, "policies": [POLICY_ID], "notify": ["timing"]})
    runner = Runner(store, environment, worker="long-ledger", queue=queue({}, store.clock))
    runs, issues, by_hand_report = [], [], None
    for index in range(samples):
        run_at = start + timedelta(hours=index)
        clock.at = run_at + timedelta(seconds=61)
        catch_up(store)
        by_hand = {"environment": environment, "reportEnd": run_at.isoformat(), "lookbackSeconds": WEEK + 1}
        # Whichever goes second finds the window's pages cached, so the order alternates.
        steps = [("run", runner.run_due), ("issue", lambda: post("/api/v1/reports", "reviewer", by_hand))]
        for name, action in (steps if index % 2 == 0 else steps[::-1]):
            value, took = once(action)
            if name == "run" and value != 1:
                raise RuntimeError(f"The scheduled run at {run_at} wasn't issued")
            if name == "issue":
                by_hand_report = value["reportId"]
            (runs if name == "run" else issues).append(took)
    # Closed, so a service started on the ledger to time pages has no run to issue on the real clock.
    registry("close_schedule", {"scheduleId": SCHEDULE_ID, "reason": "The timing is done"})
    with store.connect() as connection:
        newest = connection.execute(
            "SELECT report_id FROM schedule_run WHERE schedule_id = %s AND status = 'issued' ORDER BY run_at DESC LIMIT 1",
            (SCHEDULE_ID,)).fetchone()["report_id"]
    timings = {"issuedCheck": _times(issued_checks), "preview": _times(previews), "previewCheck": _times(preview_checks),
               "scheduledRun": _times(runs), "issue": _times(issues)}
    opened = {"environment": environment, "checked": report, "scheduled": str(newest), "byHand": by_hand_report,
              "preview": scope}
    return {"rules": rules, "timings": timings}, opened


def policy_pages(opened):
    """M15's pages the browser times, and the marks each sets when it has shown its documents."""
    environment = opened["environment"]
    report = ["glineage:report-shown", "glineage:policies-shown"]
    return [
        {"environment": environment, "page": "scheduled report page", "marks": report,
         "path": f"/reports/{opened['scheduled']}"},
        # The newest run's window issued by hand, so the scheduled page's time can be told from its report's size.
        {"environment": environment, "page": "its window issued by hand", "marks": report,
         "path": f"/reports/{opened['byHand']}"},
        {"environment": environment, "page": "issued report page", "marks": report, "path": f"/reports/{opened['checked']}"},
        {"environment": environment, "page": "preview page", "marks": report, "path": f"/preview?{urlencode(opened['preview'])}"},
        {"environment": environment, "page": "operations page", "subject": "on-call",
         "marks": ["glineage:schedules-shown", "glineage:deliveries-shown"], "path": "/operations"},
        {"environment": environment, "page": "schedule runs", "marks": ["glineage:runs-shown"],
         "path": f"/schedules/{SCHEDULE_ID}"},
    ]


# A check of a preview, or a scheduled run, may add this much to the median of what it stands beside.
POLICY_OVERHEAD = 1.10


def budget_checks(profile, result):
    """Compare a run with the page-load and rebuild budgets the profile sets. Each check passes, fails, or is None when
    the run can't show it: pages that weren't timed, or a rebuild of a ledger shorter than the profile's period, which
    can miss its budget but can't meet it."""
    budgets, pages, checks = profile["budgets"], result.get("pages") or [], []
    # A first open also loads the interface, so it counts that too.
    for budget, measure in (("pageP95Milliseconds", lambda page: page["p95Milliseconds"]),
                            ("pageFirstOpenMilliseconds",
                             lambda page: page["interfaceMilliseconds"] + page["firstOpenMilliseconds"])):
        if budget in budgets:
            worst = max(pages, key=measure, default=None)
            checks.append({"budget": budget, "limit": budgets[budget],
                           "measured": worst and measure(worst),
                           "where": worst and f"{worst['page']} of {worst['environment']}",
                           "passed": worst and measure(worst) <= budgets[budget]})
    if "reportP95Milliseconds" in budgets and result.get("checks"):
        # A check runs before a write, as a report is read before a decision, so it keeps the report budget.
        name, worst = max(result["checks"].items(), key=lambda item: item[1]["p95Milliseconds"])
        checks.append({"budget": "reportP95Milliseconds", "limit": budgets["reportP95Milliseconds"],
                       "measured": worst["p95Milliseconds"], "where": f"the {name} check",
                       "passed": worst["p95Milliseconds"] <= budgets["reportP95Milliseconds"]})
    if "reportP95Milliseconds" in budgets and result.get("registers"):
        # A register or an impact analysis is read before a decision too.
        name, worst = max(result["registers"]["reads"].items(), key=lambda item: item[1]["p95Milliseconds"])
        checks.append({"budget": "reportP95Milliseconds", "limit": budgets["reportP95Milliseconds"],
                       "measured": worst["p95Milliseconds"], "where": f"the {name} read",
                       "passed": worst["p95Milliseconds"] <= budgets["reportP95Milliseconds"]})
    if result.get("policies"):
        timings = result["policies"]["timings"]
        if "reportP95Milliseconds" in budgets:
            measured = timings["issuedCheck"]["p95Milliseconds"]
            checks.append({"budget": "reportP95Milliseconds", "limit": budgets["reportP95Milliseconds"],
                           "measured": measured, "where": "the check of an issued report",
                           "passed": measured <= budgets["reportP95Milliseconds"]})
        for name, beside, where in (("previewCheck", "preview", "a preview's check beside the preview"),
                                    ("scheduledRun", "issue", "a scheduled run beside issuing its window")):
            ratio = round(timings[name]["p50Milliseconds"] / max(timings[beside]["p50Milliseconds"], 1), 3)
            checks.append({"budget": f"{name}Overhead", "limit": POLICY_OVERHEAD, "measured": ratio, "where": where,
                           "passed": ratio <= POLICY_OVERHEAD})
    if result.get("harvested"):
        # M16: a harvester sends a busy hour within one poll interval, so it keeps up.
        busy = result["harvested"]["busyHour"]
        checks.append({"budget": "harvestBusyHourSeconds", "limit": busy["pollSeconds"], "measured": busy["seconds"],
                       "where": f"a busy hour of {busy['reads']:,} reads", "passed": busy["passed"]})
    if "rebuildSeconds" in budgets:
        seconds, period = result["rebuild"]["seconds"], profile.get("periodDays")
        full = period is not None and result["hours"] >= period * 24
        checks.append({"budget": "rebuildSeconds", "limit": budgets["rebuildSeconds"], "measured": seconds,
                       "where": f"{result['hours']} hours", "passed": False if seconds > budgets["rebuildSeconds"]
                       else (True if full else None)})
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hours", type=int, default=24, help="Hours of traffic after the fixture")
    parser.add_argument("--share", type=float, default=0.1, help="Each hour's share of the profile's peak hour")
    parser.add_argument("--profile-name", default="pilot")
    parser.add_argument("--transit-share", type=float, help="Each hour's share of the peak hour's transit hand-offs, if not --share")
    parser.add_argument("--skip-catch-up", action="store_true", help="Time only the rebuild")
    parser.add_argument("--profile-rebuild", help="Write a cProfile of the rebuild to this file")
    parser.add_argument("--top", type=int, default=0, help="Print the rebuild's most expensive functions")
    parser.add_argument("--reads", type=int, default=0, help="Time this many previews and report reads per environment")
    parser.add_argument("--browser", type=int, default=0, help="Time this many opens of each page in a browser")
    parser.add_argument("--discovery", type=int, default=0,
                        help="Add this many runs over unmapped datasets in the last hour, and time the discovery reads")
    parser.add_argument("--checks", type=int, default=0, help="Time this many checks of each kind of registry write")
    parser.add_argument("--index-costs", action="store_true",
                        help="Time a rebuild without M14's indexes, and creating them as migration 0014 does")
    parser.add_argument("--registers", type=int, default=0,
                        help="Add a contract change and boundary flows, and time M14's reads this many times each")
    parser.add_argument("--policies", type=int, default=0,
                        help="Register a policy and a schedule, and time M15's checks and runs this many times each")
    parser.add_argument("--harvested", type=int, default=0,
                        help="Harvest this many dashboards' hourly reads over the whole ledger, before projection")
    parser.add_argument("--busy-reads", type=int, default=100_000,
                        help="With --harvested, the recorded reads in the harvest's last, busy hour")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    profile = load_profile(CONFORMANCE / "reference-workload.json", args.profile_name)
    credentials = tool_credentials()
    auth = Authenticator(AuthConfig.model_validate(credentials))
    headers = headers_by_role(json.dumps(credentials))
    start = (datetime.now(timezone.utc) - timedelta(hours=args.hours + 2)).replace(minute=0, second=0, microsecond=0)
    clock = Clock(start)
    with test_schema(os.environ["GLINEAGE_TEST_DSN"]) as dsn, TemporaryDirectory() as temp:
        app = create_app(dsn, auth, run_projector=False, clock=clock)
        store = Store(dsn, clock=clock)
        with TestClient(app) as client:
            began = time.perf_counter()
            generated = generate(client, clock, headers, profile, args.hours, args.share, start, args.transit_share,
                                 args.discovery)
            ingest_seconds = time.perf_counter() - began
            if args.harvested:
                began = time.perf_counter()
                harvested = harvest_flows(client, headers, clock, generated["environment"], profile, start, args.hours,
                                          args.harvested, args.busy_reads)
                ingest_seconds += time.perf_counter() - began
                busy = harvested["busyHour"]
                print(f"Harvested {harvested['reads']:,} reads by {args.harvested} dashboards as {harvested['events']:,} "
                      f"events in {harvested['seconds']} s. The busy hour's {busy['reads']:,} reads took "
                      f"{busy['seconds']} s, as {busy['events']} events.", file=sys.stderr)
        size = ledger_size(store)
        result = {"hours": args.hours, "share": args.share, "transitShare": args.transit_share, "ledgerEntries": size["n"], **generated,
                  "ingestSeconds": round(ingest_seconds, 1)}
        if args.harvested:
            result["harvested"] = harvested
        print(f"Ledger of {size['n']} entries after {args.hours} hours, ingested in {ingest_seconds:.0f} s", file=sys.stderr)
        if not args.skip_catch_up:
            result["catchUp"] = catch_up(store)
            print(f"Live projection caught up in {result['catchUp']['seconds']} s", file=sys.stderr)
        else:
            # A rebuild reproduces the projection at its checkpoint, so move that to the ledger's head. The live
            # tables stay empty, so the rebuild's comparison with them means nothing here.
            with store.connect() as connection:
                connection.execute("UPDATE projection_checkpoint SET position = %s, generation = 1 WHERE singleton",
                                   (size["last"],))
        profile_path = args.profile_rebuild or (str(Path(temp) / "rebuild.prof") if args.top else None)
        result["rebuild"] = timed_rebuild(store, profile_path)
        print(f"Rebuild took {result['rebuild']['seconds']} s", file=sys.stderr)
        if args.top:
            pstats.Stats(profile_path, stream=sys.stderr).sort_stats("cumulative").print_stats(args.top)
        if args.index_costs:
            result["indexCosts"] = index_costs(store)
            costs = result["indexCosts"]
            print(f"Without M14's indexes the rebuild took {costs['rebuildWithoutSeconds']} s. Creating them on "
                  f"{costs['observations']:,} observations took {costs['migrationSeconds']} s", file=sys.stderr)
        if args.reads or args.browser:
            environments = [generated["environment"], generated["transitEnvironment"]]
            with TestClient(create_app(dsn, auth, run_projector=False, clock=clock)) as client:
                result["reads"], opened = time_reads(client, headers, environments, clock.at, max(args.reads, 1))
            for item in result["reads"]:
                print(f"{item['environment']}: preview p95 {item['preview']['p95Milliseconds']} ms, read p95 "
                      f"{item['read']['p95Milliseconds']} ms, {item['documentBytes']:,} bytes, {item['rows']} rows, "
                      f"{item['edgeCoverage'].get('harvested', 0)} harvested edges", file=sys.stderr)
            if args.browser:
                result["pages"] = time_pages(dsn, credentials, opened, args.browser)
        if args.discovery:
            with TestClient(create_app(dsn, auth, run_projector=False, clock=clock)) as client:
                result["discovery"] = time_discovery(client, headers, generated["environment"], clock.at,
                                                     max(args.reads, 5))
            for name, item in result["discovery"].items():
                print(f"discovery {name}: p95 {item['p95Milliseconds']} ms", file=sys.stderr)
        if args.checks:
            with TestClient(create_app(dsn, auth, run_projector=False, clock=clock)) as client:
                result["checks"] = time_checks(client, headers, generated["environment"], clock.at, args.checks,
                                               args.discovery)
                result["awaiting"] = time_awaiting(client, headers, args.checks)
            for name, item in result["checks"].items():
                print(f"check {name}: p95 {item['p95Milliseconds']} ms, {item['edges']} edges", file=sys.stderr)
            print(f"awaiting: p95 {result['awaiting']['p95Milliseconds']} ms", file=sys.stderr)
        if args.registers:
            with TestClient(create_app(dsn, auth, run_projector=False, clock=clock)) as client:
                subjects = register_flows(client, headers, store, clock, generated["environment"], start)
                projected = catch_up(store)
                result["registers"] = {**subjects, "projectedEntries": projected["entries"],
                                       "reads": time_registers(client, headers, subjects, args.registers)}
            for name, item in result["registers"]["reads"].items():
                print(f"{name}: p95 {item['p95Milliseconds']} ms, {item['rows']} rows", file=sys.stderr)
            if args.browser:
                result["pages"] = [*result.get("pages", []),
                                   *time_pages(dsn, credentials, [], args.browser, register_pages(subjects))]
        if args.policies:
            with TestClient(create_app(dsn, auth, run_projector=False, clock=clock)) as client:
                result["policies"], opened = time_policies(client, headers, store, clock, generated["environment"],
                                                           args.policies)
            for name, item in result["policies"]["timings"].items():
                print(f"{name}: p50 {item['p50Milliseconds']} ms, p95 {item['p95Milliseconds']} ms", file=sys.stderr)
            if args.browser:
                result["pages"] = [*result.get("pages", []),
                                   *time_pages(dsn, credentials, [], args.browser, policy_pages(opened))]
    result["budgets"] = budget_checks(profile, result)
    for check in result["budgets"]:
        shown = "not measured" if check["measured"] is None else f"{check['measured']} at {check['where']}"
        verdict = {True: "met", False: "missed", None: "not shown by this run"}[check["passed"]]
        print(f"{check['budget']} of {check['limit']}: {shown}, {verdict}", file=sys.stderr)
    print(json.dumps(result, indent=2))
    if any(check["passed"] is False for check in result["budgets"]):
        parser.exit(1, f"The {args.profile_name} profile's long ledger exceeded a page-load or rebuild budget\n")


if __name__ == "__main__":
    main()
