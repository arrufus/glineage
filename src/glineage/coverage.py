"""Evaluate completeness and recency from scoped, immutable coverage records."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from itertools import accumulate

from .aliases import canonical
from .models import Instant, selector_matches


EARLIEST = Instant.parse("0001-01-01T00:00:00Z")


@dataclass(frozen=True, order=True)
class Interval:
    start: Instant
    end: Instant

    @classmethod
    def parse(cls, data):
        return cls(Instant.parse(data["start"]), Instant.parse(data["end"]))

    @property
    def document(self):
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}

    def contains(self, instant):
        return self.start <= instant < self.end

    def intersection(self, other):
        start, end = max(self.start, other.start), min(self.end, other.end)
        return Interval(start, end) if start < end else None

    def subtract(self, other):
        common = self.intersection(other)
        if not common:
            return [self]
        return [Interval(start, end) for start, end in ((self.start, common.start), (common.end, self.end)) if start < end]


def edge_key(edge):
    dataset = edge["dataset"]
    return edge["providerId"], edge["consumerId"], dataset["namespace"], dataset["name"]


def edge_document(edge):
    provider, consumer, namespace, name = edge
    return {"providerId": provider, "consumerId": consumer, "dataset": {"namespace": namespace, "name": name}}


def admitted_edges(admission, aliases):
    job = canonical(admission["jobEndpoint"]["endpointId"], aliases)
    for item in admission["datasets"]:
        endpoint = canonical(item["endpoint"]["endpointId"], aliases)
        if endpoint != job:
            provider, consumer = (endpoint, job) if item["direction"] == "inputs" else (job, endpoint)
            yield provider, consumer, item["namespace"], item["name"]


@dataclass
class Scope:
    data: dict
    endpoint: str
    counterparties: set
    latest_signal: Instant | None = None
    latest_signal_receipt: str | None = None
    assertions: list = field(default_factory=list)
    invalidations: list = field(default_factory=list)
    repairs: dict = field(default_factory=lambda: defaultdict(list))
    # A scope is loaded for one evaluation, so what it derives from its assertions is kept for that evaluation.
    _clipped: dict = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_data(cls, data, aliases):
        return cls(data, canonical(data["endpointId"], aliases),
                   {canonical(endpoint, aliases) for endpoint in data.get("counterpartyEndpointIds", [])})

    @property
    def id(self):
        return self.data["scopeId"]

    @property
    def source(self):
        return self.data["sourceId"]

    @property
    def start(self):
        return Instant.parse(self.data["effectiveFrom"])

    @property
    def end(self):
        time = self.data.get("effectiveTo")
        return Instant.parse(time) if time else None

    @property
    def heartbeat(self):
        return int(self.data["heartbeatSeconds"])

    @property
    def level(self):
        """The coverage level the scope's checkpoints attest. Scopes registered before M16 are instrumented."""
        return self.data.get("coverageLevel", "instrumented")

    def effective(self, instant):
        return self.start <= instant and (self.end is None or instant < self.end)

    def active(self, end):
        return self.effective(end) and not self.overdue(end)

    def overdue(self, end):
        return (self.latest_signal or self.start) < end.minus(self.heartbeat)

    def matches(self, edge):
        provider, consumer, namespace, name = edge
        endpoint, other = (provider, consumer) if self.data["direction"] == "outbound" else (consumer, provider)
        selector = self.data["dataset"]
        return (self.endpoint == endpoint and (self.data.get("allCounterparties") or other in self.counterparties)
                and namespace == selector["namespace"] and selector_matches(selector["name"], name))

    def clipped(self, end):
        # Use the clipped end of every assertion, including those which a gap will invalidate. Every edge in a report
        # clips at the report's end, so the result is kept for each end.
        if end not in self._clipped:
            bounds = Interval(self.start, min(self.end or end, end))
            self._clipped[end] = [(clipped, entry) for entry in self.assertions
                                  if (clipped := entry.interval.intersection(bounds))]
        return self._clipped[end]

    @cached_property
    def _ordered(self):
        """The assertions clipped to the scope's own bounds, in the order `cover` reads them, with their start times and
        the latest end reached so far, for finding the few that can cover an interval."""
        spans = []
        for entry in self.assertions:
            start = max(entry.interval.start, self.start)
            end = entry.interval.end if self.end is None else min(entry.interval.end, self.end)
            if start < end:
                spans.append((Interval(start, end), entry))
        spans.sort(key=lambda pair: (pair[0].start, pair[1].position))
        return spans, [span.start for span, _ in spans], list(accumulate((span.end for span, _ in spans), max))

    def covering(self, interval):
        """The assertions `cover` can use for `interval`, as `clipped(interval.end)` gives them.

        `cover` skips a span that ends by the point it has reached, and stops at one that starts after it, or once it
        reaches the interval's end. So the spans before the first whose running latest end passes the interval's
        start, and those starting at or after its end, never change its result, and clipping at the end doesn't either.
        """
        spans, starts, reach = self._ordered
        return spans[bisect_right(reach, interval.start):bisect_left(starts, interval.end)]

    def blockers(self, interval, edge):
        blocking = []
        repaired = []
        for entry in self.invalidations:
            if entry.edge is not None and entry.edge != edge:
                continue
            if entry.interval is not None:
                overlap = interval.intersection(entry.interval)
                if overlap is None:
                    continue
                remaining = [overlap]
                for repair in self.repairs[entry.receipt]:
                    if repair.interval is None:
                        remaining = []
                    else:
                        remaining = [part for span in remaining for part in span.subtract(repair.interval)]
                    if repair.interval is None or overlap.intersection(repair.interval):
                        repaired.append(repair)
                if remaining:
                    blocking.append(entry)
            elif interval.contains(entry.point):
                fixes = [repair for repair in self.repairs[entry.receipt]
                         if repair.interval is None or repair.interval.contains(entry.point)]
                if fixes:
                    repaired.extend(fixes)
                else:
                    blocking.append(entry)
        return blocking, repaired

    def cover(self, interval, edge, clipped):
        blocked, repairs = self.blockers(interval, edge)
        current = interval.start
        used = []
        for span, entry in sorted(clipped, key=lambda pair: (pair[0].start, pair[1].position)):
            if span.end <= current:
                continue
            if span.start > current:
                break
            current = span.end
            used.append(entry)
            if current >= interval.end:
                break
        return current >= interval.end and not blocked, used, blocked, repairs


