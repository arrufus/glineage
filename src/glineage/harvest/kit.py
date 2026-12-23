"""The harvester kit: read a platform's access history by period, and send what it shows as ordinary run events.

A harvester is a delegated monitor (CV-1). It sends one COMPLETE run event per consumer and period, waits for a
durable receipt for every event, and only then checkpoints the period. A period is read only once the platform says its
history is final. A period it can't read, or whose history changed, becomes a gap, which a later complete read
repairs where it can. Run IDs and coverage command IDs derive from the period, so reading a period again sends the
same requests, and the service returns their first receipts.

The kit uses only the standard library and the core install's jsonschema. It talks to GLineage through a `call`
function, `call(method, path, body) -> (status, document)`, which the CLI provides. See docs/m16-harvesters-plan.md.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from uuid import NAMESPACE_URL, uuid4, uuid5

from jsonschema import Draft202012Validator

from ..contracts import RUN_SCHEMA_URL, validate_run_event
from ..sdk import share_facet


LINEAGE = "/api/v1/lineage"
COVERAGE = "/api/v1/coverage/commands"
# A stable producer: reading a period again must send byte-for-byte the same event, whatever the release.
PRODUCER = "https://github.com/arrufus/glineage/tree/main/src/glineage/harvest"
SCHEMA_FACET = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet"
JOB_TYPE_FACET = "https://openlineage.io/spec/facets/2-0-4/JobTypeJobFacet.json#/$defs/JobTypeJobFacet"
RUN_IDS = uuid5(NAMESPACE_URL, "https://arrufus.github.io/glineage/harvest/runs")
IDENTITIES = ("tag", "role", "user")
UNIDENTIFIED = "unidentified"

# Gap reasons. The first word of a gap's reason is its code.
HISTORY_UNREADABLE = "history_unreadable"
HISTORY_UNAVAILABLE = "history_unavailable"
HISTORY_CHANGED = "history_changed"
EVENTS_REFUSED = "events_refused"
_REASONS = {
    HISTORY_UNREADABLE: "the platform's access history couldn't be read for the period",
    HISTORY_UNAVAILABLE: "the platform no longer holds access history for the period",
    HISTORY_CHANGED: "the period's history differs from what was sent, so reads arrived after the stated latency",
    EVENTS_REFUSED: "GLineage refused events for the period",
}
# A gap of these kinds can't be repaired by reading again: the history is gone, or differs from what was sent.
_FINAL_GAPS = (HISTORY_UNAVAILABLE, HISTORY_CHANGED)

CONFIG_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["kind", "scopeId", "namespace", "start", "state"],
    "additionalProperties": False,
    "properties": {
        "kind": {"type": "string", "minLength": 1},
        "scopeId": {"type": "string", "minLength": 1},
        "namespace": {"type": "string", "minLength": 1},
        "start": {"type": "string", "format": "date-time"},
        "state": {"type": "string", "minLength": 1},
        "producer": {"type": "string", "format": "uri"},
        "periodSeconds": {"type": "integer", "minimum": 60, "maximum": 86400},
        "pollSeconds": {"type": "integer", "minimum": 1, "maximum": 86400},
        "marginSeconds": {"type": "integer", "minimum": 0, "maximum": 86400},
        "failureSeconds": {"type": "integer", "minimum": 0, "maximum": 604800},
        "maxPeriodsPerPoll": {"type": "integer", "minimum": 1, "maximum": 10000},
        "maxEventBytes": {"type": "integer", "minimum": 4096, "maximum": 2097152},
        "consumer": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"enum": list(IDENTITIES)}},
        "platform": {"type": "object"},
    },
}
_CONFIG = Draft202012Validator(CONFIG_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)


class HistoryUnavailable(Exception):
    """The platform no longer holds history for the period, so it can never be read."""


class HarvestError(Exception):
    """A harvester can't go on, such as when its state belongs to another scope."""


