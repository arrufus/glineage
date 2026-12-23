"""Materialize and rebuild consistent graph generations from committed ledger prefixes."""

from bisect import bisect_right
from datetime import datetime, timezone
from decimal import Decimal
from itertools import groupby
import json
import logging
from threading import Event, Lock, Thread

from psycopg import sql
from psycopg.types.json import Jsonb, set_json_loads

from .agreements import AGREEMENT_MODELS, contract_key
from .aliases import canonical, load_aliases
from .classification import CLASSIFICATION_MODELS
from .contract_registry import CONTRACT_MODELS
from .imports import IMPORT_MODELS
from .contracts import MAX_FRACTION_DIGITS
from .coverage_notices import project_notices
from .deliveries import Update, assemble
from .models import REGISTRY_MODELS, ServiceError, stable_key
from .passages import index_transit_legs, transit_scope
from .policies import POLICY_MODELS
from .schedules import SCHEDULE_MODELS
from .signals import project_signals
from .storage import _mapping_rule, _registered_endpoint
from .transit import derive, observations


_LOG = logging.getLogger(__name__)
_TABLES = ("graph_endpoint", "graph_observation", "projection_diagnostic", "projection_gap", "projection_coverage_notice",
           "projection_transit_leg", "projection_scope_signal", "projection_contract", "projection_contract_dataset")
# Classification commands change no projected record. Reports read them from the ledger at their checkpoint.
# An imported document changes no projected record. Its proposals are ordinary propose_agreement entries.
# Policies and schedules change no projected record either. Checks and the scheduler read them from the ledger.
_KINDS = (set(REGISTRY_MODELS) | set(AGREEMENT_MODELS) | set(CONTRACT_MODELS) | set(CLASSIFICATION_MODELS)
          | set(IMPORT_MODELS) | set(POLICY_MODELS) | set(SCHEDULE_MODELS) | {
    "run_event", "event_correction", "diagnostic", "coverage_gap", "coverage_command",
})
_FAILING_AFTER = 3
_EFFECTIVE_UPDATES = """
    SELECT a.run_key, e.position, e.received_at, e.payload, r.id, r.resource_id
      FROM accepted_event a
      LEFT JOIN LATERAL (
          SELECT position FROM event_correction c
           WHERE c.original_position = a.position AND c.position <= %s
           ORDER BY c.position DESC LIMIT 1
      ) latest ON true
      JOIN ledger_entry e ON e.position = coalesce(latest.position, a.position)
      JOIN receipt r ON r.position = e.position
     WHERE a.position <= %s AND (%s::text[] IS NULL OR a.run_key = ANY(%s))
       AND e.payload -> 'event' IS DISTINCT FROM 'null'::jsonb
     ORDER BY a.run_key, a.position
"""
_ENTRIES = """
    SELECT e.position, e.kind, e.received_at,
           CASE WHEN e.kind IN ('run_event', 'event_correction') THEN e.payload -> 'admission'
                WHEN e.kind IN ('register_endpoint', 'register_scope') THEN e.payload -> 'data'
                WHEN e.kind = 'coverage_command' THEN e.payload - 'command'
                WHEN e.kind = 'diagnostic' THEN e.payload -> 'coverageEvidence'
                WHEN e.kind = 'register_contract' THEN e.payload - 'command' END AS data,
           a.run_key, a.event_second, a.event_fraction, r.id,
           coalesce(e.payload #>> '{correction,sourceId}', r.source_id) AS source_id
      FROM ledger_entry e
      JOIN receipt r ON r.position = e.position
      LEFT JOIN event_correction c ON c.position = e.position
      LEFT JOIN accepted_event a ON a.position = coalesce(c.original_position, e.position)
"""


def _now():
    return datetime.now(timezone.utc)


def _iso(value):
    return value.isoformat().replace("+00:00", "Z") if value else None


class ProjectorHealth:
    """Record projector progress for readiness and operator status."""

    def __init__(self, enabled=True):
        self.enabled = enabled
        self._lock = Lock()
        self.failures = 0
        self.failing_since = None
        self.last_error = None
        self.last_success = None

    def succeeded(self):
        with self._lock:
            self.failures, self.failing_since, self.last_error = 0, None, None
            self.last_success = _now()

    def failed(self, error):
        with self._lock:
            self.failures += 1
            self.failing_since = self.failing_since or _now()
            self.last_error = type(error).__name__

    @property
    def failing(self):
        return self.enabled and self.failures >= _FAILING_AFTER

    def document(self):
        with self._lock:
            state = "disabled" if not self.enabled else "failing" if self.failures >= _FAILING_AFTER else "running"
            return {"state": state, "consecutiveFailures": self.failures, "lastError": self.last_error,
                    "failingSince": _iso(self.failing_since), "lastSuccess": _iso(self.last_success)}


