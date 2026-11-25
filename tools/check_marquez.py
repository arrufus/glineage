"""Post captured and enriched OpenLineage events to a local Marquez test service."""

import argparse
from copy import deepcopy
from datetime import datetime
from http.client import HTTPException
import json
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import uuid4

from glineage.contracts import validate_run_event


EXAMPLES = Path(__file__).resolve().parents[1] / "conformance" / "facet-examples.json"


def location(event, path):
    node = event
    for part in path[:-1]:
        node = node[part]
    return node.setdefault(path[-1], {})


def event_key(event):
    return event["run"]["runId"], event["eventType"], datetime.fromisoformat(event["eventTime"])


def wait_until_ready(base_url, timeout):
    """Wait for the Marquez API to answer. Compose reports the container started before its server listens."""
    deadline = monotonic() + timeout
    while True:
        try:
            with urlopen(f"{base_url}/api/v1/namespaces", timeout=5) as response:
                if response.status == 200:
                    return
        except (URLError, HTTPException, OSError):
            pass
        if monotonic() >= deadline:
            raise TimeoutError(f"Marquez did not answer at {base_url} within {timeout} s")
        sleep(1)


def smoke(base_url: str, plain: list[dict], ready_timeout: float = 180) -> dict:
    if urlparse(base_url).hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Use the isolated local Marquez compatibility service")
    base_url = base_url.rstrip("/")
    wait_until_ready(base_url, ready_timeout)
    examples = json.loads(EXAMPLES.read_text(encoding="utf-8"))
    enriched = deepcopy(plain)
    enriched_run_id = str(uuid4())
    for event in enriched:
        event["run"]["runId"] = enriched_run_id
    enriched[0]["outputs"] = [{"namespace": "postgresql://warehouse", "name": "crm.public.enriched"}]
    for example in examples:
        location(enriched[0], example["location"])[example["key"]] = example["valid"]

    statuses = {"plain": [], "enriched": []}
    for label, events in (("plain", plain), ("enriched", enriched)):
        for event in events:
            validate_run_event(event)
            request = Request(
                f"{base_url}/api/v1/lineage",
                data=json.dumps(event).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=15) as response:
                if not 200 <= response.status < 300:
                    raise ValueError(f"Unexpected {label} response status: {response.status}")
                statuses[label].append(response.status)

    with urlopen(f"{base_url}/api/v1/events/lineage?limit=100", timeout=15) as response:
        stored_events = json.load(response)["events"]
    by_event_key = {event_key(event): event for event in stored_events}
    for event in [*plain, *enriched]:
        key = event_key(event)
        if key not in by_event_key:
            raise ValueError(f"Marquez accepted but did not return event {key}")
    saved_start = by_event_key[event_key(enriched[0])]
    preserved = {}
    for example in examples:
        node = saved_start
        try:
            for part in [*example["location"], example["key"]]:
                node = node[part]
        except (KeyError, IndexError, TypeError):
            node = None
        preserved[example["className"]] = node == example["valid"]
    return {"httpStatus": statuses, "preservedInEventHistory": preserved}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events", type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:55000")
    parser.add_argument("--expect", type=Path, help="Fail if outcomes differ from the recorded compatibility baseline")
    parser.add_argument("--ready-timeout", type=float, default=180, help="Seconds to wait for the Marquez API to answer")
    args = parser.parse_args()
    outcomes = smoke(args.base_url, json.loads(args.events.read_text(encoding="utf-8")), args.ready_timeout)
    print(json.dumps(outcomes, indent=2))
    if args.expect and outcomes != json.loads(args.expect.read_text(encoding="utf-8")):
        parser.exit(1, "Marquez outcomes differ from the recorded compatibility baseline\n")