@dataclass(frozen=True)
class ObjectRead:
    """A table or view one query named, with the columns it read."""
    namespace: str
    name: str
    columns: tuple = ()


@dataclass(frozen=True)
class Read:
    """One successful query, by its platform ID, with the identities that ran it and the objects it read."""
    query_id: str
    at: datetime
    objects: tuple
    user: str | None = None
    role: str | None = None
    tag: str | None = None


class Platform:
    """A source of access history. Subclasses read one period's history and say how far it is final."""

    kind = "platform"
    # The OpenLineage job type facet's integration, such as SNOWFLAKE.
    integration = "PLATFORM"
    # The platform's stated maximum delay before its history holds a read.
    latency_seconds = 0
    # The margin added to the latency, unless the configuration sets one.
    default_margin_seconds = 0

    def final_through(self, now):
        """The instant before which the platform's history is complete."""
        return now - timedelta(seconds=self.latency_seconds)

    def reads(self, start, end):
        """The successful reads whose query started in [start, end). Raises HistoryUnavailable past retention."""
        raise NotImplementedError

    def verify(self):
        """Raise HarvestError if the platform's history can't be read at all, such as for a missing grant."""

    def close(self):
        pass


def utc(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00") if text.endswith("Z") else text)
    if value.tzinfo is None:
        raise ValueError(f"Give {text} with a UTC offset, such as 2026-11-23T00:00:00Z")
    return value.astimezone(timezone.utc)


def text(moment):
    """An instant as RFC 3339 in UTC, to the microsecond only when it has one."""
    moment = moment.astimezone(timezone.utc)
    spec = "microseconds" if moment.microsecond else "seconds"
    return moment.isoformat(timespec=spec).replace("+00:00", "Z")


@dataclass
class Config:
    kind: str
    scope_id: str
    namespace: str
    start: datetime
    state: Path
    platform: dict
    producer: str = PRODUCER
    period_seconds: int = 3600
    poll_seconds: int = 900
    margin_seconds: int | None = None
    failure_seconds: int = 3600
    max_periods_per_poll: int = 24
    max_event_bytes: int = 1024 * 1024
    consumer: tuple = IDENTITIES
    # The folder relative paths in the configuration start from: its file's.
    base: Path = Path(".")

    @classmethod
    def load(cls, path):
        path = Path(path)
        document = json.loads(path.read_text(encoding="utf-8"))
        try:
            return cls.from_document(document, base=path.parent)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from None

    @classmethod
    def from_document(cls, document, base=Path(".")):
        errors = sorted(_CONFIG.iter_errors(document), key=lambda error: list(error.path))
        if errors:
            where = "/".join(str(part) for part in errors[0].path) or "the configuration"
            raise ValueError(f"{where}: {errors[0].message}")
        names = {"scopeId": "scope_id", "periodSeconds": "period_seconds", "pollSeconds": "poll_seconds",
                 "marginSeconds": "margin_seconds", "failureSeconds": "failure_seconds",
                 "maxPeriodsPerPoll": "max_periods_per_poll", "maxEventBytes": "max_event_bytes"}
        values = {names.get(key, key): value for key, value in document.items()}
        values["start"] = utc(document["start"])
        state = Path(document["state"])
        values["state"] = state if state.is_absolute() else base / state
        values["consumer"] = tuple(document.get("consumer", IDENTITIES))
        values.setdefault("platform", {})
        config = cls(**values, base=base)
        if 86400 % config.period_seconds:
            raise ValueError("periodSeconds must divide a day, such as 900, 3600 or 86400")
        return config


def period_start(moment, seconds):
    """The start of the period that holds the instant. Periods are aligned to the Unix epoch."""
    epoch = int(moment.timestamp())
    return datetime.fromtimestamp(epoch - epoch % seconds, timezone.utc)


def consumer_name(read, order):
    for kind in order:
        value = getattr(read, kind)
        if isinstance(value, str) and value.strip():
            return f"{kind}:{value.strip()}"
    return UNIDENTIFIED


def summarize(reads, order):
    """For each consumer, the datasets it read, with their columns and the number of queries."""
    consumers = {}
    seen = set()
    for read in reads:
        if read.query_id in seen:
            continue
        seen.add(read.query_id)
        name = consumer_name(read, order)
        entry = consumers.setdefault(name, {"datasets": {}})
        for item in read.objects:
            dataset = entry["datasets"].setdefault((item.namespace, item.name), {"columns": set(), "queries": set()})
            dataset["columns"].update(column for column in item.columns if isinstance(column, str) and column)
            dataset["queries"].add(read.query_id)
    return {name: entry for name, entry in consumers.items() if entry["datasets"]}


def run_id(namespace, job, start, end, part):
    return str(uuid5(RUN_IDS, json.dumps([namespace, job, text(start), text(end), part], separators=(",", ":"))))


def _input(config, namespace, name, dataset, period):
    return {
        "namespace": namespace, "name": name,
        "facets": {"schema": {"_producer": config.producer, "_schemaURL": SCHEMA_FACET,
                              "fields": [{"name": column} for column in sorted(dataset["columns"])]}},
        "inputFacets": {"glineage_share": share_facet(config.producer, "input", period=period,
                                                      read_count=len(dataset["queries"]))},
    }


def _encoded(event):
    return json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def events(config, platform, start, end, reads):
    """The run events for one period: one COMPLETE event per consumer, split by datasets if it would be too large.

    Each event's time is the period's start. It depends on nothing read, so history that changed gives a conflicting
    event, not a new one. It lies inside the period, so the period's checkpoint covers it whenever it is sent.
    """
    period = {"start": text(start), "end": text(end)}
    result = []
    for job, entry in sorted(summarize(reads, config.consumer).items()):
        job_document = {"namespace": config.namespace, "name": job, "facets": {"jobType": {
            "_producer": config.producer, "_schemaURL": JOB_TYPE_FACET, "processingType": "BATCH",
            "integration": platform.integration, "jobType": "QUERY"}}}

        def build(part, items):
            return {"producer": config.producer, "schemaURL": RUN_SCHEMA_URL, "eventType": "COMPLETE",
                    "eventTime": text(start), "run": {"runId": run_id(config.namespace, job, start, end, part)},
                    "job": job_document, "inputs": items, "outputs": []}

        # Each part's size is the empty event's plus its inputs', with a comma between inputs.
        overhead = len(_encoded(build(0, [])))
        parts, current, size = [], [], overhead
        for (namespace, name), dataset in sorted(entry["datasets"].items()):
            item = _input(config, namespace, name, dataset, period)
            length = len(_encoded(item)) + (1 if current else 0)
            if current and size + length > config.max_event_bytes:
                parts.append(current)
                current, size, length = [], overhead, length - 1
            if overhead + length > config.max_event_bytes:
                raise ValueError(f"The reads of {namespace} {name} by {job} don't fit in one event")
            current.append(item)
            size += length
        parts.append(current)
        for index, items in enumerate(parts):
            event = build(index, items)
            validate_run_event(event)
            result.append(event)
    return result


@dataclass
class State:
    """What the harvester keeps between polls: the next period, a failing period, and the gaps it may repair."""
    scope_id: str
    cursor: datetime
    failing_since: datetime | None = None
    gaps: list = field(default_factory=list)

    @classmethod
    def load(cls, config):
        try:
            document = json.loads(config.state.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls(config.scope_id, period_start(config.start, config.period_seconds))
        if document.get("version") != 1 or document.get("scopeId") != config.scope_id:
            raise HarvestError(f"{config.state} holds the state of another scope or format")
        return cls(config.scope_id, utc(document["cursor"]),
                   utc(document["failingSince"]) if document.get("failingSince") else None, document.get("gaps", []))

    def save(self, path):
        document = {"version": 1, "scopeId": self.scope_id, "cursor": text(self.cursor), "gaps": self.gaps}
        if self.failing_since:
            document["failingSince"] = text(self.failing_since)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(document, stream, indent=2)
                stream.write("\n")
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise


class Unavailable(Exception):
    """GLineage couldn't be reached or answered with a retryable status. Nothing is checkpointed."""


@dataclass
class Outcome:
    """What sending a period's events gave: every event received, a conflict, or a refusal."""
    sent: int = 0
    already: int = 0
    conflicts: list = field(default_factory=list)
    refusals: list = field(default_factory=list)


class Harvester:
    """Runs a platform's harvest against one harvested monitoring scope."""

    def __init__(self, config, platform, call, *, clock=None, log=None):
        self.config = config
        self.platform = platform
        self.call = call
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.log = log or (lambda message: None)
        margin = config.margin_seconds
        self.margin = timedelta(seconds=platform.default_margin_seconds if margin is None else margin)

    @property
    def minimum_heartbeat_seconds(self):
        """The scope's heartbeat must exceed this, or a live harvester's checkpoints will seem stale (CV-2)."""
        return (self.platform.latency_seconds + int(self.margin.total_seconds()) + self.config.period_seconds
                + self.config.poll_seconds)

    def final(self, now):
        """The end of the last whole period whose history is final, minus the margin."""
        through = min(self.platform.final_through(now), now) - self.margin
        return period_start(through, self.config.period_seconds)

    # Requests to GLineage.

    def _send(self, path, document):
        try:
            status, body = self.call("POST", path, _encoded(document))
        except OSError as error:
            raise Unavailable(f"GLineage couldn't be reached: {error}") from error
        if status in (408, 425, 429) or status >= 500:
            raise Unavailable(f"GLineage answered {status}")
        return status, body if isinstance(body, dict) else {}

    def _coverage(self, kind, command_id, **values):
        status, body = self._send(COVERAGE, {"commandId": command_id, "kind": kind, "scopeId": self.config.scope_id,
                                             **values})
        if status not in (200, 201):
            raise HarvestError(f"GLineage refused the {kind}: {status} {body.get('code')} {body.get('message', '')}")
        return body

    def _command_id(self, kind, start, end, *extra):
        return "harvest-" + str(uuid5(RUN_IDS, json.dumps([self.config.scope_id, kind, text(start), text(end), *extra])))

    def heartbeat(self):
        return self._coverage("heartbeat", f"harvest-heartbeat-{uuid4()}")

    def checkpoint(self, start, end):
        return self._coverage("checkpoint", self._command_id("checkpoint", start, end),
                              interval={"start": text(start), "end": text(end)})

    def gap(self, start, end, code):
        # The reason depends only on the code, so sending the gap again sends the same command.
        body = self._coverage("gap", self._command_id("gap", start, end, code),
                              interval={"start": text(start), "end": text(end)}, reason=f"{code}: {_REASONS[code]}")
        return body["receiptId"]

    def repair(self, gap):
        self._coverage("repair", self._command_id("repair", utc(gap["start"]), utc(gap["end"]), gap["receiptId"]),
                       interval={"start": gap["start"], "end": gap["end"]}, supersedesReceiptId=gap["receiptId"],
                       reason="Read again completely, and every event received")

    def send(self, documents):
        outcome = Outcome()
        for event in documents:
            status, body = self._send(LINEAGE, event)
            if status == 201:
                outcome.sent += 1
            elif status == 200:
                outcome.already += 1
            elif status == 409 and body.get("code") == "event_conflict":
                outcome.conflicts.append(event["run"]["runId"])
            else:
                outcome.refusals.append(f"{status} {body.get('code', 'http_error')}")
        return outcome

    # Periods.

    def read(self, start, end):
        """The period's events. Raises HistoryUnavailable, or any error the platform raises."""
        return events(self.config, self.platform, start, end, self.platform.reads(start, end))

    def harvest(self, state, start, end, now):
        """Read, send and checkpoint one period. Returns False when the period must wait for a later poll."""
        try:
            documents = self.read(start, end)
        except HistoryUnavailable as error:
            self._close_period(state, start, end, HISTORY_UNAVAILABLE, str(error) or None)
            return True
        except (Unavailable, HarvestError):
            raise
        except Exception as error:  # noqa: BLE001 — any platform failure only delays the period.
            return self._failed(state, start, end, now, HISTORY_UNREADABLE, f"{type(error).__name__}: {error}")
        outcome = self.send(documents)
        if outcome.conflicts:
            self._close_period(state, start, end, HISTORY_CHANGED, f"{len(outcome.conflicts)} runs differ")
            return True
        if outcome.refusals:
            return self._failed(state, start, end, now, EVENTS_REFUSED, ", ".join(sorted(set(outcome.refusals))))
        # Every event has a durable receipt, so the period can be attested (CV-1).
        self.checkpoint(start, end)
        self.log(f"{text(start)} to {text(end)}: {len(documents)} events, {outcome.sent} new, checkpointed")
        state.failing_since = None
        return True

    def _failed(self, state, start, end, now, code, detail):
        state.failing_since = state.failing_since or now
        if now - state.failing_since < timedelta(seconds=self.config.failure_seconds):
            self.log(f"{text(start)} to {text(end)}: {code} ({detail}), retrying next poll")
            return False
        self._close_period(state, start, end, code, detail)
        return True

    def _close_period(self, state, start, end, code, detail):
        """Report a gap, and move on without checkpointing the period. Coverage resumes after it, never through it.

        A later complete read checkpoints the period, then repairs the gap. Checkpointing it now would make that read's
        events late deliveries, which invalidate coverage until repaired one by one (CV-1).
        """
        receipt = self.gap(start, end, code)
        if not any(item["receiptId"] == receipt for item in state.gaps):
            state.gaps.append({"start": text(start), "end": text(end), "receiptId": receipt, "code": code,
                               "repairable": code not in _FINAL_GAPS})
        state.failing_since = None
        self.log(f"{text(start)} to {text(end)}: gap, {code}" + (f" ({detail})" if detail else ""))

    def retry_gaps(self, state):
        """Read each repairable gap's period again, and repair it once every event is received."""
        for gap in [item for item in state.gaps if item["repairable"]][:self.config.max_periods_per_poll]:
            start, end = utc(gap["start"]), utc(gap["end"])
            try:
                documents = self.read(start, end)
            except HistoryUnavailable:
                gap["repairable"] = False
                continue
            except (Unavailable, HarvestError):
                raise
            except Exception:  # noqa: BLE001 — still unreadable. Try again next poll.
                continue
            outcome = self.send(documents)
            if outcome.conflicts:
                gap["repairable"] = False
                continue
            if outcome.refusals:
                continue
            # Every event has a receipt, so the period can be attested, and then its gap repaired.
            self.checkpoint(start, end)
            self.repair(gap)
            state.gaps.remove(gap)
            self.log(f"{gap['start']} to {gap['end']}: read again, gap repaired")

    def poll(self, state=None):
        """One poll: a heartbeat, then each final period from the cursor, oldest first. Returns the state."""
        state = state or State.load(self.config)
        now = self.clock()
        self.heartbeat()
        try:
            final = self.final(now)
        except Exception as error:  # noqa: BLE001 — a platform that can't say how far it's final delays every period.
            self.log(f"The platform can't say how far its history is final ({type(error).__name__}: {error})")
            return state
        step = timedelta(seconds=self.config.period_seconds)
        done = 0
        while state.cursor + step <= final and done < self.config.max_periods_per_poll:
            if not self.harvest(state, state.cursor, state.cursor + step, now):
                break
            state.cursor += step
            done += 1
            state.save(self.config.state)
        self.retry_gaps(state)
        state.save(self.config.state)
        return state