def _table(name, staged):
    return sql.Identifier("replay_" + name if staged else name)


def _read_entries(cursor, after, through, limit=None):
    return cursor.execute(
        _ENTRIES + " WHERE e.position > %s AND (%s::bigint IS NULL OR e.position <= %s) ORDER BY e.position LIMIT %s",
        (after, through, through, limit),
    ).fetchall()


def _resolve_endpoints(cursor, checkpoint):
    aliases = load_aliases(cursor, checkpoint)
    targets = {target: _registered_endpoint(cursor, target)
               for target in {canonical(endpoint, aliases) for endpoint in aliases}}

    def resolve(endpoint):
        identity = endpoint["endpointId"]
        return targets[canonical(identity, aliases)] if identity in aliases else endpoint

    return resolve


class _Pass:
    """Lookups that hold for one projection pass, which would otherwise repeat for every run it derives.

    A job's mapping rule depends only on its namespace, name and mapping checkpoint. Endpoint resolution depends only
    on which aliases exist, and a pass that meets a new alias projects from scratch.
    """

    def __init__(self, cursor):
        self.cursor = cursor
        self.policies = {}
        self._alias_positions = [row["position"] for row in cursor.execute(
            "SELECT position FROM endpoint_alias ORDER BY position")]
        self._resolvers = {}

    def policy(self, namespace, name, checkpoint):
        key = namespace, name, checkpoint
        if key not in self.policies:
            rule = _mapping_rule(self.cursor, "job", *key)
            self.policies[key] = rule["data"] if rule else {}
        return self.policies[key]

    def resolver(self, checkpoint):
        aliases = bisect_right(self._alias_positions, checkpoint)
        if aliases not in self._resolvers:
            self._resolvers[aliases] = _resolve_endpoints(self.cursor, checkpoint)
        return self._resolvers[aliases]


def _store_contracts(cursor, entries, staged):
    """Project registrations from the parsed record each ledger entry holds. No adapter runs again."""
    contracts, datasets = [], []
    for entry in entries:
        data, parsed = entry["data"]["data"], entry["data"]["parsed"]
        key = contract_key(data["providerId"], data)
        contracts.append((key, data["providerId"], data["type"], data["id"], data["version"], data["mediaType"],
                          data["digest"], entry["position"], entry["id"], entry["received_at"], Jsonb(parsed)))
        datasets.extend((key, dataset["name"], identity.get("server"), identity["namespace"], identity["name"])
                        for dataset in parsed["datasets"] for identity in dataset["identities"])
    cursor.executemany(
        sql.SQL("INSERT INTO {} VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)").format(
            _table("projection_contract", staged)),
        contracts,
    )
    cursor.executemany(
        sql.SQL("INSERT INTO {} VALUES (%s, %s, %s, %s, %s)").format(_table("projection_contract_dataset", staged)),
        datasets,
    )


def _store_entries(cursor, entries, resolve, staged):
    endpoints, runs, gaps, contracts = {}, set(), [], []
    for entry in entries:
        kind, data = entry["kind"], entry["data"]
        if kind not in _KINDS:
            raise ValueError(f"Unknown ledger entry kind at position {entry['position']}")
        if entry["run_key"]:
            runs.add(entry["run_key"])
        if kind == "register_endpoint":
            resolved = resolve({**data, "registered": True})
            endpoints[resolved["endpointId"]] = resolved
        elif kind in ("run_event", "event_correction") and data:
            for original in (data["jobEndpoint"], *(item["endpoint"] for item in data["datasets"])):
                resolved = resolve(original)
                endpoints[resolved["endpointId"]] = resolved
        elif kind == "coverage_gap":
            gaps.append(entry["position"])
        elif kind == "register_contract":
            contracts.append(entry)

    cursor.executemany(
        sql.SQL("INSERT INTO {} (endpoint_id, environment, data) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING").format(
            _table("graph_endpoint", staged)
        ),
        [(identity, endpoint["environment"], Jsonb(endpoint)) for identity, endpoint in endpoints.items()],
    )
    if gaps:
        cursor.execute(
            sql.SQL("INSERT INTO {} SELECT e.position, e.payload FROM ledger_entry e WHERE e.position = ANY(%s)").format(
                _table("projection_gap", staged)
            ),
            (gaps,),
        )
    if contracts:
        _store_contracts(cursor, contracts, staged)
    return sorted(runs)


