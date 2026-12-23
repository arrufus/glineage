"""Schedules: reports issued at fixed UTC times, checked against their policies, and compared with the last.

A schedule runs at its start and every interval after. A run becomes due once its settle time has passed, so that
events sent shortly after the run's time arrive first. Each worker's scheduler claims due runs by inserting a row
keyed by schedule and run time, with a lease, so one worker issues each run and another takes it if that worker dies.
When a newer run is already due, older unrecorded runs are recorded as missed and only the newest is issued.
"""

from datetime import datetime, timedelta, timezone
import logging
import os
import socket
from threading import Event, Thread
from typing import Annotated
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from .auth import Actor
from .classification import Reason
from .models import Identifier, InputModel, Instant, ReportRequest, ServiceError, Timestamp
from .policies import MAX_VERSION, applies, check_policy, registered as registered_policy
from .query import ProjectionPending
from .reconciliation import FINDING_ORDER, report_slice
from .report_history import issue, series_key


_LOG = logging.getLogger(__name__)
REGISTER, CLOSE = "register_schedule", "close_schedule"
LEASE = timedelta(minutes=10)
# A failed run is tried again while it is the newest due run, up to this many times.
MAX_ATTEMPTS = 3
RETRY_AFTER = timedelta(minutes=1)
PENDING_AFTER = timedelta(seconds=5)
# A run's stored changes list at most this many findings of each kind, and count them all.
MAX_CHANGES = 100
_PRECEDENCE = {code: index for index, code in enumerate(FINDING_ORDER)}


def _whole_second(value):
    if Instant.parse(value).fraction:
        raise ValueError("A schedule starts at a whole second")
    return value


def _distinct(values, what):
    if len(set(values)) != len(values):
        raise ValueError(f"Each {what} may appear once")


class Schedule(InputModel):
    scheduleId: Identifier
    revision: Annotated[int, Field(ge=1, le=MAX_VERSION)]
    environment: Identifier
    lookbackSeconds: Annotated[int, Field(ge=1)] | None = None
    startsAt: Timestamp
    intervalSeconds: Annotated[int, Field(ge=60, le=366 * 86_400)]
    settleSeconds: Annotated[int, Field(ge=0)] = 900
    policies: Annotated[list[Identifier], Field(max_length=20)] = Field(default_factory=list)
    notify: Annotated[list[Identifier], Field(max_length=10)] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent(self):
        _whole_second(self.startsAt)
        if self.settleSeconds >= self.intervalSeconds:
            raise ValueError("A run settles before the next run's time, so settleSeconds is below intervalSeconds")
        _distinct(self.policies, "policy")
        _distinct(self.notify, "notification target")
        return self


class Closure(InputModel):
    """Ends a schedule. Runs at or after the closure's time don't happen."""
    scheduleId: Identifier
    effectiveAt: Timestamp | None = None
    reason: Reason | None = None


SCHEDULE_MODELS = {REGISTER: Schedule, CLOSE: Closure}


def principal(schedule_id):
    """The principal a schedule issues its reports as, which each report records as its issuer."""
    return f"schedule:{schedule_id}"


