"""Project the liveness signals that qualify for each monitoring scope.

A heartbeat or an in-scope accepted run update establishes liveness at receipt when it was received within the
scope's heartbeat interval after its event time. Reports read the latest qualifying signal received by T through
an index rather than scanning every event from the monitored source.
"""

from psycopg import sql

from .aliases import load_aliases
from .coverage import Scope, admitted_edges, load_scopes
from .models import Instant


def _instant(value):
    return Instant.parse(value.isoformat())


def _qualifies(scope, at, received):
    # The scope's end is applied when the signal is read, because operators can amend it later.
    return scope.start <= at and received.minus(scope.heartbeat) <= at <= received


def _known_edges(cursor, run_key, position, aliases):
    edges = set()
    for row in cursor.execute(
        """SELECT e.payload -> 'admission' AS admission
             FROM accepted_event a JOIN ledger_entry e USING (position)
            WHERE a.run_key = %s AND a.position < %s""",
        (run_key, position),
    ):
        edges.update(admitted_edges(row["admission"], aliases))
    return edges


def _event_rows(cursor, entry, scopes, aliases):
    admission = entry["data"]
    candidates = [scope for scope in scopes if scope.source == admission["sourceId"]]
    if not candidates:
        return
    at = Instant(entry["event_second"], entry["event_fraction"])
    received = _instant(entry["received_at"])
    # An update without datasets keeps the edges its run already reported.
    edges = set(admitted_edges(admission, aliases)) or _known_edges(cursor, entry["run_key"], entry["position"], aliases)
    for scope in candidates:
        if _qualifies(scope, at, received) and any(scope.matches(edge) for edge in edges):
            yield scope.id, entry["position"], False, received.second, received.fraction, at.second, at.fraction, entry["id"]


def _heartbeat_rows(entry, scopes):
    data = entry["data"] or {}
    scope = scopes.get(data.get("scopeId"))
    if data.get("kind") != "heartbeat" or scope is None or scope.source != data.get("sourceId"):
        return
    at = Instant.parse(data["observedAt"])
    received = _instant(entry["received_at"])
    if _qualifies(scope, at, received):
        yield scope.id, entry["position"], True, received.second, received.fraction, at.second, at.fraction, entry["id"]


def project_signals(cursor, entries, history, target, checkpoint):
    first = cursor.execute("SELECT min(position) AS position FROM coverage_scope").fetchone()["position"]
    if first is None:
        return
    aliases = load_aliases(cursor, checkpoint)
    rows = []
    scopes = None
    for entry in entries:
        position, kind = entry["position"], entry["kind"]
        if kind in ("set_alias", "register_scope", "close_scope"):
            scopes = None
        if kind == "register_scope":
            # A scope can start before its registration. Earlier updates from its source still count.
            scope = Scope.from_data(entry["data"], aliases)
            for earlier in history(position - 1):
                if earlier["kind"] == "run_event" and earlier["source_id"] == scope.source:
                    rows.extend(_event_rows(cursor, earlier, (scope,), aliases))
            continue
        if position < first or kind not in ("run_event", "coverage_command"):
            continue
        if scopes is None:
            scopes = load_scopes(cursor, position, aliases)
        if kind == "run_event":
            rows.extend(_event_rows(cursor, entry, scopes.values(), aliases))
        else:
            rows.extend(_heartbeat_rows(entry, scopes))
    cursor.executemany(
        sql.SQL("""
            INSERT INTO {} (scope_id, position, heartbeat, received_second, received_fraction,
                            signal_second, signal_fraction, receipt_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
        """).format(target),
        rows,
    )
