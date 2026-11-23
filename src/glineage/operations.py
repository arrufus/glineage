"""Service readiness and operator-visible health from committed records."""

from importlib.metadata import version

from .aliases import load_aliases
from .coverage import load_coverage
from .models import Instant
from .query import _snapshot


def ready(store):
    with store.connect() as connection:
        row = connection.execute("SELECT generation FROM projection_checkpoint WHERE singleton").fetchone()
        return bool(row and row["generation"] > 0)


def status(store):
    now = Instant.parse(store.clock().isoformat())
    with _snapshot(store, None) as (cursor, checkpoint):
        head = cursor.execute("SELECT position FROM ledger_head WHERE singleton").fetchone()["position"]
        counts = cursor.execute("""
            SELECT count(*) FILTER (WHERE kind = 'run_event') AS accepted,
                   count(*) FILTER (WHERE kind = 'diagnostic') AS rejected
              FROM ledger_entry
        """).fetchone()
        scopes = load_coverage(cursor, checkpoint, now, load_aliases(cursor, checkpoint))
        generation = cursor.execute("SELECT generation FROM projection_checkpoint WHERE singleton").fetchone()["generation"]
    return {
        "service": "GLineage", "version": version("glineage"), "observedAt": now.isoformat(),
        "ledgerCheckpoint": head, "projectedCheckpoint": checkpoint, "projectionLag": head - checkpoint,
        "projectionGeneration": generation, "ingest": counts,
        "monitoring": [
            {"scopeId": scope.id, "sourceId": scope.source, "endpointId": scope.endpoint,
             "status": "live" if scope.active(now) else "silent" if scope.effective(now) else "inactive",
             "latestSignal": scope.latest_signal.isoformat() if scope.latest_signal else None}
            for scope in scopes.values()
        ],
    }
