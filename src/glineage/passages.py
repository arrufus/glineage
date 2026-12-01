"""Index the transit passages each run touches and find the runs a change can affect.

A passage is a dataset on a registered transit endpoint. Transit derivation pairs a downstream leg reading a passage
with an upstream leg writing it when the upstream delivery is no later than the downstream one, and either carries
the same delivery ID, or falls within the transit window while one of the two carries no ID. A writer with a
different ID within the window matters only to the reason a reader gives when nothing pairs with it.

The index records, per run and passage, the run's event-time span and every delivery ID it has mentioned, whether
any form it has ever had lacked an ID, the IDs its current deliveries certainly carry, and for a reader, whether it is
settled. So the runs a change can affect are found without deriving other runs. Linking by ID where both sides carry
one keeps that set small: without it, a hand-off would be derived with every other on its passage within the window.
"""

from decimal import Decimal

from psycopg import sql
from psycopg.types.range import Range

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
_INSERTED = ("run_key, passage_key, role, bridge, first_second, first_fraction, last_second, last_fraction, delivery_keys, "
             "unkeyed, certain_keys, span")
_COLUMNS = _INSERTED + ", settled"
# A reader is settled when each ID it has mentioned is certainly carried by an upstream delivery from another run, no
# later than the reader's first delivery. A settled reader pairs exactly, so a writer with a different ID within the
# window can't change its result.
_SETTLED = """
    NOT {reader}.unkeyed AND NOT EXISTS (
        SELECT 1 FROM unnest({reader}.delivery_keys) AS mentioned (key)
         WHERE NOT EXISTS (
            SELECT 1 FROM {table} certain
             WHERE certain.passage_key = {reader}.passage_key AND certain.role = 'out'
               AND certain.run_key <> {reader}.run_key AND certain.certain_keys @> ARRAY[mentioned.key]
               AND (certain.last_second, certain.last_fraction) <= ({reader}.first_second, {reader}.first_fraction)))
"""


def has_transit(cursor):
    return cursor.execute("SELECT 1 FROM registry_endpoint WHERE data -> 'transit' = 'true'::jsonb LIMIT 1").fetchone() is not None


def index_transit_legs(cursor, checkpoint, resolve, runs, target, certain):
    """Replace the index rows of `runs` (all runs when None) from every accepted and corrected update.

    `certain(run_keys)` gives the delivery IDs each leg's current deliveries carry, as the derivation assembles them,
    keyed by (run_key, passage_key, role).
    """
    if not has_transit(cursor):
        # Without a transit endpoint, no run has a leg to index or settle. This touches only the columns every
        # migration has, as upgrade tests project with this code on databases from before 0012.
        if runs is not None:
            cursor.execute(sql.SQL("DELETE FROM {} WHERE run_key = ANY(%s)").format(target), (list(runs),))
        return
    # IDs the replaced writers carried or now carry: the readers that mention one can become settled or unsettled.
    carried_keys = set()
    if runs is not None:
        removed = cursor.execute(
            sql.SQL("DELETE FROM {} WHERE run_key = ANY(%s) RETURNING role, certain_keys").format(target), (list(runs),)
        ).fetchall()
        carried_keys.update(key for row in removed if row["role"] == "out" for key in row["certain_keys"])
    carried_keys.update(_insert_legs(cursor, checkpoint, resolve, runs, target, certain))
    _settle(cursor, target, runs, carried_keys)


def _insert_legs(cursor, checkpoint, resolve, runs, target, certain):
    """Insert the index rows of `runs`, and return the IDs their writers certainly carry."""
    selected = None if runs is None else list(runs)
    legs = {}
    # Withdrawn and superseded updates stay in the index: a superset keeps earlier states reachable.
    for row in cursor.execute(_RUN_UPDATES, {"checkpoint": checkpoint, "runs": selected}).fetchall():
        event, admission = row["event"], row["admission"]
        if not event or not admission:
            continue
        run = legs.setdefault(row["run_key"], {"times": [], "bridge": False, "passages": {}, "unkeyed": set()})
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
                else:
                    # Any subset of a run's updates, which corrections can leave, may end on this form. So one form
                    # without an ID makes the leg link by window, in every state the run can reach.
                    run["unkeyed"].add((passage, role))
    carried = certain(sorted(legs)) if legs else {}
    rows = []
    for run_key, run in legs.items():
        first, last = min(run["times"]), max(run["times"])
        for (passage, role), keys in sorted(run["passages"].items()):
            rows.append((run_key, passage, role, run["bridge"], first.second, first.fraction, last.second,
                         last.fraction, sorted(keys), (passage, role) in run["unkeyed"],
                         sorted(carried.get((run_key, passage, role), ())), _span(first, last)))
    cursor.executemany(
        sql.SQL("INSERT INTO {} ({}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)").format(
            target, sql.SQL(_INSERTED)),
        rows,
    )
    return {key for row in rows if row[2] == "out" for key in row[10]}


