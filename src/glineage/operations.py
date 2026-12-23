"""Service readiness and operator-visible health from committed records."""

from importlib.metadata import version

from .aliases import load_aliases
from .coverage import load_coverage
from .models import Instant
from .query import _snapshot


def ready(store, health=None):
    """Return None when ready, or the reason the service cannot yet serve consistent reads."""
    with store.connect() as connection:
        row = connection.execute("SELECT generation FROM projection_checkpoint WHERE singleton").fetchone()
    if not (row and row["generation"] > 0):
        return {"status": "starting"}
    if health is not None and health.failing:
        projector = health.document()
        return {"status": "projection_failing", "lastError": projector["lastError"], "failingSince": projector["failingSince"]}
    return None


def status(store, health=None):
    now = Instant.parse(store.clock().isoformat())
    with _snapshot(store, None) as (cursor, checkpoint):
        head = cursor.execute(
            "SELECT position, accepted_events, rejected_submissions FROM ledger_head WHERE singleton"
        ).fetchone()
        scopes = load_coverage(cursor, checkpoint, now, load_aliases(cursor, checkpoint))
        generation = cursor.execute("SELECT generation FROM projection_checkpoint WHERE singleton").fetchone()["generation"]
        # A late_delivery invalidation names the checkpoint it contradicts: the monitor attested before every
        # eligible delivery had a durable receipt.
        invalidations = {}
        for row in cursor.execute(
            """SELECT scope_id, data ->> 'code' AS code, count(*) AS total FROM projection_coverage_notice
                WHERE position <= %s GROUP BY scope_id, data ->> 'code' ORDER BY scope_id, code""", (checkpoint,),
        ):
            invalidations.setdefault(row["scope_id"], {})[row["code"]] = row["total"]
    result = {
        "service": "GLineage", "version": version("glineage"), "observedAt": now.isoformat(),
        "ledgerCheckpoint": head["position"], "projectedCheckpoint": checkpoint,
        "projectionLag": head["position"] - checkpoint, "projectionGeneration": generation,
        "ingest": {"accepted": head["accepted_events"], "rejected": head["rejected_submissions"]},
        "monitoring": [
            {"scopeId": scope.id, "sourceId": scope.source, "endpointId": scope.endpoint, "level": scope.level,
             "status": "live" if scope.active(now) else "silent" if scope.effective(now) else "inactive",
             "latestSignal": scope.latest_signal.isoformat() if scope.latest_signal else None,
             "invalidations": invalidations.get(scope.id, {})}
            for scope in scopes.values()
        ],
    }
    if health is not None:
        result["projector"] = health.document()
    return result