@dataclass(frozen=True)
class Record:
    position: int
    receipt: str
    data: dict
    received: Instant
    aliases: dict

    @cached_property
    def interval(self):
        interval = self.data.get("interval")
        return Interval.parse(interval) if interval else None

    @property
    def point(self):
        return Instant.parse(self.data["eventTime"])

    @property
    def edge(self):
        if "edge" not in self.data:
            return None
        provider, consumer, namespace, name = edge_key(self.data["edge"])
        return canonical(provider, self.aliases), canonical(consumer, self.aliases), namespace, name


_SCOPE_ROWS = """
    SELECT s.scope_id, s.data, closure.effective_to
      FROM coverage_scope s
      LEFT JOIN LATERAL (
          SELECT effective_to FROM coverage_scope_end c
           WHERE c.scope_id = s.scope_id AND c.position <= %(checkpoint)s
           ORDER BY c.position DESC LIMIT 1
      ) closure ON true
     WHERE s.position <= %(checkpoint)s AND (%(scope)s::text IS NULL OR s.scope_id = %(scope)s)
     ORDER BY s.scope_id
"""


def scope_rows(cursor, checkpoint, scope_id=None):
    """Return each scope's registration with its latest operator-amended end applied."""
    return [
        (row["scope_id"], {**row["data"], "effectiveTo": row["effective_to"]} if row["effective_to"] else row["data"])
        for row in cursor.execute(_SCOPE_ROWS, {"checkpoint": checkpoint, "scope": scope_id})
    ]


def load_scopes(cursor, checkpoint, aliases):
    return {scope_id: Scope.from_data(data, aliases) for scope_id, data in scope_rows(cursor, checkpoint)}


def load_coverage(cursor, checkpoint, end, aliases):
    scopes = load_scopes(cursor, checkpoint, aliases)
    if not scopes:
        return scopes
    records = cursor.execute(
        """
        SELECT e.position, e.received_at, r.id, e.payload AS data
          FROM ledger_entry e JOIN receipt r USING (position)
         WHERE e.kind = 'coverage_command' AND e.payload ->> 'kind' <> 'heartbeat'
           AND e.payload ->> 'scopeId' = ANY(%s) AND e.position <= %s
        UNION ALL
        SELECT g.position, e.received_at, r.id, g.data || '{"kind":"gap"}'::jsonb
          FROM projection_gap g JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
         WHERE g.position <= %s
        UNION ALL
        SELECT n.position, e.received_at, r.id, n.data
          FROM projection_coverage_notice n JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
         WHERE n.position <= %s
        ORDER BY position, data
        """, (list(scopes), checkpoint, checkpoint, checkpoint),
    )
    superseded = set()
    for row in records:
        data = row["data"]
        scope = scopes.get(data.get("scopeId"))
        if scope is None or scope.source != data.get("sourceId"):
            continue
        record = Record(row["position"], str(row["id"]), data, Instant.parse(row["received_at"].isoformat()), aliases)
        kind = data["kind"]
        if kind == "checkpoint":
            if target := data.get("supersedesReceiptId"):
                superseded.add(target)
            scope.assertions.append(record)
        elif kind == "repair":
            scope.repairs[data["supersedesReceiptId"]].append(record)
        else:
            scope.invalidations.append(record)
    for scope in scopes.values():
        scope.assertions = [entry for entry in scope.assertions if entry.receipt not in superseded]
        _latest_signal(cursor, checkpoint, end, scope)
    return scopes