def _emitter(target):
    def emit(delivery, code, *datasets, **detail):
        data = delivery.diagnostic(code, *datasets, **detail)
        envs = sorted({delivery.job_endpoint["environment"], *(part.endpoint["environment"] for part in datasets)})
        run_key = delivery.update.run_key
        key = stable_key(run_key, json.dumps(data, sort_keys=True))
        target[key] = (key, run_key, envs, data)
    return emit


def _check_projectable(deliveries):
    """Materialize every value an observation or diagnostic carries, so failures stay within the run."""
    for delivery in deliveries:
        if len(delivery.update.at.fraction) > MAX_FRACTION_DIGITS:
            raise ValueError("Event time precision exceeds nanoseconds")
        for dataset in delivery.datasets.values():
            json.dumps(dataset.provenance())
            json.dumps(dataset.volume_measurement(delivery.cumulative_statistics))
            dataset.column_lineage  # noqa: B018 - parse each facet while a failure can still exclude only this run


def _failure(run_key, rows, resolve, error):
    admission = rows[0]["payload"]["admission"]
    job = admission["jobEndpoint"]
    environments = set()
    try:
        job = resolve(job)
        for row in rows:
            environments.update(resolve(item["endpoint"])["environment"] for item in row["payload"]["admission"]["datasets"])
    except (KeyError, TypeError):
        pass
    environments.add(job["environment"])
    data = {
        "code": "run_projection_failed", "sourceId": admission["sourceId"], "runId": admission["runId"],
        "jobEndpointId": job["endpointId"], "eventTime": rows[-1]["payload"]["event"]["eventTime"],
        "receipts": [str(row["id"]) for row in rows], "error": type(error).__name__,
        "reason": "The run's evidence exceeds a projection limit or cannot be assembled. Correct or withdraw it.",
    }
    key = stable_key(run_key, json.dumps(data, sort_keys=True))
    return key, run_key, sorted(item for item in environments if isinstance(item, str)), data


def _derive(cursor, checkpoint, resolve, window, runs, lookups):
    diagnostics = {}
    deliveries = []
    records = cursor.execute(_EFFECTIVE_UPDATES, (checkpoint, checkpoint, runs, runs)).fetchall()
    for run_key, group in groupby(records, key=lambda row: row["run_key"]):
        rows = list(group)
        job = rows[0]["payload"]["event"]["job"]
        policy = lookups.policy(job["namespace"], job["name"], int(rows[0]["payload"]["admission"]["mappingCheckpoint"]))
        local = {}
        try:
            # One run's evidence must never stop projection for every other source.
            assembled = assemble([Update.from_row(record) for record in rows], resolve, policy, _emitter(local))
            _check_projectable(assembled)
        except Exception as error:  # noqa: BLE001
            _LOG.info("Run %s is excluded from projection: %s", run_key, type(error).__name__)
            item = _failure(run_key, rows, resolve, error)
            diagnostics[item[0]] = item
            continue
        diagnostics.update(local)
        deliveries.extend(assembled)

    rows = list(observations(list(derive(deliveries, window, _emitter(diagnostics)))))
    return rows, list(diagnostics.values())


def _certain_keys(cursor, checkpoint, resolve, lookups):
    """The transit index's source for the delivery IDs each leg's current deliveries carry, keyed by
    (run_key, passage_key, role). It assembles each run as derivation does, so a run that can't be projected, or a
    batch run that hasn't completed, carries none."""
    def certain(runs):
        carried = {}
        records = cursor.execute(_EFFECTIVE_UPDATES, (checkpoint, checkpoint, runs, runs)).fetchall()
        for run_key, group in groupby(records, key=lambda row: row["run_key"]):
            rows = list(group)
            job = rows[0]["payload"]["event"]["job"]
            policy = lookups.policy(job["namespace"], job["name"], int(rows[0]["payload"]["admission"]["mappingCheckpoint"]))
            try:
                deliveries = assemble([Update.from_row(record) for record in rows], resolve, policy, lambda *_, **__: None)
                _check_projectable(deliveries)
            except Exception:  # noqa: BLE001 - derivation excludes the run, so it carries nothing
                continue
            for delivery in deliveries:
                for dataset in delivery.datasets.values():
                    if dataset.endpoint.get("transit") and isinstance(dataset.delivery_id, str):
                        role = "in" if dataset.direction == "inputs" else "out"
                        passage = stable_key("passage", dataset.endpoint["endpointId"], *dataset.identity)
                        carried.setdefault((run_key, passage, role), set()).add(stable_key("delivery", dataset.delivery_id))
        return carried
    return certain


