"""Build a long ledger at the pilot profile's rates in a disposable schema, and time projection and rebuild on it.

The ledger starts with the reference workload's fixture, then adds traffic hour by hour: runs over the profile's
datasets, transit hand-offs, and a checkpoint and heartbeat for the monitoring scope. The service's clock follows the
events, so receipts arrive as they would. Ingest runs in process with the projector off. Then the tool times live
projection as it catches up, in the projector's batches, and a full rebuild.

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
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from check_m1 import CONFORMANCE, test_schema
from check_m5 import headers_by_role
from glineage.api import create_app
from glineage.auth import AuthConfig, Authenticator
from glineage.projection import project_batch, rebuild_projection
from glineage.quickstart import _credentials
from glineage.sdk import run_event, share_facet
from glineage.storage import Store
from measure_m5 import EMITTER, LINEAGE, fixture, load_profile, updates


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


def generate(client, clock, headers, profile, hours, share, start, transit_share=None):
    """Send the fixture and `hours` of traffic. Returns the environment names and the number of requests sent."""
    def post(path, role, body):
        response = client.post(path, headers=headers[role], json=body)
        if response.status_code >= 300:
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
    return {"environment": environment, "transitEnvironment": transit["environment"], "requests": sent}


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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hours", type=int, default=24, help="Hours of traffic after the fixture")
    parser.add_argument("--share", type=float, default=0.1, help="Each hour's share of the profile's peak hour")
    parser.add_argument("--profile-name", default="pilot")
    parser.add_argument("--transit-share", type=float, help="Each hour's share of the peak hour's transit hand-offs, if not --share")
    parser.add_argument("--skip-catch-up", action="store_true", help="Time only the rebuild")
    parser.add_argument("--profile-rebuild", help="Write a cProfile of the rebuild to this file")
    parser.add_argument("--top", type=int, default=0, help="Print the rebuild's most expensive functions")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    profile = load_profile(CONFORMANCE / "reference-workload.json", args.profile_name)
    credentials = _credentials()
    auth = Authenticator(AuthConfig.model_validate(credentials))
    headers = headers_by_role(json.dumps(credentials))
    start = (datetime.now(timezone.utc) - timedelta(hours=args.hours + 2)).replace(minute=0, second=0, microsecond=0)
    clock = Clock(start)
    with test_schema(os.environ["GLINEAGE_TEST_DSN"]) as dsn, TemporaryDirectory() as temp:
        app = create_app(dsn, auth, run_projector=False, clock=clock)
        store = Store(dsn, clock=clock)
        with TestClient(app) as client:
            began = time.perf_counter()
            generated = generate(client, clock, headers, profile, args.hours, args.share, start, args.transit_share)
            ingest_seconds = time.perf_counter() - began
        size = ledger_size(store)
        result = {"hours": args.hours, "share": args.share, "transitShare": args.transit_share, "ledgerEntries": size["n"], **generated,
                  "ingestSeconds": round(ingest_seconds, 1)}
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
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
