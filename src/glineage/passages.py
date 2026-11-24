"""Index the transit passages each run touches and find the runs a change can affect.

A passage is a dataset on a registered transit endpoint. Transit derivation links an upstream leg writing a
passage to a downstream leg reading it when the upstream delivery is no later than the downstream one, and
either falls within the transit window or carries the same delivery ID. The index records, per run and
passage, the run's event-time span and every delivery ID it mentions, so this relation can be over-approximated
without deriving other runs.
"""

from psycopg import sql

from .models import Instant, stable_key


_RUN_UPDATES = """
    SELECT a.run_key, e.position, e.payload -> 'event' AS event, e.payload -> 'admission' AS admission
      FROM accepted_event a JOIN ledger_entry e ON e.position = a.position
     WHERE a.position <= %(checkpoint)s AND (%(runs)s::text[] IS NULL OR a.run_key = ANY(%(runs)s))
    UNION ALL
    SELECT a.run_key, e.position, e.payload -> 'event', e.payload -> 'admission'
      FROM event_correction c JOIN accepted_event a ON a.position = c.original_position
      JOIN ledger_entry e ON e.position = c.position
     WHERE c.position <= %(checkpoint)s AND (%(runs)s::text[] IS NULL OR a.run_key = ANY(%(runs)s))
     ORDER BY 1, 2
"""
_COLUMNS = "run_key, passage_key, role, bridge, first_second, first_fraction, last_second, last_fraction, delivery_keys"


def has_transit(cursor):
    return cursor.execute("SELECT 1 FROM registry_endpoint WHERE data -> 'transit' = 'true'::jsonb LIMIT 1").fetchone() is not None


def index_transit_legs(cursor, checkpoint, resolve, runs, target):
    """Replace the index rows of `runs` (all runs when None) from every accepted and corrected update."""
    if runs is not None:
        cursor.execute(sql.SQL("DELETE FROM {} WHERE run_key = ANY(%s)").format(target), (list(runs),))
    if not has_transit(cursor):
        return
    selected = None if runs is None else list(runs)
    legs = {}
    # Withdrawn and superseded updates stay in the index: a superset keeps earlier states reachable.
    for row in cursor.execute(_RUN_UPDATES, {"checkpoint": checkpoint, "runs": selected}).fetchall():
        event, admission = row["event"], row["admission"]
        if not event or not admission:
            continue
        run = legs.setdefault(row["run_key"], {"times": [], "bridge": False, "passages": {}})
        run["times"].append(Instant.parse(event["eventTime"]))
        if resolve(admission["jobEndpoint"]).get("transit"):
            run["bridge"] = True
        endpoints = {(item["direction"], item["namespace"], item["name"]): item["endpoint"] for item in admission["datasets"]}
        for direction, container, role in (("inputs", "inputFacets", "in"), ("outputs", "outputFacets", "out")):
            for dataset in event.get(direction, []):
                original = endpoints.get((direction, dataset["namespace"], dataset["name"]))
                endpoint = resolve(original) if original else None
                if not endpoint or not endpoint.get("transit"):
                    continue
                passage = stable_key("passage", endpoint["endpointId"], dataset["namespace"], dataset["name"])
                keys = run["passages"].setdefault((passage, role), set())
                share = (dataset.get(container) or {}).get("glineage_share") or {}
                if isinstance(share.get("deliveryId"), str):
                    keys.add(stable_key("delivery", share["deliveryId"]))
    rows = []
    for run_key, run in legs.items():
        first, last = min(run["times"]), max(run["times"])
        for (passage, role), keys in sorted(run["passages"].items()):
            rows.append((run_key, passage, role, run["bridge"], first.second, first.fraction,
                         last.second, last.fraction, sorted(keys)))
    cursor.executemany(
        sql.SQL("INSERT INTO {} ({}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)").format(target, sql.SQL(_COLUMNS)),
        rows,
    )


def _legs_of(cursor, table, runs):
    if not runs:
        return []
    return cursor.execute(
        sql.SQL("SELECT {} FROM {} WHERE run_key = ANY(%s) ORDER BY run_key, passage_key, role").format(sql.SQL(_COLUMNS), table),
        (sorted(runs),),
    ).fetchall()


def _linked(cursor, table, leg, window):
    """Return legs on the same passage that transit correlation could pair with `leg`."""
    first = Instant(leg["first_second"], leg["first_fraction"])
    last = Instant(leg["last_second"], leg["last_fraction"])
    if leg["role"] == "out":
        # Downstream readers no earlier than this delivery, within the window or sharing a delivery ID.
        role, lower, upper, ordered = "in", first, last.minus(-window), ("last", first)
    else:
        # Upstream writers no later than this delivery, within the window or sharing a delivery ID.
        role, lower, upper, ordered = "out", first.minus(window), last, ("first", last)
    query = sql.SQL("""
        SELECT {columns} FROM {table}
         WHERE passage_key = %s AND role = %s AND (last_second, last_fraction) >= (%s, %s)
           AND (first_second, first_fraction) <= (%s, %s)
    """).format(columns=sql.SQL(_COLUMNS), table=table)
    found = {row["run_key"] + row["role"]: row for row in cursor.execute(
        query, (leg["passage_key"], role, lower.second, lower.fraction, upper.second, upper.fraction),
    )}
    if leg["delivery_keys"]:
        column, bound = ordered
        comparison = ">=" if column == "last" else "<="
        query = sql.SQL("""
            SELECT {columns} FROM {table}
             WHERE passage_key = %s AND role = %s AND delivery_keys && %s
               AND ({column}_second, {column}_fraction) {comparison} (%s, %s)
        """).format(columns=sql.SQL(_COLUMNS), table=table, column=sql.SQL(column), comparison=sql.SQL(comparison))
        for row in cursor.execute(query, (leg["passage_key"], role, leg["delivery_keys"], bound.second, bound.fraction)):
            found[row["run_key"] + row["role"]] = row
    return [found[key] for key in sorted(found)]


def transit_scope(cursor, table, runs, window):
    """Return (affected, inputs): the runs whose projection can change, and the runs needed to derive them."""
    affected = set(runs)
    own = _legs_of(cursor, table, affected)
    if not own:
        return affected, set(affected)

    # A changed delivery can alter every downstream movement through it, continuing across transit jobs.
    frontier = [leg for leg in own if leg["role"] == "out"]
    while frontier:
        leg = frontier.pop()
        for other in _linked(cursor, table, leg, window):
            if other["run_key"] not in affected:
                affected.add(other["run_key"])
                if other["bridge"]:
                    frontier.extend(item for item in _legs_of(cursor, table, {other["run_key"]}) if item["role"] == "out")
    # A changed reader can link or unlink an upstream delivery, which changes that run's handoff diagnostics.
    for leg in own:
        if leg["role"] == "in":
            affected.update(other["run_key"] for other in _linked(cursor, table, leg, window))

    # Deriving the affected runs needs their upstream chains and the readers of their deliveries.
    inputs = set(affected)
    legs = _legs_of(cursor, table, affected)
    frontier = [leg for leg in legs if leg["role"] == "in"]
    for leg in legs:
        if leg["role"] == "out":
            inputs.update(other["run_key"] for other in _linked(cursor, table, leg, window))
    expanded = set(affected)
    while frontier:
        leg = frontier.pop()
        for other in _linked(cursor, table, leg, window):
            inputs.add(other["run_key"])
            if other["bridge"] and other["run_key"] not in expanded:
                expanded.add(other["run_key"])
                frontier.extend(item for item in _legs_of(cursor, table, {other["run_key"]}) if item["role"] == "in")
    return affected, inputs