def _materialize(cursor, checkpoint, resolve, window, lookups, runs=None, *, keep=None, staged=False):
    if runs == []:
        return
    rows, diagnostics = _derive(cursor, checkpoint, resolve, window, runs, lookups)
    if keep is not None:
        rows = [row for row in rows if row[0] in keep]
        diagnostics = [item for item in diagnostics if item[1] in keep]
    cursor.executemany(
        sql.SQL("""
            INSERT INTO {} (run_key, edge_key, delivery_key, provider_id, consumer_id, dataset_namespace,
                            dataset_name, event_second, event_fraction, strength, data)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """).format(_table("graph_observation", staged)),
        [(*row[:-1], Jsonb(row[-1])) for row in rows],
    )
    cursor.executemany(
        sql.SQL("INSERT INTO {} (diagnostic_key, run_key, environments, data) VALUES (%s, %s, %s, %s)").format(
            _table("projection_diagnostic", staged)
        ),
        [(*row[:-1], Jsonb(row[-1])) for row in diagnostics],
    )


def _stage(cursor, checkpoint, window, *, create):
    for name in _TABLES:
        if create:
            cursor.execute(sql.SQL("CREATE TEMP TABLE {} (LIKE {} INCLUDING ALL) ON COMMIT DROP").format(
                _table(name, True), _table(name, False)
            ))
        else:
            cursor.execute(sql.SQL("DELETE FROM {}").format(_table(name, True)))
    lookups = _Pass(cursor)
    resolve = lookups.resolver(checkpoint)
    entries = _read_entries(cursor, 0, checkpoint)
    _store_entries(cursor, entries, resolve, True)
    index_transit_legs(cursor, checkpoint, resolve, None, _table("projection_transit_leg", True),
                       _certain_keys(cursor, checkpoint, resolve, lookups))
    # Coverage notices query the staged index for every entry. A temporary table has no statistics until analyzed,
    # and without them PostgreSQL would scan the whole index for each query.
    cursor.execute(sql.SQL("ANALYZE {}").format(_table("projection_transit_leg", True)))
    _materialize(cursor, checkpoint, resolve, window, lookups, staged=True)
    _notices(cursor, entries, window, lookups, staged=True)
    project_signals(cursor, entries, lambda through: (entry for entry in entries if entry["position"] <= through),
                    _table("projection_scope_signal", True), checkpoint)


def _notices(cursor, entries, window, lookups, *, staged):
    legs = _table("projection_transit_leg", staged)
    scopes = {}

    def state(checkpoint, run_key):
        if run_key not in scopes:
            scopes[run_key] = transit_scope(cursor, legs, [run_key], window)
        affected, inputs = scopes[run_key]
        rows, diagnostics = _derive(cursor, checkpoint, lookups.resolver(checkpoint), window, sorted(inputs), lookups)
        return [row for row in rows if row[0] in affected], [item for item in diagnostics if item[1] in affected]

    def history(through):
        if staged:
            return (entry for entry in entries if entry["position"] <= through)
        return _read_entries(cursor, 0, through)

    project_notices(cursor, entries, state, history, _table("projection_coverage_notice", staged))


def _compare(cursor):
    for name in _TABLES:
        live, staged = _table(name, False), _table(name, True)
        changed = cursor.execute(sql.SQL("""
            (SELECT * FROM {live} EXCEPT ALL SELECT * FROM {staged})
            UNION ALL
            (SELECT * FROM {staged} EXCEPT ALL SELECT * FROM {live})
            LIMIT 1
        """).format(live=live, staged=staged)).fetchone()
        if changed is not None:
            return False
    return True


def _publish(cursor, checkpoint, window):
    # DELETE/INSERT preserves existing readers' MVCC snapshots, including their checkpoint.
    for name in reversed(_TABLES):
        cursor.execute(sql.SQL("DELETE FROM {}").format(_table(name, False)))
    for name in _TABLES:
        cursor.execute(sql.SQL("INSERT INTO {} SELECT * FROM {}").format(_table(name, False), _table(name, True)))
    return cursor.execute(
        """UPDATE projection_checkpoint
              SET position = %s, generation = generation + 1, transit_window_seconds = %s
            WHERE singleton RETURNING generation""",
        (checkpoint, window),
    ).fetchone()["generation"]