def _latest_signal(cursor, checkpoint, end, scope):
    # Ties on receipt time keep the earliest heartbeat, then the earliest run update.
    bound = scope.end
    row = cursor.execute(
        """
        SELECT received_second, received_fraction, receipt_id FROM projection_scope_signal
         WHERE scope_id = %s AND position <= %s AND (received_second, received_fraction) <= (%s, %s)
           AND (%s::bigint IS NULL OR (signal_second, signal_fraction) < (%s::bigint, %s::text))
         ORDER BY received_second DESC, received_fraction DESC, heartbeat DESC, position
         LIMIT 1
        """,
        (scope.id, checkpoint, end.second, end.fraction, bound and bound.second, bound and bound.second,
         bound and bound.fraction),
    ).fetchone()
    if row:
        scope.latest_signal = Instant(row["received_second"], row["received_fraction"])
        scope.latest_signal_receipt = str(row["receipt_id"])


def _records(records):
    return list(dict.fromkeys(record.receipt for record in sorted(records, key=lambda record: record.position)))


@dataclass(frozen=True)
class Completeness:
    status: dict
    window_start: Instant
    scope: Scope | None = None
    through: Instant | None = None


def edge_completeness(scopes, edge, end, seconds):
    active = [scope for scope in scopes if scope.effective(end)]
    silent = bool(active) and all(scope.overdue(end) for scope in active)
    eligible, blocked = [], []
    for scope in scopes:
        clipped = scope.clipped(end)
        if not clipped:
            problems, _ = scope.blockers(Interval(end.minus(seconds), end), edge)
            blocked.extend(problems)
            continue
        through = max(span.end for span, _ in clipped)
        interval = Interval(through.minus(seconds), through)
        complete, used, problems, repairs = scope.cover(interval, edge, clipped)
        blocked.extend(problems)
        if complete and through >= end.minus(scope.heartbeat):
            horizon = next(record for span, record in clipped if span.end == through)
            eligible.append((scope, through, interval.start, horizon, used, repairs))

    if eligible:
        # The latest horizon wins. On a tie, instrumented coverage wins over harvested (CV-2), and then the scope ID
        # makes the choice deterministic.
        live = [item for item in eligible if not item[0].overdue(end)]
        selected = max(live or eligible, key=lambda item: (item[1], item[0].level == "instrumented", item[0].id))
        scope, through, start, horizon, used, repairs = selected
        status = {"level": scope.level, "reason": "Matching checkpoint coverage", "through": through.isoformat(),
                  "scopeId": scope.id, "checkpointReceiptId": horizon.receipt,
                  "evidenceReceipts": _records([horizon, *used, *repairs])}
        if scope.latest_signal:
            status["latestSignal"] = scope.latest_signal.isoformat()
            status["latestSignalReceiptId"] = scope.latest_signal_receipt
        if through < end:
            status["pending"] = Interval(through, end).document
        return Completeness(status, start, scope, through)

    reason = ("coverage_gap" if blocked else "scope_silent" if silent else
              "incomplete_checkpoints" if scopes else "no_matching_scope")
    status = {"level": "silent" if silent else "unobserved", "reason": {
        "coverage_gap": "Recorded loss or invalidation interrupts checkpoint coverage",
        "scope_silent": "Matching monitoring scopes are overdue",
        "incomplete_checkpoints": "Matching scopes lack a fresh, continuous checkpoint interval",
        "no_matching_scope": "No monitoring scope matches this edge",
    }[reason], "reasonCode": reason}
    latest = max((scope for scope in active if scope.latest_signal), key=lambda scope: scope.latest_signal, default=None)
    if latest:
        status["latestSignal"] = latest.latest_signal.isoformat()
        status["latestSignalReceiptId"] = latest.latest_signal_receipt
    if blocked:
        status["evidenceReceipts"] = _records(blocked)
        status["interruptions"] = [{"receiptId": record.receipt, "scopeId": record.data["scopeId"],
                                    "code": record.data.get("code", "reported_gap"),
                                    **({"interval": record.interval.document} if record.interval else {"eventTime": record.point.isoformat()})}
                                   for record in sorted(blocked, key=lambda record: record.position)]
    return Completeness(status, end.minus(seconds))


def historical_support(scopes, edge, interval):
    for scope in scopes:
        complete, used, _, repairs = scope.cover(interval, edge, scope.covering(interval))
        if complete:
            return {"scopeId": scope.id, "evidenceReceipts": _records([*used, *repairs])}
    return None


LEVELS = ("instrumented", "harvested", "silent", "unobserved")
# Instrumented and harvested coverage both meet CV-2, so both support reading silence as absence.
COVERED = ("instrumented", "harvested")


def coverage_counts(levels):
    counts = {level: 0 for level in LEVELS}
    for level in levels:
        counts[level] += 1
    total = sum(counts.values())
    return {"total": total, **counts, "fractions": {key: value / total if total else None for key, value in counts.items()}}


def covered_share(counts):
    """The share of a count's total that is instrumented or harvested. A count from before M16 has no harvested."""
    return sum(counts.get(level, 0) for level in COVERED) / counts["total"]
