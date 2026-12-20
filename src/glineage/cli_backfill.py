"""glineage backfill marquez: send the run events Marquez holds for a period to GLineage, unchanged. Standard library
only.

Marquez's GET /api/v1/events/lineage returns run events ordered by event time alone, and pages by offset, which can
skip or repeat events that share an event time. So the command reads by time slice instead: each slice in one page
with a limit larger than it holds. A slice that fills its limit is halved and read again. `after` is inclusive and
`before` exclusive, so the halves never share an event.

Marquez serves each event from its own model, which writes every property it knows and the event left out as null.
OpenLineage allows no null there, so the command drops each null member and sends the rest as Marquez served it,
through ordinary ingest, under the caller's token. That token must be the source's whose producer emitted the events.
See docs/m12-discovery-onboarding-plan.md.
"""

from datetime import datetime, timedelta, timezone
import json
import os
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


LINEAGE = "/api/v1/lineage"
EVENTS = "/api/v1/events/lineage"
PAGE_LIMIT = 1000
# A slice one microsecond wide can't be halved. Its limit grows to this before the command gives up.
MAX_LIMIT = 64_000
_STEP = timedelta(microseconds=1)
OUTCOMES = ("accepted", "alreadyReceived", "conflicting", "outOfScope", "tooLarge", "malformed", "refused")
_LABELS = {"accepted": "accepted", "alreadyReceived": "already received", "conflicting": "conflicting",
           "outOfScope": "out of scope", "tooLarge": "too large", "malformed": "malformed", "refused": "refused"}


def instant(text):
    """An RFC 3339 time with an offset, as a UTC datetime."""
    value = datetime.fromisoformat(text.replace("Z", "+00:00") if text.endswith("Z") else text)
    if value.tzinfo is None:
        raise ValueError(f"Give {text} with a UTC offset, such as 2026-11-23T00:00:00Z")
    return value.astimezone(timezone.utc)


def _text(moment):
    return moment.isoformat(timespec="microseconds").replace("+00:00", "Z")


def events_in(text):
    """The events of a Marquez events page."""
    page = json.loads(text)
    if not isinstance(page, dict) or not isinstance(page.get("events"), list):
        raise ValueError("Marquez returned a page without a list of events")
    return page["events"]


def restore(value):
    """The event without the null members Marquez's model adds for each property the event left out."""
    if isinstance(value, dict):
        return {key: restore(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [restore(item) for item in value]
    return value


class Marquez:
    def __init__(self, url, token=None, timeout=60):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.query or parts.fragment:
            raise ValueError("Give Marquez's base URL, such as http://localhost:5000")
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout
        self.requests = 0

    def read(self, after, before, limit):
        query = urlencode({"after": _text(after), "before": _text(before), "sortDirection": "asc", "limit": limit})
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        self.requests += 1
        try:
            with urlopen(Request(f"{self.url}{EVENTS}?{query}", headers=headers), timeout=self.timeout) as response:
                return events_in(response.read().decode("utf-8"))
        except HTTPError as error:
            with error:
                raise ValueError(f"Marquez refused the read of {_text(after)} to {_text(before)}: HTTP {error.code}") \
                    from None


def read_slices(marquez, after, before, limit=PAGE_LIMIT):
    """Yield every event from after, inclusive, to before, exclusive, once each, in event time order."""
    pending = [(after, before)]
    while pending:
        start, end = pending.pop()
        events = marquez.read(start, end, limit)
        if len(events) < limit:
            yield from events
            continue
        if end - start > _STEP:
            middle = start + (end - start) // 2
            # The earlier half is read first, so events keep their order.
            pending.extend([(middle, end), (start, middle)])
            continue
        size = limit
        while len(events) >= size:
            if size >= MAX_LIMIT:
                raise ValueError(f"More than {MAX_LIMIT} events share the event time {_text(start)}")
            size = min(size * 2, MAX_LIMIT)
            events = marquez.read(start, end, size)
        yield from events


def _outcome(status, body):
    code = body.get("code") if isinstance(body, dict) else None
    if status == 201:
        return "accepted"
    if status == 200:
        return "alreadyReceived"
    if status == 409:
        return "conflicting"
    if status == 403 and code == "job_out_of_scope":
        return "outOfScope"
    if status == 413:
        return "tooLarge"
    if status == 422:
        return "malformed"
    return "refused"


def _identity(event):
    run = event.get("run", {}) if isinstance(event, dict) else {}
    return {"eventTime": event.get("eventTime"), "eventType": event.get("eventType"), "runId": run.get("runId")}


def backfill(args, call):
    after, before = instant(args.after), instant(args.before)
    if after >= before:
        raise ValueError("--after must precede --before")
    if args.limit < 1:
        raise ValueError("--limit must be at least 1")
    marquez = Marquez(args.marquez_url, os.environ.get("MARQUEZ_TOKEN"))
    counts = dict.fromkeys(OUTCOMES, 0)
    read = skipped = 0
    refusals = []
    for event in read_slices(marquez, after, before, args.limit):
        read += 1
        event = restore(event)
        job = event.get("job", {}) if isinstance(event, dict) else {}
        if args.namespace is not None and job.get("namespace") != args.namespace:
            skipped += 1
            continue
        status, body = call("POST", LINEAGE, json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        outcome = _outcome(status, body)
        counts[outcome] += 1
        if outcome not in ("accepted", "alreadyReceived"):
            code = body.get("code") if isinstance(body, dict) else None
            refusals.append({**_identity(event), "status": status, "code": code})
    summary = {"after": _text(after), "before": _text(before), "read": read, "otherNamespaces": skipped,
               "marquezRequests": marquez.requests, **counts, "refusals": refusals}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        namespace = f", {skipped} from other namespaces" if args.namespace is not None else ""
        print(f"Read {read} events from Marquez, {_text(after)} to {_text(before)}, in {marquez.requests} "
              f"requests{namespace}")
        print("  " + " · ".join(f"{_LABELS[key]} {counts[key]}" for key in OUTCOMES if counts[key] or key != "refused"))
        for item in refusals:
            print(f"  Refused {item['status']} {item['code']}: {item['eventType']} of run {item['runId']} at "
                  f"{item['eventTime']}", file=sys.stderr)
    return 1 if refusals else 0


def add_parsers(groups):
    group = groups.add_parser("backfill", help="Send run events another lineage service holds to GLineage")
    sources = group.add_subparsers(dest="action", required=True)
    marquez = sources.add_parser("marquez", help="Send the run events Marquez holds for a period, unchanged")
    marquez.add_argument("--url", dest="marquez_url", required=True, help="Marquez's base URL")
    marquez.add_argument("--after", required=True, help="RFC 3339 start of the period, inclusive")
    marquez.add_argument("--before", required=True,
                         help="RFC 3339 end of the period, exclusive. End it where live ingest began.")
    marquez.add_argument("--namespace", help="Only the runs of jobs in this namespace")
    marquez.add_argument("--limit", type=int, default=PAGE_LIMIT,
                         help="Events per Marquez request. A time slice that fills it is halved.")
    marquez.set_defaults(run=backfill)
