"""Durable admission, registry commands and evidence receipts."""

from datetime import datetime, timezone
import json
from math import isfinite
from uuid import UUID, uuid4

import psycopg
from psycopg import DataError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import agreements, classification, imports
from .aliases import validate_alias
from .auth import Actor
from .coverage import Interval, Scope, scope_rows
from .evidence import canonical_digest, encode_json, retained_event
from .models import MAX_CHECKPOINT, Instant, ServiceError, provisional_endpoint, selector_matches, stable_key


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
    # Ingest counters change with the position, under the same head lock.
    position = cursor.execute(
        """UPDATE ledger_head SET position = position + 1,
                  accepted_events = accepted_events + (%s = 'run_event')::int,
                  rejected_submissions = rejected_submissions + (%s = 'diagnostic')::int
            WHERE singleton RETURNING position""",
        (kind, kind),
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
    return most_specific_rule(rows, name)


def most_specific_rule(rules, name):
    """The rule that resolves a name: an exact selector first, then the longest prefix. Discovery uses it too."""
    matches = [rule for rule in rules if selector_matches(rule["name"], name)]
    return max(matches, key=lambda rule: (not rule["name"].endswith("*"), len(rule["name"])), default=None)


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


def _prior_command(cursor, command_id, raw, digest=None):
    # Corrections keep a digest because their stored command omits facets the rules do not read.
    previous = cursor.execute(
        """
        SELECT r.*, e.received_at,
               coalesce(e.payload ->> 'commandDigest' = %s, e.payload -> 'command' = %s::jsonb) AS same
          FROM registry_command c JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
         WHERE c.command_id = %s
        """,
        (digest, raw, command_id),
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
        self.pool = None
        self.transit_window = transit_window
        if (heartbeat_seconds <= 0 or volume_tolerance < 0 or not isfinite(cadence_tolerance)
                or cadence_tolerance < 0 or not 0 <= low_coverage_threshold <= 1):
            raise ValueError("Invalid coverage or reconciliation defaults")
        self.report_settings = {"heartbeatSeconds": heartbeat_seconds, "cadenceTolerance": cadence_tolerance,
                                "volumeTolerance": volume_tolerance, "lowCoverageThreshold": low_coverage_threshold}

    def open_pool(self, size):
        """Reuse connections for request handling. Projection and issuance locks use dedicated connections."""
        from psycopg_pool import ConnectionPool

        def configure(connection):
            connection.isolation_level = psycopg.IsolationLevel.READ_COMMITTED

        self.pool = ConnectionPool(
            self.dsn, min_size=1, max_size=size, timeout=10, open=False, name="glineage",
            kwargs={"row_factory": dict_row, "connect_timeout": 5}, configure=configure,
            check=ConnectionPool.check_connection,
        )
        self.pool.open(wait=True, timeout=15)

    def close_pool(self):
        if self.pool is not None:
            self.pool.close()
            self.pool = None

    def connect(self):
        return self.pool.connection() if self.pool is not None else self.direct_connect()

    def direct_connect(self):
        connection = psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)
        connection.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
        return connection

    def _import(self, cursor, checkpoint, received_at, actor, command, data, original_json, parsed):
        """Append an imported document and its proposals together, under the ledger lock. A document keeps its
        identity's first digest, and a repeat returns the receipts the first import returned."""
        key = imports.import_key(parsed)
        existing = cursor.execute("SELECT digest, result FROM imported_document WHERE import_key = %s", (key,)).fetchone()
        if existing is not None:
            if existing["digest"] != data["digest"]:
                raise ServiceError(409, "import_conflict", "A different document was already imported under this identity",
                                   path="/data/document", registeredDigest=existing["digest"])
            return 200, existing["result"]
        proposals, listed = imports.plan(cursor, checkpoint, actor, data, parsed, received_at)
        parties = sorted({party for _, authorized, _ in proposals for party in authorized})
        document = cursor.execute(
            """SELECT jsonb_build_object('command', %s::jsonb, 'data', %s::jsonb, 'authorizedParties', %s::jsonb,
                                         'parsed', %s::jsonb)::text AS document""",
            (original_json, Jsonb(data), Jsonb(parties), Jsonb(parsed)),
        ).fetchone()["document"]
        identity = parsed["identity"]
        receipt = _append(cursor, actor, received_at, "import_agreements", document, resource_id=identity["id"],
                          revision_id=identity.get("version"))
        _record_command(cursor, command["commandId"], receipt)
        proposed = []
        for proposal, authorized, revisions in proposals:
            proposal = {**proposal, "origin": {**proposal["origin"], "importReceiptId": receipt["receiptId"]}}
            entry = json.dumps({"importReceiptId": receipt["receiptId"], "data": proposal, "authorizedParties": authorized})
            item = _append(cursor, actor, received_at, "propose_agreement", entry, resource_id=proposal["agreementId"],
                           revision_id=proposal["revisionId"])
            agreements.persist_command(cursor, checkpoint, item, actor, authorized, "propose_agreement", proposal, revisions)
            proposed.append({"item": proposal["origin"]["item"], **item})
        result = {**receipt, "proposals": proposed, "notProposed": listed}
        cursor.execute(
            """INSERT INTO imported_document (import_key, format, identity, digest, position, result)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (key, parsed["format"], Jsonb(identity), data["digest"], receipt["checkpoint"], Jsonb(result)),
        )
        return 201, result

    def register(self, actor: Actor, command: dict, data: dict, original_json: str, parsed: dict | None = None):
        """Apply a registry command. A contract registration arrives with its digest and parsed record prepared."""
        with self.connect() as connection, connection.cursor() as cursor:
            return self._register(cursor, actor, command, data, original_json, parsed)

    def check(self, actor: Actor, items, capture):
        """Run prepared commands through the registry, in order, in one transaction that is then rolled back.

        Each command is checked as if the ones before it were accepted, and the first refusal ends the check. An item
        whose preparation was refused carries its error instead. `capture` reads, inside the transaction, what an
        accepted command's effect needs, since a command checked after another may concern state only the
        transaction holds.
        Returns the ledger head the check started from and one (status, result, captured) or error for each item.
        """
        results = []
        with self.connect() as connection:
            try:
                with connection.cursor() as cursor:
                    checkpoint = _head(cursor)
                    for item in items:
                        if "error" in item:
                            results.append(item["error"])
                            break
                        try:
                            status, result = self._register(cursor, actor, item["command"], item["data"],
                                                            item["original_json"], item["parsed"])
                            # A command already recorded changes nothing, so it has no effect to read.
                            captured = (capture(cursor, item["command"]["kind"], item["data"], result)
                                        if status == 201 else None)
                        except ServiceError as error:
                            results.append(error)
                            break
                        except DataError:
                            results.append(ServiceError(422, "invalid_request",
                                                        "Command contains values outside the storage format"))
                            break
                        results.append((status, result, captured))
            finally:
                # A refusal leaves the transaction to roll back with the commands accepted before it.
                connection.rollback()
        return checkpoint, results

    def _register(self, cursor, actor, command, data, original_json, parsed):
        kind = command["kind"]
        is_agreement = kind in agreements.AGREEMENT_MODELS
        is_contract = kind == "register_contract"
        is_party_command = is_agreement or is_contract
        checkpoint = _head(cursor)
        # Receipt times are taken under the ledger lock, so they never run backwards against positions.
        received_at = self.clock()
        if is_party_command:
            revisions, parties = agreements.authorize_command(cursor, checkpoint, actor, kind, data)
        previous = _prior_command(cursor, command["commandId"], original_json)
        if previous:
            if kind == "import_agreements":
                return 200, cursor.execute("SELECT result FROM imported_document WHERE position = %s",
                                           (previous["position"],)).fetchone()["result"]
            return 200, receipt_body(previous)
        if kind == "import_agreements":
            return self._import(cursor, checkpoint, received_at, actor, command, data, original_json, parsed)

        revision_id = None
        if is_agreement:
            resource_id = data["providerId"] if kind == "supersede_contract_version" else data["agreementId"]
            revision_id = data.get("revisionId")
            if kind == "propose_agreement" and "origin" in data:
                # Drafting reads reports and the projection, whose modules import this one.
                from .drafts import registry_draft

                # The registry's own draft, kept with the proposal, shows what the evidence gave.
                drafted = registry_draft(cursor, checkpoint, data["origin"], self.report_settings)
                data = {**data, "origin": {**data["origin"], "draft": drafted}}
        elif is_contract:
            resource_id, revision_id = data["id"], data["version"]
            registered = cursor.execute(
                """SELECT c.digest, r.*, e.received_at
                     FROM contract_document c JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
                    WHERE c.contract_key = %s""",
                (agreements.contract_key(data["providerId"], data),),
            ).fetchone()
            if registered is not None:
                # A version keeps its first document. The same document under a new command ID is a retry.
                if registered["digest"] != data["digest"]:
                    raise ServiceError(409, "contract_version_conflict",
                                       "This contract version is already registered with a different document",
                                       path="/data/document", registeredDigest=registered["digest"])
                return 200, receipt_body(registered)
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
        elif kind == "close_scope":
            resource_id = data["scopeId"]
            registered = scope_rows(cursor, MAX_CHECKPOINT, resource_id)
            if not registered:
                raise ServiceError(404, "scope_not_found", "The monitoring scope is not registered")
            if Instant.parse(data["effectiveTo"]) <= Instant.parse(registered[0][1]["effectiveFrom"]):
                raise ServiceError(422, "invalid_scope_end", "The scope end must follow its start", path="/data/effectiveTo")
        elif kind == "register_policy":
            # Policy rules read reports, whose modules import this one.
            from .policies import check_registration

            resource_id, revision_id = data["policyId"], str(data["policyVersion"])
            if (repeated := check_registration(cursor, data)) is not None:
                # A version keeps its first document. The same document under a new command ID is a retry.
                return 200, receipt_body(repeated)
        elif kind in ("register_schedule", "close_schedule"):
            from .schedules import check_registration as check_schedule

            resource_id = data["scheduleId"]
            revision_id = str(data["revision"]) if kind == "register_schedule" else None
            repeated, data = check_schedule(cursor, kind, data, received_at)
            if repeated is not None:
                return 200, receipt_body(repeated)
        elif kind == classification.SET_SCALE:
            resource_id = None
        elif kind == classification.SET_DATASET:
            resource_id = data["name"]
            if data.get("classification") is None and classification.load_classification_registry(
                    cursor, checkpoint).override(data["namespace"], data["name"]) is None:
                raise ServiceError(422, "classification_override_not_found",
                                   "The dataset has no classification override to clear", path="/data/classification")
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
            """SELECT (jsonb_build_object('command', %s::jsonb, 'data', %s::jsonb, 'authorizedParties', %s::jsonb)
                       || %s::jsonb)::text AS document""",
            (original_json, Jsonb(data), Jsonb(parties if is_party_command else []),
             Jsonb({} if parsed is None else {"parsed": parsed})),
        ).fetchone()["document"]
        receipt = _append(cursor, actor, received_at, kind, document, resource_id=resource_id, revision_id=revision_id)
        if is_agreement:
            agreements.persist_command(cursor, checkpoint, receipt, actor, parties, kind, data, revisions)
        if is_contract:
            cursor.execute(
                """INSERT INTO contract_document
                       (contract_key, provider_id, contract_type, contract_id, contract_version, digest, position)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (agreements.contract_key(data["providerId"], data), data["providerId"], data["type"], data["id"],
                 data["version"], data["digest"], receipt["checkpoint"]),
            )
        _record_command(cursor, command["commandId"], receipt)
        if kind == "register_scope":
            cursor.execute(
                "INSERT INTO coverage_scope (scope_id, source_id, position, data) VALUES (%s, %s, %s, %s)",
                (resource_id, data["sourceId"], receipt["checkpoint"], Jsonb(data)),
            )
        if kind == "close_scope":
            cursor.execute("INSERT INTO coverage_scope_end (scope_id, position, effective_to) VALUES (%s, %s, %s)",
                           (resource_id, receipt["checkpoint"], data["effectiveTo"]))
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
        scope_id = data["scopeId"]
        kind = data["kind"]
        with self.connect() as connection, connection.cursor() as cursor:
            _head(cursor)
            received_at = self.clock()
            now = Instant.parse(received_at.isoformat())
            registered = scope_rows(cursor, MAX_CHECKPOINT, scope_id)
            if not registered or registered[0][1]["sourceId"] != actor.source_id:
                raise ServiceError(403, "scope_forbidden", "The source is not authorized for this monitoring scope")
            previous = _prior_command(cursor, data["commandId"], raw)
            if previous:
                return 200, receipt_body(previous)

            scope = Scope.from_data(registered[0][1], {})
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
        with self.connect() as connection, connection.cursor() as cursor:
            checkpoint = _head(cursor)
            received_at = self.clock()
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
        event_time = instant.isoformat()
        # The ledger keeps what the rules read. The full payload stays in the removable raw record,
        # and its digest preserves exact replay and conflict detection after raw reduction.
        retained = encode_json(retained_event(event, event_time))
        digest = canonical_digest({**event, "eventTime": event_time})

        with self.connect() as connection, connection.cursor() as cursor:
            # Normalizing up to the payload limit is the expensive step, so it runs before the ledger lock.
            try:
                with connection.transaction():
                    # The whole payload must be storable as JSONB, as before raw retention applied.
                    normalized = cursor.execute(
                        "SELECT %s::jsonb::text AS event, (%s::jsonb) IS NOT NULL AS storable",
                        (retained, raw.decode("utf-8")),
                    ).fetchone()["event"]
            except (psycopg.DataError, psycopg.errors.ProgramLimitExceeded):
                normalized = None
            checkpoint = _head(cursor)
            received_at = self.clock()
            if normalized is None:
                error = ServiceError(400, "malformed_event", "Event contains values outside the storage format")
                evidence = self._rejected_event_evidence(cursor, actor, event, checkpoint)
                return _diagnostic(cursor, actor, received_at, error, raw, scoped_evidence=evidence)

            try:
                mapping_checkpoint, source_environment, job_endpoint, datasets = self._admit(
                    cursor, actor.source_id, event, run_key, checkpoint
                )
            except ServiceError as error:
                return _diagnostic(cursor, actor, received_at, error, raw, job)

            matches = cursor.execute(
                """
                SELECT r.*, e.received_at, e.payload ->> 'digest' AS digest
                  FROM (
                        SELECT position FROM accepted_event WHERE event_key = %s
                        UNION ALL
                        SELECT position FROM event_correction WHERE event_key = %s
                  ) matched JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
                 ORDER BY r.position
                """,
                (event_key, event_key),
            ).fetchall()
            for previous in matches:
                same = (previous["digest"] == digest if previous["digest"] is not None
                        else self._same_legacy_event(cursor, previous["position"], raw, event_time))
                if same:
                    return 200, receipt_body(previous)
            if matches:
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
                "SELECT jsonb_build_object('event', %s::jsonb, 'admission', %s::jsonb, 'digest', %s::text)::text AS document",
                (normalized, Jsonb(admission), digest),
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
        replacement = command.get("replacement")
        try:
            target_id = UUID(command["supersedesReceiptId"])
            instant = Instant.parse(replacement["eventTime"]) if replacement else None
            run_id = str(UUID(replacement["run"]["runId"])) if replacement else None
        except (ValueError, OverflowError) as error:
            raise ServiceError(422, "invalid_request", "Correction contains an invalid receipt, timestamp or run ID") from error
        # As with ingest, the ledger keeps only what the rules read. The command body is raw evidence.
        command_digest = canonical_digest(command)
        event_time = instant.isoformat() if instant else None
        stored_command = {**command, "replacement": retained_event(replacement, replacement["eventTime"])} if replacement else command
        stored_event = encode_json(retained_event(replacement, event_time)) if replacement else None
        digest = canonical_digest({**replacement, "eventTime": event_time}) if replacement else None

        with self.connect() as connection, connection.cursor() as cursor:
            checkpoint = _head(cursor)
            received_at = self.clock()
            previous = _prior_command(cursor, command["commandId"], raw, command_digest)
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
            if stale:
                current = cursor.execute(
                    """SELECT r.id FROM event_correction c JOIN receipt r ON r.position = c.position
                        WHERE c.original_position = %s ORDER BY c.position DESC LIMIT 1""",
                    (target["original_position"],),
                ).fetchone()
                raise ServiceError(409, "stale_evidence", "Correction must reference the current accepted event or replacement",
                                   currentReceiptId=str(current["id"]))
            # A withdrawal is current evidence too. A replacement that targets it reinstates the event.
            withdrawn = target["position"] != target["original_position"] and target["correction_key"] is None
            if withdrawn and replacement is None:
                raise ServiceError(409, "evidence_already_withdrawn",
                                   "The event is already withdrawn. Supply a replacement to reinstate it")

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
            # The exact JSON text preserves numbers beyond float precision.
            document = cursor.execute(
                """
                SELECT jsonb_build_object('command', %s::jsonb, 'commandDigest', %s::text, 'correction', %s::jsonb,
                    'admission', %s::jsonb, 'event', %s::jsonb, 'digest', %s::text)::text AS document
                """,
                (encode_json(stored_command), command_digest, Jsonb(correction), Jsonb(admission), stored_event, digest),
            ).fetchone()["document"]
            receipt = _append(cursor, actor, received_at, "event_correction", document, raw=raw.encode("utf-8"))
            cursor.execute(
                "INSERT INTO event_correction VALUES (%s, %s, %s, %s)",
                (receipt["checkpoint"], target["original_position"], target["position"], event_key),
            )
            if admission is not None:
                _anchor_datasets(cursor, run_key, admission["datasets"])
            _record_command(cursor, command["commandId"], receipt)
            return 201, receipt

    @staticmethod
    def _same_legacy_event(cursor, position, raw, event_time):
        """Compare with an event recorded before digests, which stored the whole normalized payload."""
        try:
            with cursor.connection.transaction():
                return cursor.execute(
                    """SELECT payload -> 'event' = jsonb_set(%s::jsonb, '{eventTime}', to_jsonb(%s::text)) AS same
                         FROM ledger_entry WHERE position = %s""",
                    (raw.decode("utf-8"), event_time, position),
                ).fetchone()["same"]
        except (psycopg.DataError, psycopg.errors.ProgramLimitExceeded):
            return False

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