def _utc(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _registration(row):
    return {"receiptId": str(row["receipt_id"]), "checkpoint": row["position"], "receivedAt": _utc(row["received_at"]),
            "subject": row["subject"]}


class State:
    """A schedule's revisions, oldest first, and its closure, as the ledger holds them."""

    def __init__(self, schedule_id):
        self.schedule_id = schedule_id
        self.revisions = []
        self.closure = None

    @property
    def current(self):
        return self.revisions[-1]

    def document(self, now=None):
        data, registration = self.current
        result = {"schedule": data, "registration": registration,
                  "revisions": [item[0]["revision"] for item in self.revisions], "closed": None}
        if self.closure:
            result["closed"] = {**self.closure[0], "registration": self.closure[1]}
        if now is not None:
            upcoming = next_run(self, now)
            result["nextRunAt"] = _utc(upcoming) if upcoming else None
        return result


def load(cursor, schedule_id=None):
    """Every schedule's state, or one schedule's, by ID."""
    rows = cursor.execute(
        """SELECT e.kind, e.payload -> 'data' AS data, e.position, e.received_at, r.id AS receipt_id, r.subject
             FROM ledger_entry e JOIN receipt r USING (position)
            WHERE e.kind IN ('register_schedule', 'close_schedule')
              AND (%(id)s::text IS NULL OR e.payload #>> '{data,scheduleId}' = %(id)s)
            ORDER BY e.position""",
        {"id": schedule_id},
    ).fetchall()
    states = {}
    for row in rows:
        state = states.setdefault(row["data"]["scheduleId"], State(row["data"]["scheduleId"]))
        if row["kind"] == REGISTER:
            state.revisions.append((row["data"], _registration(row)))
        else:
            state.closure = (row["data"], _registration(row))
    return states


def check_registration(cursor, kind, data, received_at):
    """The receipt row a registration repeats, or None for a new record, and the data to store. A revision keeps its
    first document, a new revision follows every registered one, and a closed schedule takes no new revision."""
    state = load(cursor, data["scheduleId"]).get(data["scheduleId"])
    if kind == CLOSE:
        if state is None:
            raise ServiceError(404, "schedule_not_found", "The schedule is not registered")
        if state.closure is not None:
            raise ServiceError(409, "schedule_closed", "The schedule is already closed")
        return None, {**data, "effectiveAt": data.get("effectiveAt", _utc(received_at))}
    if state is not None:
        same = next((item for item in state.revisions if item[0]["revision"] == data["revision"]), None)
        if same is not None:
            if same[0] != data:
                raise ServiceError(409, "schedule_revision_conflict",
                                   "This schedule revision is already registered with a different document",
                                   path="/data/revision")
            receipt = cursor.execute(
                "SELECT r.*, e.received_at FROM receipt r JOIN ledger_entry e USING (position) WHERE r.id = %s",
                (same[1]["receiptId"],)).fetchone()
            return receipt, data
        if state.closure is not None:
            raise ServiceError(409, "schedule_closed", "The schedule is closed, so it takes no new revision")
        if state.current[0]["revision"] > data["revision"]:
            raise ServiceError(409, "stale_schedule_revision", "A newer revision of this schedule is already registered",
                               path="/data/revision", newestRevision=state.current[0]["revision"])
    for index, policy_id in enumerate(data["policies"]):
        versions = registered_policy(cursor, policy_id)
        if not versions:
            raise ServiceError(422, "unknown_policy", "The schedule names a policy that is not registered",
                               path=f"/data/policies/{index}")
        if not applies(versions[-1]["data"], data["environment"]):
            raise ServiceError(422, "policy_not_applicable", "The policy does not apply to the schedule's environment",
                               path=f"/data/policies/{index}")
    return None, data


# Run times. A schedule's runs are whole seconds: its start, and every interval after.

def _seconds(moment):
    return int(moment.timestamp())


def _at(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc)


class Grid:
    """The current revision's run times. A revision's runs are those due at or after it was registered, and a closed
    schedule's are those before its closure."""

    def __init__(self, state):
        data, registration = state.current
        self.start = Instant.parse(data["startsAt"]).second
        self.interval, self.settle = data["intervalSeconds"], data["settleSeconds"]
        earliest = Instant.parse(registration["receivedAt"]).second
        self.first = max(0, -(-(earliest - self.settle - self.start) // self.interval))
        self.last = None
        if state.closure:
            end = Instant.parse(state.closure[0]["effectiveAt"])
            # The last whole second before the closure.
            self.last = ((end.second if end.fraction else end.second - 1) - self.start) // self.interval

    def run(self, index):
        return self.start + index * self.interval

    def newest_due(self, now):
        """The index of the newest run due at now, or None."""
        index = (_seconds(now) - self.settle - self.start) // self.interval
        if self.last is not None:
            index = min(index, self.last)
        return index if index >= self.first else None

    def after(self, seconds):
        """The index of the first run after a time, such as a run another revision recorded."""
        return max(self.first, (seconds - self.start) // self.interval + 1)

    def next_run(self, now):
        """The time of the next run not yet due, or None once the schedule is closed before it."""
        index = max(self.first, (_seconds(now) - self.settle - self.start) // self.interval + 1)
        return None if self.last is not None and index > self.last else _at(self.run(index))


def next_run(state, now):
    return Grid(state).next_run(now)


# Runs

_LATEST = """
    SELECT s.id AS schedule_id, r.run_at, r.status, r.lease_until, r.attempts
      FROM unnest(%s::text[]) AS s(id)
      LEFT JOIN LATERAL (SELECT * FROM schedule_run WHERE schedule_id = s.id ORDER BY run_at DESC LIMIT 1) r ON true
"""


class Runner:
    """Claims and issues due runs. Each worker runs one in its scheduler thread."""

    def __init__(self, store, default_environment, *, worker=None, queue=None):
        self.store = store
        self.default_environment = default_environment
        self.worker = worker or f"{socket.gethostname()}:{os.getpid()}"
        # Queues each run's notifications, inside the transaction that records the run.
        self.queue = queue

    def run_due(self):
        """Claim and issue every schedule's newest due run. Returns how many runs were issued."""
        now = self.store.clock()
        with self.store.connect() as connection, connection.cursor() as cursor:
            states = load(cursor)
            latest = {row["schedule_id"]: row for row in cursor.execute(_LATEST, (sorted(states),))}
        issued = 0
        for schedule_id, state in states.items():
            grid = Grid(state)
            newest = grid.newest_due(now)
            if newest is None or not self._open(latest[schedule_id], grid.run(newest), now):
                continue
            try:
                issued += self._schedule(state, grid, newest, now)
            except Exception:  # noqa: BLE001
                _LOG.exception("Schedule %s failed and will be tried again", schedule_id)
        return issued

    @staticmethod
    def _open(latest, run, now):
        """Whether the newest due run needs work: it is unrecorded, or its claim lapsed, or it failed and can be tried
        again."""
        if latest["run_at"] is None or _seconds(latest["run_at"]) < run:
            return True
        return (_seconds(latest["run_at"]) == run and latest["status"] in ("claimed", "failed")
                and latest["lease_until"] <= now and latest["attempts"] < MAX_ATTEMPTS)

    def _schedule(self, state, grid, newest, now):
        data = state.current[0]
        run = grid.run(newest)
        with self.store.direct_connect() as connection, connection.cursor() as cursor:
            last = cursor.execute("SELECT max(run_at) AS run_at FROM schedule_run WHERE schedule_id = %s",
                                  (state.schedule_id,)).fetchone()["run_at"]
            first = grid.first if last is None else grid.after(_seconds(last))
            if first < newest:
                # Every run between the last recorded and the newest due is missed, so an outage is never silent.
                cursor.execute(
                    """INSERT INTO schedule_run (schedule_id, run_at, revision, due_at, status, recorded_at)
                       SELECT %(id)s, to_timestamp(run), %(revision)s, to_timestamp(run + %(settle)s), 'missed', %(now)s
                         FROM generate_series(%(first)s::bigint, %(last)s::bigint, %(interval)s::bigint) AS run
                       ON CONFLICT DO NOTHING""",
                    {"id": state.schedule_id, "revision": data["revision"], "settle": grid.settle, "now": now,
                     "first": grid.run(first), "last": grid.run(newest - 1), "interval": grid.interval})
            # A claim whose worker stopped before a newer run fell due is abandoned. A person can still issue its report.
            cursor.execute(
                """UPDATE schedule_run SET status = 'missed', lease_until = NULL, error = %s
                    WHERE schedule_id = %s AND status = 'claimed' AND lease_until <= %s AND run_at < %s""",
                (Jsonb({"code": "abandoned", "message": "The worker holding the run stopped before it finished"}),
                 state.schedule_id, now, _at(run)))
            claim = self._claim(cursor, state, run, now)
        if claim is None:
            return 0
        return self._issue(state, run, claim)

    def _claim(self, cursor, state, run, now):
        """Claim the run by inserting its row, or take over a lapsed claim or a failed run to try again."""
        data = state.current[0]
        claimed = cursor.execute(
            """INSERT INTO schedule_run (schedule_id, run_at, revision, due_at, status, recorded_at, claimed_by,
                                         lease_until, minimum_checkpoint)
               VALUES (%s, %s, %s, %s, 'claimed', %s, %s, %s, (SELECT position FROM ledger_head))
               ON CONFLICT DO NOTHING RETURNING *""",
            (state.schedule_id, _at(run), data["revision"], _at(run + data["settleSeconds"]), now, self.worker,
             now + LEASE),
        ).fetchone()
        if claimed is None:
            claimed = cursor.execute(
                """UPDATE schedule_run SET status = 'claimed', claimed_by = %s, lease_until = %s
                    WHERE schedule_id = %s AND run_at = %s AND status IN ('claimed', 'failed')
                      AND lease_until <= %s AND attempts < %s
                    RETURNING *""",
                (self.worker, now + LEASE, state.schedule_id, _at(run), now, MAX_ATTEMPTS),
            ).fetchone()
        return claimed

    def _release(self, state, run, values):
        assignments = ", ".join(f"{column} = %s" for column in values)
        with self.store.direct_connect() as connection:
            connection.execute(
                f"UPDATE schedule_run SET {assignments} WHERE schedule_id = %s AND run_at = %s AND claimed_by = %s",
                (*values.values(), state.schedule_id, _at(run), self.worker))

    def _issue(self, state, run, claim):
        data = state.current[0]
        actor = Actor(principal(state.schedule_id), frozenset({"report:issue"}), None)
        request = ReportRequest(reportEnd=_utc(_at(run)), environment=data["environment"],
                                lookbackSeconds=data.get("lookbackSeconds"), minCheckpoint=claim["minimum_checkpoint"])
        try:
            # A worker that stopped after issuing left the report in the run's series, so a retaken run reuses it.
            series = series_key(report_slice(self.store, request, self.default_environment, issuing=True))
            with self.store.direct_connect() as connection:
                earlier = connection.execute(
                    "SELECT id FROM issued_report WHERE series_key = %s AND issued_by = %s ORDER BY checkpoint DESC LIMIT 1",
                    (series, actor.subject)).fetchone()
            if earlier:
                report_id, stored = earlier["id"], None
            else:
                _, body, stored = issue(self.store, actor, request, self.default_environment)
                report_id = UUID(body["reportId"])
            self._record(state, run, claim, report_id, stored)
        except ProjectionPending:
            # Events received before the claim haven't reached the projection yet. A worker tries again shortly.
            self._release(state, run, {"lease_until": self.store.clock() + PENDING_AFTER})
            return 0
        except Exception as error:  # noqa: BLE001
            _LOG.exception("Scheduled run %s at %s failed", state.schedule_id, _utc(_at(run)))
            known = isinstance(error, ServiceError)
            self._release(state, run, {
                "status": "failed", "attempts": claim["attempts"] + 1, "lease_until": self.store.clock() + RETRY_AFTER,
                "error": Jsonb({"code": error.code if known else "internal_error",
                                "message": str(error) if known else "The run failed unexpectedly"})})
            return 0
        return 1

    def _record(self, state, run, claim, report_id, stored=None):
        """Check the policies, compare with the previous report, and store the run's results with its notifications,
        in one transaction."""
        data = state.current[0]
        with self.store.direct_connect() as connection, connection.cursor() as cursor:
            # A report is read back only when this worker didn't just store it: a long window's report is large.
            current = stored or cursor.execute("SELECT id, data, issued_by, issued_at FROM issued_report WHERE id = %s",
                                               (report_id,)).fetchone()
            # Each run keeps its report's findings, so the next compares with them without reading that report.
            previous = cursor.execute(
                """SELECT run_at, report_id, findings FROM schedule_run
                    WHERE schedule_id = %s AND status = 'issued' AND run_at < %s
                    ORDER BY run_at DESC LIMIT 1""",
                (state.schedule_id, _at(run)),
            ).fetchone()
            issued_at = self.store.clock()
            delay = (issued_at - claim["due_at"]).total_seconds()
            # A run issued more than another settle time after it fell due is late.
            late = delay > data["settleSeconds"]
            since = cursor.execute(
                """SELECT run_at, status, delay_seconds FROM schedule_run
                    WHERE schedule_id = %s AND run_at > %s AND run_at < %s AND (status IN ('missed', 'failed') OR late)
                    ORDER BY run_at""",
                (state.schedule_id, previous["run_at"] if previous else _at(0), _at(run)),
            ).fetchall()
            lateness = [{"runAt": _utc(row["run_at"]), "delaySeconds": row["delay_seconds"]} for row in since
                        if row["status"] == "issued"]
            if late:
                lateness.append({"runAt": _utc(_at(run)), "delaySeconds": delay})
            now = findings(current["data"])
            before = {_key(item): item for item in previous["findings"]} if previous else {}
            result = {
                "previousReportId": str(previous["report_id"]) if previous else None,
                "policies": [policy_result(cursor, policy_id, current["data"], current["issued_by"])
                             for policy_id in data["policies"]],
                "changes": _changes(current["data"], now, before),
                "missedRuns": [{"runAt": _utc(row["run_at"]), "status": row["status"]} for row in since
                               if row["status"] != "issued"],
                "lateRuns": lateness,
            }
            cursor.execute(
                """UPDATE schedule_run SET status = 'issued', report_id = %s, issued_at = %s, lease_until = NULL,
                          error = NULL, late = %s, delay_seconds = %s, result = %s, findings = %s
                    WHERE schedule_id = %s AND run_at = %s""",
                (report_id, issued_at, late, delay, Jsonb(result), Jsonb(list(now.values())), state.schedule_id,
                 _at(run)))
            if self.queue is not None:
                self.queue(cursor, state, _at(run), current, result)


def policy_result(cursor, policy_id, report, issued_by):
    """A policy's result against a scheduled report, at the policy's newest version. A policy that is no longer
    registered, or no longer applies, gives an error in its place."""
    versions = registered_policy(cursor, policy_id)
    if not versions:
        return {"policyId": policy_id, "error": {"code": "policy_not_found",
                                                 "message": "The policy or its version is not registered"}}
    try:
        return check_policy(cursor, versions[-1]["data"], report, versions[-1], issued_by)
    except ServiceError as error:
        return {"policyId": policy_id, "policyVersion": versions[-1]["data"]["policyVersion"],
                "error": {"code": error.code, "message": error.body()["message"]}}


# Changes between a schedule's consecutive reports

def _edge(row):
    return {key: row["edge"][key] for key in ("providerId", "consumerId", "dataset")}


def _agreement(reference):
    return {"agreementId": reference["agreementId"], "revisionId": reference["revisionId"]} if reference else None


def _key(finding):
    """A finding's subject, an edge or an agreement, with its code, as finding history keys it."""
    if "edge" in finding:
        edge = finding["edge"]
        return ("edge", edge["providerId"], edge["consumerId"], edge["dataset"]["namespace"], edge["dataset"]["name"],
                finding["code"])
    return ("agreement", finding["agreement"]["agreementId"], finding["code"])


def findings(report):
    """Each finding in a report by its key, with what a change compares: its reason and the agreement it falls under."""
    result = []
    for row in report["rows"]:
        edge = _edge(row)
        result.extend({"edge": edge, "code": detail["code"], "reason": detail["reason"],
                       "reasonCode": detail.get("reasonCode"), "agreement": _agreement(row["activeAgreement"]),
                       "findingId": detail.get("id")} for detail in row["findingDetails"])
    for item in report.get("agreementFindings", []):
        result.extend({"agreement": _agreement(item["agreement"]), "code": detail["code"], "reason": detail["reason"],
                       "reasonCode": detail.get("reasonCode"), "findingId": detail.get("id")}
                      for detail in item["findingDetails"])
    return {_key(item): item for item in result}


def _public(finding):
    return {key: value for key, value in finding.items() if value is not None}


def _order(item):
    finding = item.get("current") or item
    subject = finding.get("edge") or finding["agreement"]
    return _PRECEDENCE[finding["code"]], str(sorted(subject.items()))


def _listed(items):
    items = sorted(items, key=_order)
    return {"count": len(items), "items": items[:MAX_CHANGES]}


def compare(report, previous):
    """New, changed and withdrawn findings since the previous report. A finding changed when its reason or the
    agreement revision it falls under differs. Observations and receipts change with every window, so they don't
    count. Without a previous report, every finding is new."""
    return _changes(report, findings(report), findings(previous) if previous else {})


def _changes(report, now, before):
    """The changes from the findings `before` to the findings `now` of `report`."""
    edges = {("edge", *_edge(row)["dataset"].values(), row["edge"]["providerId"], row["edge"]["consumerId"])
             for row in report["rows"]}
    new = [_public(item) for key, item in now.items() if key not in before]
    changed = []
    for key, item in now.items():
        old = before.get(key)
        if old is None:
            continue
        compared = ("reason", "reasonCode", "agreement")
        if any(item.get(field) != old.get(field) for field in compared):
            changed.append({**_public(item), "previous": _public({field: old.get(field) for field in compared})})
    withdrawn = []
    for key, item in before.items():
        if key in now:
            continue
        entry = _public(item)
        if "edge" in item:
            dataset = item["edge"]["dataset"]
            entry["edgeInReport"] = ("edge", dataset["namespace"], dataset["name"], item["edge"]["providerId"],
                                     item["edge"]["consumerId"]) in edges
        withdrawn.append(entry)
    return {"new": _listed(new), "changed": _listed(changed), "withdrawn": _listed(withdrawn)}


# Reads

def _policy_summary(item):
    if "error" in item:
        return {key: item[key] for key in ("policyId", "policyVersion", "error") if key in item}
    return {"policyId": item["policy"]["policyId"], "policyVersion": item["policy"]["policyVersion"],
            "outcome": item["outcome"], "counts": item["counts"]}


# What a run's document reads, without the findings only the next run compares with.
_RUN_COLUMNS = """schedule_id, run_at, revision, due_at, status, recorded_at, attempts, issued_at, report_id, error,
                  lease_until, delay_seconds, late, result"""


def _run_document(row):
    result = row["result"] or {}
    document = {"scheduleId": row["schedule_id"], "runAt": _utc(row["run_at"]), "revision": row["revision"],
                "dueAt": _utc(row["due_at"]), "status": row["status"], "recordedAt": _utc(row["recorded_at"]),
                "attempts": row["attempts"]}
    if row["issued_at"] is not None:
        document["issuedAt"] = _utc(row["issued_at"])
    if row["report_id"] is not None:
        document["reportId"] = str(row["report_id"])
    if row["error"] is not None:
        document["error"] = row["error"]
    if row["status"] == "claimed":
        document["leaseUntil"] = _utc(row["lease_until"])
    if row["status"] == "issued":
        document.update(delaySeconds=row["delay_seconds"], late=row["late"])
    if result:
        document["previousReportId"] = result["previousReportId"]
        document["policies"] = [_policy_summary(item) for item in result["policies"]]
        document["changes"] = {kind: result["changes"][kind]["count"] for kind in ("new", "changed", "withdrawn")}
        document["missedRuns"] = len(result["missedRuns"])
        document["lateRuns"] = len(result["lateRuns"])
    return document


_RUN_PAGE = 100


def list_schedules(store):
    now = store.clock()
    with store.connect() as connection, connection.cursor() as cursor:
        states = load(cursor)
        last = {row["schedule_id"]: row for row in cursor.execute(
            f"""SELECT r.* FROM unnest(%s::text[]) AS s(id)
                  JOIN LATERAL (SELECT {_RUN_COLUMNS} FROM schedule_run WHERE schedule_id = s.id
                                 ORDER BY run_at DESC LIMIT 1) r ON true""",
            (sorted(states),))}
        # Missed, failed and late runs are few, and partial indexes hold each.
        counts = {row["schedule_id"]: row for row in cursor.execute(
            """SELECT s.id AS schedule_id,
                      (SELECT count(*) FROM schedule_run WHERE schedule_id = s.id AND status = 'missed') AS missed,
                      (SELECT count(*) FROM schedule_run WHERE schedule_id = s.id AND status = 'failed') AS failed,
                      (SELECT count(*) FROM schedule_run WHERE schedule_id = s.id AND late) AS late
                 FROM unnest(%s::text[]) AS s(id)""", (sorted(states),))}
    items = []
    for schedule_id in sorted(states):
        item = states[schedule_id].document(now)
        item["lastRun"] = _run_document(last[schedule_id]) if schedule_id in last else None
        item["runCounts"] = {key: counts[schedule_id][key] for key in ("missed", "failed", "late")}
        items.append(item)
    return {"items": items}


def list_runs(store, schedule_id, before=None):
    """A schedule's runs, newest first, a page at a time. The cursor is the run time the next page starts before."""
    with store.connect() as connection, connection.cursor() as cursor:
        if schedule_id not in load(cursor, schedule_id):
            raise ServiceError(404, "schedule_not_found", "The schedule is not registered")
        rows = cursor.execute(
            f"""SELECT {_RUN_COLUMNS} FROM schedule_run
                 WHERE schedule_id = %s AND (%s::timestamptz IS NULL OR run_at < %s)
                 ORDER BY run_at DESC LIMIT %s""",
            (schedule_id, before, before, _RUN_PAGE + 1)).fetchall()
    page = {"items": [_run_document(row) for row in rows[:_RUN_PAGE]]}
    if len(rows) > _RUN_PAGE:
        page["cursor"] = _utc(rows[_RUN_PAGE - 1]["run_at"])
    return page


def newest_report(cursor, schedule_id):
    """The schedule's newest issued report, and who issued it, for a policy check."""
    row = cursor.execute(
        """SELECT r.data, r.issued_by FROM schedule_run s JOIN issued_report r ON r.id = s.report_id
            WHERE s.schedule_id = %s AND s.status = 'issued' ORDER BY s.run_at DESC LIMIT 1""",
        (schedule_id,)).fetchone()
    if row is None:
        if schedule_id not in load(cursor, schedule_id):
            raise ServiceError(404, "schedule_not_found", "The schedule is not registered")
        raise ServiceError(404, "scheduled_report_not_found", "The schedule has issued no report yet")
    return row["data"], row["issued_by"]


def stored_results(cursor, report_id):
    """The policy results a scheduled run stored for its report, or None for a report no schedule issued."""
    row = cursor.execute(
        "SELECT schedule_id, run_at, result FROM schedule_run WHERE report_id = %s AND status = 'issued'",
        (report_id,)).fetchone()
    if row is None:
        return None
    return {"scheduleId": row["schedule_id"], "runAt": _utc(row["run_at"]), "policies": row["result"]["policies"]}


class Scheduler:
    """Each worker's scheduler thread, beside its projector."""

    def __init__(self, runner, poll_seconds=5):
        self.runner = runner
        self.poll_seconds = poll_seconds
        self.stopped = Event()
        self.thread = Thread(target=self._run, name="glineage-scheduler", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=30)

    def _run(self):
        while not self.stopped.is_set():
            try:
                self.runner.run_due()
            except Exception:  # noqa: BLE001
                _LOG.exception("The scheduler failed and will try again")
            self.stopped.wait(self.poll_seconds)
