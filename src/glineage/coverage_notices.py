"""Derive scoped invalidations from the same ordered inputs used for graph replay."""

from collections import defaultdict

from psycopg import sql
from psycopg.types.json import Jsonb

from .aliases import canonical, load_aliases
from .coverage import Interval, Scope, admitted_edges, edge_document, edge_key, load_scopes
from .models import Instant, stable_key


def _observed(rows):
    return {(*row[:3], row[-1]["eventTime"]): row[-1] for row in rows if row[-2] == "confirmed"}


def _active_assertions(cursor, position):
    rows = cursor.execute(
        """
        SELECT e.payload, r.id FROM ledger_entry e JOIN receipt r USING (position)
         WHERE e.kind = 'coverage_command' AND e.payload ->> 'kind' = 'checkpoint' AND e.position < %s
         ORDER BY e.position
        """, (position,),
    ).fetchall()
    superseded = {row["payload"].get("supersedesReceiptId") for row in rows}
    result = defaultdict(list)
    for row in rows:
        if str(row["id"]) not in superseded:
            result[row["payload"]["scopeId"]].append((Interval.parse(row["payload"]["interval"]), str(row["id"])))
    return result


def _movement_sources(observation):
    return {observation["sourceId"], *(path["legs"][0]["sourceId"] for path in observation.get("transitPaths", []))}


def _diagnostic_edges(cursor, entry, aliases):
    evidence = entry["data"]
    admission = evidence["admission"]
    edges = set(admitted_edges(admission, aliases))
    if not edges:
        for row in cursor.execute(
            """
            SELECT e.payload -> 'admission' AS admission
              FROM accepted_event a JOIN ledger_entry e USING (position)
             WHERE a.run_key = %s AND a.position < %s
            """, (evidence["runKey"], entry["position"]),
        ):
            edges.update(admitted_edges(row["admission"], aliases))
    return edges


def _conflict_edges(diagnostic):
    job = diagnostic["jobEndpointId"]
    for item in diagnostic["datasets"]:
        endpoint = item["endpointId"]
        if endpoint != job:
            provider, consumer = (endpoint, job) if item["direction"] == "inputs" else (job, endpoint)
            yield provider, consumer, item["dataset"]["namespace"], item["dataset"]["name"]


def _conflict_signature(diagnostic):
    return tuple(diagnostic["terminalReceipts"]), frozenset(_conflict_edges(diagnostic))


def _entry_notices(cursor, entry, scopes, aliases, graph_at, transit, *, consider_late=True):
    position = entry["position"]
    diagnostic = entry["kind"] == "diagnostic" and entry["data"]
    if not (entry["run_key"] or diagnostic):
        return []
    pending = {}

    def emit(sources, edge, instant, code, evidence, *, assertions=None):
        provider, consumer, namespace, name = edge
        edge = canonical(provider, aliases), canonical(consumer, aliases), namespace, name
        for scope in scopes:
            if scope.source not in sources or not scope.effective(instant) or not scope.matches(edge):
                continue
            related = []
            if assertions is not None:
                related = [receipt for interval, receipt in assertions.get(scope.id, []) if interval.contains(instant)]
                if not related:
                    continue
            key = stable_key(scope.id, code, *edge, instant.isoformat())
            pending[key] = (position, scope.id, key, Jsonb({
                "kind": "invalidation", "scopeId": scope.id, "sourceId": scope.source, "edge": edge_document(edge),
                "eventTime": instant.isoformat(), "code": code,
                "evidenceReceipts": list(dict.fromkeys([str(entry["id"]), *evidence])), "checkpointReceipts": related,
            }))

    if diagnostic:
        for edge in sorted(_diagnostic_edges(cursor, entry, aliases)):
            emit({entry["data"]["admission"]["sourceId"]}, edge, Instant.parse(entry["data"]["eventTime"]),
                 "in_scope_rejection", [])
        return list(pending.values())

    runs = None if transit is not None and transit <= position else [entry["run_key"]]
    before, diagnostics_before = graph_at(position - 1, runs)
    after, diagnostics_after = graph_at(position, runs)
    earlier_conflicts = {_conflict_signature(data) for _, _, _, data in diagnostics_before
                         if data["code"] == "terminal_conflict"}
    conflicts = [data for _, run_key, _, data in diagnostics_after
                 if run_key == entry["run_key"] and data["code"] == "terminal_conflict"
                 and _conflict_signature(data) not in earlier_conflicts]
    old, current = _observed(before), _observed(after)
    for data in conflicts:
        for edge in _conflict_edges(data):
            for time in data["terminalTimes"]:
                emit({data["sourceId"]}, edge, Instant.parse(time), "run_conflict", data["terminalReceipts"])
        for key in sorted(old.keys() - current.keys()):
            observation = old[key]
            if observation["sourceId"] == data["sourceId"] and observation["runId"] == data["runId"]:
                emit(_movement_sources(observation), edge_key(observation["edge"]), Instant.parse(observation["eventTime"]),
                     "run_conflict", data["terminalReceipts"])

    if consider_late and current.keys() - old.keys():
        assertions = _active_assertions(cursor, position)
        for key in sorted(current.keys() - old.keys()):
            observation = current[key]
            emit(_movement_sources(observation), edge_key(observation["edge"]), Instant.parse(observation["eventTime"]),
                 "late_delivery", observation["receipts"], assertions=assertions)
    return list(pending.values())


def project_notices(cursor, entries, graph_at, history, target):
    first = cursor.execute("SELECT min(position) AS position FROM coverage_scope").fetchone()["position"]
    if first is None:
        return
    # A change upstream of a transit job can introduce a delivery on a different run.
    transit = cursor.execute(
        """SELECT min(position) AS position FROM ledger_entry
            WHERE kind = 'register_endpoint' AND payload #> '{data,transit}' = 'true'::jsonb"""
    ).fetchone()["position"]
    rows = []
    aliases = None
    scopes = None
    for entry in entries:
        position, kind = entry["position"], entry["kind"]
        if position < first:
            continue
        if kind in ("set_alias", "register_scope"):
            scopes = None
        if kind == "register_scope":
            aliases = load_aliases(cursor, position)
            new = Scope.from_data(entry["data"], aliases)
            # A scope may be registered for an earlier effective period. Preserve known losses
            # for that source even though it could not yet have submitted a checkpoint.
            for earlier in history(position - 1):
                if earlier["source_id"] == new.source:
                    rows.extend(_entry_notices(cursor, earlier, (new,), aliases, graph_at, transit, consider_late=False))
        if not (entry["run_key"] or kind == "diagnostic" and entry["data"]):
            continue
        if scopes is None:
            aliases = load_aliases(cursor, position)
            scopes = load_scopes(cursor, position, aliases).values()
        rows.extend(_entry_notices(cursor, entry, scopes, aliases, graph_at, transit))
    cursor.executemany(sql.SQL("INSERT INTO {} (position, scope_id, notice_key, data) VALUES (%s, %s, %s, %s)").format(target), rows)
