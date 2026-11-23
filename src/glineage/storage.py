"""Durable admission, registry commands and evidence receipts."""

from datetime import datetime, timezone
from math import isfinite
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import agreements
from .aliases import validate_alias
from .auth import Actor
from .coverage import Interval, Scope
from .models import Instant, ServiceError, provisional_endpoint, selector_matches, stable_key


def utc_now():
    return datetime.now(timezone.utc)


def receipt_body(row):
    body = {
        "receiptId": str(row["id"]),
        "checkpoint": row["position"],
        "receivedAt": row["received_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    if row["resource_id"] is not None:
        body["resourceId"] = row["resource_id"]
    if row.get("revision_id") is not None:
        body["revisionId"] = row["revision_id"]
    return body


def _head(cursor):
    return cursor.execute("SELECT position FROM ledger_head WHERE singleton FOR UPDATE").fetchone()["position"]


def _append(cursor, actor, received_at, kind, payload, *, raw=None, resource_id=None, revision_id=None, error=None):
    position = cursor.execute(
        "UPDATE ledger_head SET position = position + 1 WHERE singleton RETURNING position"
    ).fetchone()["position"]
    receipt_id = uuid4()
    cursor.execute(
        "INSERT INTO ledger_entry (position, kind, received_at, payload) VALUES (%s, %s, %s, %s::jsonb)",
        (position, kind, received_at, payload),
    )
    cursor.execute(
        """
        INSERT INTO receipt (id, position, subject, source_id, status_code, code, message, error_path, resource_id, revision_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            receipt_id, position, actor.subject, actor.source_id, error.status if error else 201,
            error.code if error else None, str(error) if error else None,
            error.detail.get("path") if error else None, resource_id, revision_id,
        ),
    )
    if raw is not None:
        cursor.execute("INSERT INTO raw_submission (receipt_id, body) VALUES (%s, %s)", (receipt_id, raw))
    return receipt_body({"id": receipt_id, "position": position, "received_at": received_at,
                         "resource_id": resource_id, "revision_id": revision_id})


def _diagnostic(cursor, actor, received_at, error, raw, job=None, *, scoped_evidence=None):
    document = {"sourceId": actor.source_id, **error.body()}
    if job is not None:
        document["job"] = job
    if scoped_evidence is not None:
        document["coverageEvidence"] = scoped_evidence
    receipt = _append(cursor, actor, received_at, "diagnostic", Jsonb(document), raw=raw, error=error)
    return error.status, {**error.body(), "receiptId": receipt["receiptId"], "checkpoint": receipt["checkpoint"]}


def _registered_endpoint(cursor, endpoint_id, checkpoint=None):
    if checkpoint is not None and not cursor.execute(
        """SELECT 1 FROM ledger_entry WHERE kind = 'register_endpoint' AND position <= %s
              AND payload #>> '{data,endpointId}' = %s LIMIT 1""", (checkpoint, endpoint_id),
    ).fetchone():
        return None
    row = cursor.execute("SELECT data FROM registry_endpoint WHERE endpoint_id = %s", (endpoint_id,)).fetchone()
    return {**row["data"], "registered": True} if row else None


def _mapping_rule(cursor, kind, namespace, name, checkpoint):
    rows = cursor.execute(
        """
        SELECT DISTINCT ON (m.rule_key) m.name, m.endpoint_id, e.payload -> 'data' AS data
          FROM registry_mapping m JOIN ledger_entry e USING (position)
         WHERE m.entity_kind = %s AND m.namespace = %s AND m.position <= %s
         ORDER BY m.rule_key, m.position DESC
        """,
        (kind, namespace, checkpoint),
    ).fetchall()
    matches = [row for row in rows if selector_matches(row["name"], name)]
    return max(matches, key=lambda row: (not row["name"].endswith("*"), len(row["name"])), default=None)


def _resolve_entity(cursor, kind, entity, checkpoint, environment, delegated, *,
                    anchor=None, counterpart=None, authority_checkpoint=None):
    namespace, name = entity["namespace"], entity["name"]
    rule = _mapping_rule(cursor, kind, namespace, name, checkpoint) if anchor is None else None
    endpoint = anchor or (_registered_endpoint(cursor, rule["endpoint_id"]) if rule else None)
    claim = (entity.get("facets") or {}).get("glineage_endpoint")
    claimed_id = claim["endpointId"] if claim else counterpart
    if claimed_id is None:
        return endpoint or provisional_endpoint(kind, environment, namespace, name)

    if (counterpart and counterpart != claimed_id) or (endpoint and claimed_id != endpoint["endpointId"]):
        raise ServiceError(403, "endpoint_claim_conflict", "Endpoint assertion conflicts with the mapped or anchored identity")
    if endpoint is None:
        if claimed_id not in delegated:
            raise ServiceError(403, "endpoint_claim_unscoped", "The source lacks delegation for the endpoint assertion")
        endpoint = _registered_endpoint(cursor, claimed_id, authority_checkpoint)
    if endpoint is None or not endpoint["registered"]:
        raise ServiceError(403, "endpoint_claim_unregistered", "The asserted endpoint must be registered")

    for key in ("endpointType", "environment", "direction", "counterparty"):
        if claim and key in claim and claim[key] != endpoint.get(key):
            raise ServiceError(403, "endpoint_claim_conflict", "Endpoint assertion conflicts with registry attributes")
    return endpoint


def _anchor_datasets(cursor, run_key, datasets):
    cursor.executemany(
        "INSERT INTO dataset_identity (run_key, dataset_key, endpoint) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        [(run_key, stable_key(item["namespace"], item["name"]), Jsonb(item["endpoint"])) for item in datasets],
    )


def _prior_command(cursor, command_id, raw):
    previous = cursor.execute(
        """
        SELECT r.*, e.received_at, e.payload -> 'command' = %s::jsonb AS same
          FROM registry_command c JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
         WHERE c.command_id = %s
        """,
        (raw, command_id),
    ).fetchone()
    if previous and not previous["same"]:
        raise ServiceError(409, "command_conflict", "Command ID was already used with a different payload")
    return previous


def _record_command(cursor, command_id, receipt):
    cursor.execute("INSERT INTO registry_command (command_id, position) VALUES (%s, %s)",
                   (command_id, receipt["checkpoint"]))


class Store:
    def __init__(self, dsn: str, clock=utc_now, *, transit_window=86_400,
                 heartbeat_seconds=86_400, cadence_tolerance=0.2, volume_tolerance=0, low_coverage_threshold=0.8):
        if not 0 < transit_window <= 2**63 - 1:
            raise ValueError("Transit lookback must be a positive number of seconds")
        self.dsn = dsn
        self.clock = clock
        self.transit_window = transit_window
        if (heartbeat_seconds <= 0 or volume_tolerance < 0 or not isfinite(cadence_tolerance)
                or cadence_tolerance < 0 or not 0 <= low_coverage_threshold <= 1):
            raise ValueError("Invalid coverage or reconciliation defaults")
        self.report_settings = {"heartbeatSeconds": heartbeat_seconds, "cadenceTolerance": cadence_tolerance,
                                "volumeTolerance": volume_tolerance, "lowCoverageThreshold": low_coverage_threshold}

    def connect(self):
        connection = psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)
        connection.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
        return connection

    def register(self, actor: Actor, command: dict, data: dict, original_json: str):
        received_at = self.clock()
        kind = command["kind"]
        is_agreement = kind in agreements.AGREEMENT_MODELS
        with self.connect() as connection, connection.cursor() as cursor:
            checkpoint = _head(cursor)
            if is_agreement:
                revisions, parties = agreements.authorize_command(cursor, checkpoint, actor, kind, data)
            previous = _prior_command(cursor, command["commandId"], original_json)
            if previous:
                return 200, receipt_body(previous)

            revision_id = None
            if is_agreement:
                resource_id = data["providerId"] if kind == "supersede_contract_version" else data["agreementId"]
                revision_id = data.get("revisionId")
            elif kind == "register_endpoint":
                resource_id = data["endpointId"]
                existing = _registered_endpoint(cursor, resource_id)
                if existing is not None and existing != {**data, "registered": True}:
                    raise ServiceError(409, "endpoint_conflict", "Endpoint ID is already registered with different attributes")
                cursor.execute(
                    "INSERT INTO registry_endpoint (endpoint_id, data) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (resource_id, Jsonb(data)),
                )
            elif kind == "register_source":
                resource_id = data["sourceId"]
                for endpoint_id in [*data["jobEndpointIds"], *data["delegatedEndpointIds"]]:
                    if _registered_endpoint(cursor, endpoint_id) is None:
                        raise ServiceError(422, "unknown_endpoint", "Source scope refers to an unknown endpoint")
                cursor.execute(
                    """
                    INSERT INTO registry_source (source_id, data) VALUES (%s, %s)
                    ON CONFLICT (source_id) DO UPDATE SET data = EXCLUDED.data
                    """,
                    (resource_id, Jsonb(data)),
                )
            elif kind == "register_scope":
                resource_id = data["scopeId"]
                if cursor.execute("SELECT 1 FROM coverage_scope WHERE scope_id = %s", (resource_id,)).fetchone():
                    raise ServiceError(409, "scope_exists", "The monitoring scope ID is already registered")
                if not cursor.execute("SELECT 1 FROM registry_source WHERE source_id = %s", (data["sourceId"],)).fetchone():
                    raise ServiceError(422, "unknown_source", "The monitoring scope refers to an unregistered source")
                for endpoint_id in (data["endpointId"], *data.get("counterpartyEndpointIds", [])):
                    if _registered_endpoint(cursor, endpoint_id) is None:
                        raise ServiceError(422, "unknown_endpoint", "The monitoring scope refers to an unregistered endpoint")
                data = {**data, "heartbeatSeconds": data.get("heartbeatSeconds", self.report_settings["heartbeatSeconds"])}
            elif kind == "set_alias":
                source, resource_id = data["fromEndpointId"], data["toEndpointId"]
                known = _registered_endpoint(cursor, source) or cursor.execute(
                    """SELECT 1 FROM dataset_identity WHERE endpoint ->> 'endpointId' = %s
                       UNION ALL SELECT 1 FROM run_identity WHERE job_endpoint ->> 'endpointId' = %s LIMIT 1""",
                    (source, source),
                ).fetchone()
                if not known or _registered_endpoint(cursor, resource_id) is None:
                    raise ServiceError(422, "unknown_endpoint", "An alias requires a known source and a registered target")
                aliases = validate_alias(cursor, checkpoint, source, resource_id)
                agreements.validate_alias_agreements(cursor, checkpoint, aliases)
            else:
                resource_id = data["endpointId"]
                if _registered_endpoint(cursor, resource_id) is None:
                    raise ServiceError(422, "unknown_endpoint", "Mapping refers to an unknown endpoint")

            document = cursor.execute(
                "SELECT jsonb_build_object('command', %s::jsonb, 'data', %s::jsonb, 'authorizedParties', %s::jsonb)::text AS document",
                (original_json, Jsonb(data), Jsonb(parties if is_agreement else [])),
            ).fetchone()["document"]
            receipt = _append(cursor, actor, received_at, kind, document, resource_id=resource_id, revision_id=revision_id)
            if is_agreement:
                agreements.persist_command(cursor, checkpoint, receipt, actor, parties, kind, data, revisions)
            _record_command(cursor, command["commandId"], receipt)
            if kind == "register_scope":
                cursor.execute(
                    "INSERT INTO coverage_scope (scope_id, source_id, position, data) VALUES (%s, %s, %s, %s)",
                    (resource_id, data["sourceId"], receipt["checkpoint"], Jsonb(data)),
                )
            if kind == "set_alias":
                cursor.execute("INSERT INTO endpoint_alias (from_id, to_id, position) VALUES (%s, %s, %s)",
                               (source, resource_id, receipt["checkpoint"]))
            if kind == "register_mapping":
                rule = (data["entityKind"], data["namespace"], data["name"])
                cursor.execute(
                    """
                    INSERT INTO registry_mapping (rule_key, entity_kind, namespace, name, endpoint_id, position)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (stable_key(*rule), *rule, resource_id, receipt["checkpoint"]),
                )
            return 201, receipt

    def record_coverage(self, actor, data, raw):
        received_at = self.clock()
        now = Instant.parse(received_at.isoformat())
        scope_id = data["scopeId"]
        kind = data["kind"]
        with self.connect() as connection, connection.cursor() as cursor:
            _head(cursor)
            row = cursor.execute("SELECT data FROM coverage_scope WHERE scope_id = %s AND source_id = %s",
                                 (scope_id, actor.source_id)).fetchone()
            if row is None:
                raise ServiceError(403, "scope_forbidden", "The source is not authorized for this monitoring scope")
            previous = _prior_command(cursor, data["commandId"], raw)
            if previous:
                return 200, receipt_body(previous)

            scope = Scope.from_data(row["data"], {})
            data = {**data, "sourceId": actor.source_id, "subject": actor.subject}
            if kind == "heartbeat":
                data.setdefault("observedAt", now.isoformat())
                at = Instant.parse(data["observedAt"])
                if at > now or not scope.effective(at):
                    raise ServiceError(422, "heartbeat_out_of_bounds", "Heartbeat time must fall within the scope and receipt time")
            interval = Interval.parse(data["interval"]) if "interval" in data else None
            if interval:
                if interval.end > now:
                    raise ServiceError(422, "coverage_future", "A coverage interval may not extend past its receipt time")
                if not interval.intersection(Interval(scope.start, scope.end or now)):
                    raise ServiceError(422, "coverage_out_of_scope", "The interval does not overlap the scope's effective period")
            if target := data.get("supersedesReceiptId"):
                self._check_coverage_target(cursor, scope, kind, target, interval)
            document = cursor.execute("SELECT (%s::jsonb || jsonb_build_object('command', %s::jsonb))::text AS data",
                                      (Jsonb(data), raw)).fetchone()["data"]
            receipt = _append(cursor, actor, received_at, "coverage_command", document, resource_id=scope_id)
            _record_command(cursor, data["commandId"], receipt)
            return 201, receipt

    @staticmethod
    def _check_coverage_target(cursor, scope, kind, target, interval):
        prior = cursor.execute(
            """SELECT e.position, e.kind, CASE WHEN e.kind IN ('coverage_command', 'coverage_gap') THEN e.payload END AS payload
                 FROM receipt r JOIN ledger_entry e USING (position) WHERE r.id = %s""", (UUID(target),),
        ).fetchone()
        if not prior:
            raise ServiceError(404, "coverage_evidence_not_found", "Coverage evidence was not found")
        data = prior["payload"] or {}
        same_scope = data.get("scopeId") == scope.id and data.get("sourceId") == scope.source
        if kind == "checkpoint":
            eligible = same_scope and data.get("kind") == "checkpoint"
        else:
            eligible = same_scope and (prior["kind"] == "coverage_gap" or data.get("kind") == "gap")
            if eligible and interval:
                eligible = bool(interval.intersection(Interval.parse(data["interval"])))
            elif not eligible:
                notices = cursor.execute("SELECT data FROM projection_coverage_notice WHERE position = %s AND scope_id = %s",
                                         (prior["position"], scope.id)).fetchall()
                eligible = any(interval is None or interval.contains(Instant.parse(row["data"]["eventTime"])) for row in notices)
                if not eligible and prior["kind"] in ("diagnostic", "run_event", "event_correction"):
                    projected = cursor.execute("SELECT position FROM projection_checkpoint WHERE singleton").fetchone()
                    if projected["position"] < prior["position"]:
                        raise ServiceError(409, "coverage_evidence_pending", "Wait for projection to process this evidence",
                                           minCheckpoint=prior["position"])
        if not eligible:
            raise ServiceError(404, "coverage_evidence_not_found", "Coverage evidence was not found for this scope and command")
        replaced = cursor.execute(
            """SELECT 1 FROM ledger_entry
                WHERE kind = 'coverage_command' AND payload ->> 'scopeId' = %s
                  AND payload ->> 'supersedesReceiptId' = %s
                  AND (payload ->> 'kind' = 'checkpoint' OR NOT (payload ? 'interval')) LIMIT 1""",
            (scope.id, target),
        ).fetchone()
        if replaced:
            raise ServiceError(409, "coverage_already_resolved", "This coverage evidence has already been replaced or repaired")

    def reject(self, actor: Actor, error: ServiceError, raw: bytes | None, event=None):
        received_at = self.clock()
        with self.connect() as connection, connection.cursor() as cursor:
            checkpoint = _head(cursor)
            evidence = self._rejected_event_evidence(cursor, actor, event, checkpoint)
            return _diagnostic(cursor, actor, received_at, error, raw, scoped_evidence=evidence)

    def _rejected_event_evidence(self, cursor, actor, event, checkpoint):
        if not isinstance(event, dict):
            return None
        # Establish scope from a recoverable run envelope and original identity assertions.
        # General JSON and job-scope failures cannot assert a coverage problem.
        try:
            at = Instant.parse(event["eventTime"]).isoformat()
            kind = event["eventType"]
            if kind not in ("START", "RUNNING", "OTHER", "COMPLETE", "FAIL", "ABORT"):
                return None
            job = event["job"]
            run_id = str(UUID(event["run"]["runId"]))
            key = stable_key(actor.source_id, job["namespace"], job["name"], run_id)
            candidate = {"job": self._identity_claims(job, "job")}
            for direction in ("inputs", "outputs"):
                candidate[direction] = [self._identity_claims(dataset, direction) for dataset in event.get(direction, [])]
            with cursor.connection.transaction():
                _, _, endpoint, datasets = self._admit(cursor, actor.source_id, candidate, key, checkpoint)
        except (AttributeError, KeyError, OverflowError, OSError, TypeError, ValueError, psycopg.DataError, ServiceError):
            return None
        return {
            "eventTime": at, "runKey": key, "admission": {"sourceId": actor.source_id, "jobEndpoint": endpoint, "datasets": datasets},
        }

    @staticmethod
    def _identity_claims(item, direction):
        namespace, name = item["namespace"], item["name"]
        if not all(isinstance(value, str) and "\x00" not in value for value in (namespace, name)):
            raise ValueError("Identity requires valid strings")
        result = {"namespace": namespace, "name": name}
        facets = item.get("facets") or {}
        if endpoint := facets.get("glineage_endpoint"):
            if not isinstance(endpoint["endpointId"], str):
                raise ValueError("Endpoint identity requires an ID")
            result["facets"] = {"glineage_endpoint": endpoint}
        if direction != "job":
            container = "inputFacets" if direction == "inputs" else "outputFacets"
            share = (item.get(container) or {}).get("glineage_share") or {}
            if "counterpartEndpointId" in share:
                counterpart = share["counterpartEndpointId"]
                if not isinstance(counterpart, str) or not counterpart:
                    raise ValueError("Counterparty identity requires an ID")
                result[container] = {"glineage_share": {"counterpartEndpointId": counterpart}}
        return result

    def ingest(self, actor: Actor, event: dict, raw: bytes):
        received_at = self.clock()
        try:
            instant = Instant.parse(event["eventTime"])
            run_id = str(UUID(event["run"]["runId"]))
        except (ValueError, OverflowError):
            return self.reject(actor, ServiceError(400, "malformed_event", "Event timestamp or run ID is invalid"), raw)
        namespace, name = event["job"]["namespace"], event["job"]["name"]
        job = {"namespace": namespace, "name": name}
        run_key = stable_key(actor.source_id, namespace, name, run_id)
        event_type = event["eventType"]
        event_key = stable_key(run_key, event_type, str(instant.second), instant.fraction)

        with self.connect() as connection, connection.cursor() as cursor:
            checkpoint = _head(cursor)
            try:
                with connection.transaction():
                    normalized = cursor.execute(
                        "SELECT jsonb_set(%s::jsonb, '{eventTime}', to_jsonb(%s::text))::text AS event",
                        (raw.decode("utf-8"), instant.isoformat()),
                    ).fetchone()["event"]
            except (psycopg.DataError, psycopg.errors.ProgramLimitExceeded):
                error = ServiceError(400, "malformed_event", "Event contains values outside the storage format")
                evidence = self._rejected_event_evidence(cursor, actor, event, checkpoint)
                return _diagnostic(cursor, actor, received_at, error, raw, scoped_evidence=evidence)

            try:
                mapping_checkpoint, source_environment, job_endpoint, datasets = self._admit(
                    cursor, actor.source_id, event, run_key, checkpoint
                )
            except ServiceError as error:
                return _diagnostic(cursor, actor, received_at, error, raw, job)

            previous = cursor.execute(
                """
                SELECT r.*, e.received_at, e.payload -> 'event' = %s::jsonb AS same
                  FROM (
                        SELECT position FROM accepted_event WHERE event_key = %s
                        UNION ALL
                        SELECT position FROM event_correction WHERE event_key = %s
                  ) matched JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
                 ORDER BY same DESC, r.position LIMIT 1
                """,
                (normalized, event_key, event_key),
            ).fetchone()
            if previous:
                if previous["same"]:
                    return 200, receipt_body(previous)
                error = ServiceError(409, "event_conflict", "A different payload was accepted for this run update")
                return _diagnostic(cursor, actor, received_at, error, raw, job, scoped_evidence={
                    "eventTime": instant.isoformat(), "runKey": run_key,
                    "admission": {"sourceId": actor.source_id, "jobEndpoint": job_endpoint, "datasets": datasets},
                })

            admission = {
                "sourceId": actor.source_id,
                "runId": run_id,
                "jobEndpoint": job_endpoint,
                "mappingCheckpoint": mapping_checkpoint,
                "sourceEnvironment": source_environment,
                "datasets": datasets,
            }
            document = cursor.execute(
                "SELECT jsonb_build_object('event', %s::jsonb, 'admission', %s::jsonb)::text AS document",
                (normalized, Jsonb(admission)),
            ).fetchone()["document"]
            receipt = _append(cursor, actor, received_at, "run_event", document, raw=raw)
            cursor.execute(
                """
                INSERT INTO run_identity (run_key, mapping_checkpoint, source_environment, job_endpoint)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                """,
                (run_key, mapping_checkpoint, source_environment, Jsonb(job_endpoint)),
            )
            _anchor_datasets(cursor, run_key, datasets)
            cursor.execute(
                """
                INSERT INTO accepted_event (event_key, run_key, event_type, event_second, event_fraction, position)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (event_key, run_key, event_type, instant.second, instant.fraction, receipt["checkpoint"]),
            )
            return 201, receipt

    def correct(self, actor, command, raw):
        received_at = self.clock()
        replacement = command.get("replacement")
        try:
            target_id = UUID(command["supersedesReceiptId"])
            instant = Instant.parse(replacement["eventTime"]) if replacement else None
            run_id = str(UUID(replacement["run"]["runId"])) if replacement else None
        except (ValueError, OverflowError) as error:
            raise ServiceError(422, "invalid_request", "Correction contains an invalid receipt, timestamp or run ID") from error

        with self.connect() as connection, connection.cursor() as cursor:
            checkpoint = _head(cursor)
            previous = _prior_command(cursor, command["commandId"], raw)
            if previous:
                return 200, receipt_body(previous)
            target = cursor.execute(
                """
                SELECT r.position, a.run_key, a.position AS original_position, original.id AS original_id,
                       original.source_id, e.payload -> 'admission' AS original_admission, c.event_key AS correction_key
                  FROM receipt r LEFT JOIN event_correction c ON c.position = r.position
                  JOIN accepted_event a ON a.position = coalesce(c.original_position, r.position)
                  JOIN receipt original ON original.position = a.position JOIN ledger_entry e ON e.position = a.position
                 WHERE r.id = %s
                """,
                (target_id,),
            ).fetchone()
            if not target:
                raise ServiceError(404, "evidence_not_found", "Correction target is not accepted run evidence")
            stale = cursor.execute("SELECT 1 FROM event_correction WHERE superseded_position = %s",
                                   (target["position"],)).fetchone()
            if stale or (target["position"] != target["original_position"] and target["correction_key"] is None):
                raise ServiceError(409, "stale_evidence", "Correction must reference the current accepted event or replacement")

            previous_admission = target["original_admission"]
            source_id, run_key = target["source_id"], target["run_key"]
            admission, event_key = None, None
            if replacement is not None:
                job = replacement["job"]
                if stable_key(source_id, job["namespace"], job["name"], run_id) != run_key:
                    raise ServiceError(403, "correction_run_mismatch", "Replacement must retain the original logical run")
                mapping, environment, endpoint, datasets = self._admit(
                    cursor, source_id, replacement, run_key, checkpoint, original_position=target["original_position"],
                )
                admission = {**previous_admission, "mappingCheckpoint": mapping, "sourceEnvironment": environment,
                             "jobEndpoint": endpoint, "datasets": datasets}
                event_key = stable_key(run_key, replacement["eventType"], str(instant.second), instant.fraction)
                collision = cursor.execute(
                    """
                    SELECT 1 FROM accepted_event WHERE event_key = %s AND position <> %s
                    UNION ALL
                    SELECT 1 FROM event_correction WHERE event_key = %s AND original_position <> %s
                    LIMIT 1
                    """,
                    (event_key, target["original_position"], event_key, target["original_position"]),
                ).fetchone()
                if collision:
                    raise ServiceError(409, "event_conflict", "Replacement would collide with another run update")

            correction = {"action": command["action"], "reason": command["reason"], "subject": actor.subject,
                          "sourceId": source_id, "supersedesReceiptId": str(target_id),
                          "originalReceiptId": str(target["original_id"])}
            # Use PostgreSQL's JSONB parser for the normalized replacement to preserve exact numbers.
            document = cursor.execute(
                """
                SELECT jsonb_build_object('command', body, 'correction', %s::jsonb, 'admission', %s::jsonb,
                    'event', jsonb_set(body -> 'replacement', '{eventTime}', to_jsonb(%s::text)))::text AS document
                  FROM (SELECT %s::jsonb AS body) command
                """,
                (Jsonb(correction), Jsonb(admission), instant.isoformat() if instant else None, raw),
            ).fetchone()["document"]
            receipt = _append(cursor, actor, received_at, "event_correction", document)
            cursor.execute(
                "INSERT INTO event_correction VALUES (%s, %s, %s, %s)",
                (receipt["checkpoint"], target["original_position"], target["position"], event_key),
            )
            if admission is not None:
                _anchor_datasets(cursor, run_key, admission["datasets"])
            _record_command(cursor, command["commandId"], receipt)
            return 201, receipt

    def reduce_raw(self, before):
        with self.connect() as connection:
            result = connection.execute(
                """DELETE FROM raw_submission raw USING receipt r, ledger_entry e
                    WHERE raw.receipt_id = r.id AND e.position = r.position AND e.received_at < %s""",
                (before,),
            )
            return {"removed": result.rowcount}

    @staticmethod
    def _admit(cursor, source_id, event, run_key, checkpoint, *, original_position=None):
        if original_position is None:
            source = cursor.execute("SELECT data FROM registry_source WHERE source_id = %s", (source_id,)).fetchone()
        else:
            source = cursor.execute(
                """SELECT payload -> 'data' AS data FROM ledger_entry WHERE kind = 'register_source'
                     AND payload #>> '{data,sourceId}' = %s AND position < %s ORDER BY position DESC LIMIT 1""",
                (source_id, original_position),
            ).fetchone()
        if source is None:
            raise ServiceError(403, "source_unregistered", "The producer has no registered source binding")
        scopes = source["data"]
        run = cursor.execute("SELECT * FROM run_identity WHERE run_key = %s", (run_key,)).fetchone()
        mapping_checkpoint = run["mapping_checkpoint"] if run else checkpoint
        source_environment = run["source_environment"] if run else scopes["environment"]
        job = event["job"]
        job_endpoint = _resolve_entity(
            cursor, "job", job, mapping_checkpoint, source_environment,
            set(scopes["jobEndpointIds"]) | set(scopes["delegatedEndpointIds"]),
            anchor=run["job_endpoint"] if run else None,
        )
        job_authorized = job_endpoint["endpointId"] in scopes["jobEndpointIds"] or any(
            scope["namespace"] == job["namespace"] and selector_matches(scope["name"], job["name"])
            for scope in scopes["jobScopes"]
        )
        if not job_authorized:
            raise ServiceError(403, "job_out_of_scope", "The job is outside the producer's registered scope")

        frozen = {
            row["dataset_key"]: row["endpoint"]
            for row in cursor.execute(
                "SELECT dataset_key, endpoint FROM dataset_identity WHERE run_key = %s", (run_key,)
            ).fetchall()
        }
        anchors = dict(frozen)
        if original_position is not None:
            anchors = {
                stable_key(row["namespace"], row["name"]): row["endpoint"]
                for row in cursor.execute(
                    """SELECT d ->> 'namespace' AS namespace, d ->> 'name' AS name, d -> 'endpoint' AS endpoint
                         FROM (
                             SELECT a.position, a.run_key FROM accepted_event a
                             UNION ALL
                             SELECT c.position, a.run_key FROM event_correction c
                               JOIN accepted_event a ON a.position = c.original_position
                         ) a JOIN ledger_entry e USING (position)
                         CROSS JOIN LATERAL jsonb_array_elements(e.payload #> '{admission,datasets}') d
                        WHERE a.run_key = %s AND a.position <= %s""",
                    (run_key, original_position),
                )
            }
        datasets = []
        for direction, container in (("inputs", "inputFacets"), ("outputs", "outputFacets")):
            for dataset in event.get(direction, []):
                namespace, name = dataset["namespace"], dataset["name"]
                dataset_key = stable_key(namespace, name)
                share = (dataset.get(container) or {}).get("glineage_share", {})
                endpoint = _resolve_entity(
                    cursor, "dataset", dataset, mapping_checkpoint, source_environment,
                    scopes["delegatedEndpointIds"], anchor=anchors.get(dataset_key),
                    counterpart=share.get("counterpartEndpointId"),
                    authority_checkpoint=original_position,
                )
                if dataset_key in frozen and endpoint != frozen[dataset_key]:
                    raise ServiceError(403, "endpoint_claim_conflict", "Replacement conflicts with an anchored dataset")
                anchors[dataset_key] = endpoint
                datasets.append({"direction": direction, "namespace": namespace, "name": name, "endpoint": endpoint})
        return mapping_checkpoint, source_environment, job_endpoint, datasets