def _settle(cursor, target, runs, carried_keys):
    """Record whether each reader that `runs` or `carried_keys` can affect is settled (all readers when `runs` is
    None)."""
    settled = sql.SQL(_SETTLED).format(reader=sql.Identifier("reader"), table=target)
    if runs is None:
        cursor.execute(sql.SQL("UPDATE {} AS reader SET settled = {} WHERE role = 'in'").format(target, settled))
        return
    cursor.execute(
        sql.SQL("""UPDATE {} AS reader SET settled = {}
                    WHERE role = 'in' AND (run_key = ANY(%s) OR delivery_keys && %s::text[])""").format(target, settled),
        (list(runs), sorted(carried_keys)),
    )


def _number(instant):
    return Decimal(instant.second) + Decimal("0." + instant.fraction)


def _span(first, last):
    """An event-time span as a closed numeric range, ordered as instants are."""
    return Range(_number(first), _number(last), "[]")


def _legs_of(cursor, table, runs):
    if not runs:
        return []
    return cursor.execute(
        sql.SQL("SELECT {} FROM {} WHERE run_key = ANY(%s) ORDER BY run_key, passage_key, role").format(sql.SQL(_COLUMNS), table),
        (sorted(runs),),
    ).fetchall()


def _linked(cursor, table, leg, window, reason=True):
    """Return legs on the same passage that transit correlation could pair with `leg`, and with `reason`, also those
    whose reason a writer can change.

    Legs that share a delivery ID link at any distance in time. Within the transit window, a leg also links where
    either side carries no ID. With `reason`, a reader that isn't settled also links with every writer in its window,
    because a writer with another ID then decides the reason it gives. A writer's own result depends only on the
    readers that can pair with it.

    The two ways to link are two queries, so each reads its own index: a disjunction of them would scan the passage.
    The role and the window's condition are literals, so the planner can prove a partial index's predicate.
    """
    first = Instant(leg["first_second"], leg["first_fraction"])
    last = Instant(leg["last_second"], leg["last_fraction"])
    if leg["role"] == "out":
        # Downstream readers no earlier than this delivery.
        other, span = "in", _span(first, last.minus(-window))
        keyed = sql.SQL("(last_second, last_fraction) >= (%(second)s, %(fraction)s)")
        bound = {"second": first.second, "fraction": first.fraction}
        if leg["unkeyed"]:
            wide = sql.SQL("TRUE")
        elif reason:
            wide = sql.SQL("NOT settled")  # A reader without an ID is never settled.
        else:
            wide = sql.SQL("unkeyed")
    else:
        # Upstream writers no later than this delivery.
        other, span = "out", _span(first.minus(window), last)
        keyed = sql.SQL("(first_second, first_fraction) <= (%(second)s, %(fraction)s)")
        bound = {"second": last.second, "fraction": last.fraction}
        wide = sql.SQL("TRUE" if leg["unkeyed"] or (reason and not leg["settled"]) else "unkeyed")
    found = {}
    if leg["delivery_keys"]:
        query = sql.SQL("""SELECT {columns} FROM {table}
                            WHERE passage_key = %(passage)s AND role = {role} AND delivery_keys && %(keys)s::text[]
                              AND {keyed}""").format(columns=sql.SQL(_COLUMNS), table=table, role=sql.Literal(other),
                                                     keyed=keyed)
        for row in cursor.execute(query, {"passage": leg["passage_key"], "keys": leg["delivery_keys"], **bound}):
            found[row["run_key"]] = row
    query = sql.SQL("""SELECT {columns} FROM {table}
                        WHERE passage_key = %(passage)s AND role = {role} AND span && %(span)s AND {wide}""").format(
        columns=sql.SQL(_COLUMNS), table=table, role=sql.Literal(other), wide=wide)
    for row in cursor.execute(query, {"passage": leg["passage_key"], "span": span}):
        found[row["run_key"]] = row
    return [found[run_key] for run_key in sorted(found)]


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
    # A reader whose result can change can link or unlink an upstream delivery, which changes that run's handoff
    # diagnostics. That holds for a reader a change reaches downstream, as much as for a changed one: a withdrawn
    # delivery can leave the reader pairing with an earlier writer instead.
    for leg in _legs_of(cursor, table, affected):
        if leg["role"] == "in":
            affected.update(other["run_key"] for other in _linked(cursor, table, leg, window, reason=False))

    # Deriving the affected runs needs their upstream chains and the readers of their deliveries.
    inputs = set(affected)
    legs = _legs_of(cursor, table, affected)
    frontier = [leg for leg in legs if leg["role"] == "in"]
    for leg in legs:
        if leg["role"] == "out":
            for reader in _linked(cursor, table, leg, window, reason=False):
                inputs.add(reader["run_key"])
                # Whether that reader pairs with this delivery depends on its other upstream deliveries too.
                if reader["run_key"] not in affected:
                    inputs.update(other["run_key"] for other in _linked(cursor, table, reader, window, reason=False))
    expanded = set(affected)
    while frontier:
        leg = frontier.pop()
        for other in _linked(cursor, table, leg, window):
            inputs.add(other["run_key"])
            if other["bridge"] and other["run_key"] not in expanded:
                expanded.add(other["run_key"])
                frontier.extend(item for item in _legs_of(cursor, table, {other["run_key"]}) if item["role"] == "in")
    return affected, inputs