def _window(checkpoint, store):
    configured = checkpoint["transit_window_seconds"]
    if configured is not None and configured != store.transit_window:
        raise ServiceError(409, "transit_window_changed", "Configure the transit lookback already recorded for this database",
                           transitWindowSeconds=configured)
    return store.transit_window


def verify_projection_settings(store):
    with store.connect() as connection:
        checkpoint = connection.execute("SELECT transit_window_seconds FROM projection_checkpoint WHERE singleton").fetchone()
        _window(checkpoint, store)


def _projection_connection(store):
    # Normalized evidence can contain opaque numeric facets well beyond Python float precision. The JSON loader
    # is connection state, so projection never borrows a pooled request connection.
    connection = store.direct_connect()
    set_json_loads(lambda value: json.loads(value, parse_float=Decimal, parse_int=Decimal), connection)
    return connection


def rebuild_projection(store):
    with _projection_connection(store) as connection, connection.cursor() as cursor:
        baseline = cursor.execute("SELECT * FROM projection_checkpoint WHERE singleton").fetchone()
        window = _window(baseline, store)
        checkpoint = baseline["position"]
        _stage(cursor, checkpoint, window, create=True)
        active = cursor.execute("SELECT * FROM projection_checkpoint WHERE singleton FOR UPDATE").fetchone()
        _window(active, store)
        if active["position"] != checkpoint:
            checkpoint = active["position"]
            _stage(cursor, checkpoint, window, create=False)
        matches = _compare(cursor)
        generation = _publish(cursor, checkpoint, window)
        return {"checkpoint": checkpoint, "generation": generation, "matchesActive": matches}


def project_batch(store, batch_size=64):
    with _projection_connection(store) as connection, connection.cursor() as cursor:
        active = cursor.execute(
            "SELECT * FROM projection_checkpoint WHERE singleton FOR UPDATE SKIP LOCKED"
        ).fetchone()
        if not active:
            return 0
        window = _window(active, store)
        pending = _read_entries(cursor, active["position"], None, batch_size)
        checkpoint = pending[-1]["position"] if pending else active["position"]
        if not active["generation"] or any(entry["kind"] == "set_alias" for entry in pending):
            _stage(cursor, checkpoint, window, create=True)
            _publish(cursor, checkpoint, window)
            return len(pending)
        if not pending:
            return 0

        lookups = _Pass(cursor)
        resolve = lookups.resolver(checkpoint)
        dirty = _store_entries(cursor, pending, resolve, False)
        if dirty:
            legs = _table("projection_transit_leg", False)
            index_transit_legs(cursor, checkpoint, resolve, dirty, legs, _certain_keys(cursor, checkpoint, resolve, lookups))
            # Re-derive the batch's runs and only the runs their transit deliveries can reach.
            affected, inputs = transit_scope(cursor, legs, dirty, window)
            changed = sorted(affected)
            cursor.execute("DELETE FROM graph_observation WHERE run_key = ANY(%s)", (changed,))
            cursor.execute("DELETE FROM projection_diagnostic WHERE run_key = ANY(%s)", (changed,))
            _materialize(cursor, checkpoint, resolve, window, lookups, sorted(inputs), keep=affected)
        _notices(cursor, pending, window, lookups, staged=False)
        project_signals(cursor, pending, lambda through: _read_entries(cursor, 0, through),
                        _table("projection_scope_signal", False), checkpoint)
        cursor.execute("UPDATE projection_checkpoint SET position = %s WHERE singleton", (checkpoint,))
        return len(pending)


class Projector:
    def __init__(self, store, health=None, poll_seconds=0.15):
        self.store = store
        self.health = health or ProjectorHealth()
        self.poll_seconds = poll_seconds
        self.stopped = Event()
        self.thread = Thread(target=self._run, name="glineage-projector", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=10)

    def _run(self):
        while not self.stopped.is_set():
            try:
                progressed = project_batch(self.store)
            except Exception as error:  # noqa: BLE001
                _LOG.exception("Projection batch failed and will be retried")
                self.health.failed(error)
                self.stopped.wait(1)
                continue
            self.health.succeeded()
            if not progressed:
                self.stopped.wait(self.poll_seconds)
