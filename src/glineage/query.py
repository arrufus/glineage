"""Read the materialized graph and explain undeclared direct shares."""

from base64 import b64decode, b64encode, urlsafe_b64encode
import binascii
from contextlib import contextmanager
import json

from .agreements import load_revisions
from .models import Instant, MAX_CHECKPOINT, ServiceError, stable_key
from .storage import receipt_body


_PAGE_SIZE = 100
_OBSERVATIONS = """
    FROM graph_observation o
    JOIN graph_endpoint p ON p.endpoint_id = o.provider_id
    JOIN graph_endpoint c ON c.endpoint_id = o.consumer_id
    WHERE (%s = p.environment OR %s = c.environment)
"""


class ProjectionPending(Exception):
    def __init__(self, checkpoint, minimum):
        self.body = {"status": "pending", "checkpoint": checkpoint, "minCheckpoint": minimum}


@contextmanager
def _snapshot(store, minimum):
    with store.connect() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        checkpoint = cursor.execute(
            "SELECT position FROM projection_checkpoint WHERE singleton"
        ).fetchone()["position"]
        if minimum is not None and checkpoint < minimum:
            raise ProjectionPending(checkpoint, minimum)
        yield cursor, checkpoint


def _offset(after, collection, environment, checkpoint, generation):
    if after is None:
        return 0
    try:
        marker, revision, epoch, offset = json.loads(b64decode(after, altchars=b"-_", validate=True))
        if (marker != stable_key(collection, environment) or type(revision) is not int
                or type(epoch) is not int or type(offset) is not int):
            raise ValueError
        if not 0 <= offset <= MAX_CHECKPOINT - _PAGE_SIZE:
            raise ValueError
    except (TypeError, ValueError, binascii.Error) as error:
        raise ServiceError(422, "invalid_cursor", "Cursor does not match this graph query") from error
    if revision != checkpoint or epoch != generation:
        raise ServiceError(409, "stale_cursor", "Projection advanced; start the list again")
    return offset


def _edge(row):
    return {
        "providerId": row["provider_id"],
        "consumerId": row["consumer_id"],
        "dataset": {"namespace": row["dataset_namespace"], "name": row["dataset_name"]},
        "providerEnvironment": row["provider_environment"],
        "consumerEnvironment": row["consumer_environment"],
    }


def graph_page(store, collection, environment, minimum=None, after=None):
    with _snapshot(store, minimum) as (cursor, checkpoint):
        generation = cursor.execute("SELECT generation FROM projection_checkpoint WHERE singleton").fetchone()["generation"]
        offset = _offset(after, collection, environment, checkpoint, generation)
        limit = _PAGE_SIZE + 1
        if collection == "endpoints":
            rows = cursor.execute(
                """
                SELECT data FROM graph_endpoint WHERE environment = %s
                 ORDER BY endpoint_id LIMIT %s OFFSET %s
                """,
                (environment, limit, offset),
            ).fetchall()
            items = [row["data"] for row in rows]
        elif collection == "edges":
            rows = cursor.execute(
                """
                SELECT DISTINCT o.edge_key, o.provider_id, o.consumer_id, o.dataset_namespace, o.dataset_name,
                       p.environment AS provider_environment, c.environment AS consumer_environment
                """ + _OBSERVATIONS + " AND o.strength = 'confirmed' ORDER BY o.edge_key LIMIT %s OFFSET %s",
                (environment, environment, limit, offset),
            ).fetchall()
            items = [_edge(row) for row in rows]
        elif collection == "projection-diagnostics":
            rows = cursor.execute(
                """SELECT data FROM projection_diagnostic WHERE %s = ANY(environments)
                    ORDER BY diagnostic_key LIMIT %s OFFSET %s""",
                (environment, limit, offset),
            ).fetchall()
            items = [row["data"] for row in rows]
        else:
            rows = cursor.execute(
                "SELECT o.data, p.environment AS provider_environment, c.environment AS consumer_environment "
                + _OBSERVATIONS
                + " ORDER BY o.event_second, o.event_fraction, o.edge_key, o.run_key, o.delivery_key, o.strength LIMIT %s OFFSET %s",
                (environment, environment, limit, offset),
            ).fetchall()
            items = [
                {
                    **row["data"],
                    "edge": {
                        **row["data"]["edge"],
                        "providerEnvironment": row["provider_environment"],
                        "consumerEnvironment": row["consumer_environment"],
                    },
                }
                for row in rows
            ]
        result = {"checkpoint": checkpoint, "items": items[:_PAGE_SIZE]}
        if len(items) > _PAGE_SIZE:
            marker = stable_key(collection, environment)
            result["cursor"] = urlsafe_b64encode(
                json.dumps([marker, checkpoint, generation, offset + _PAGE_SIZE]).encode()
            ).decode()
        return result


def read_agreement(store, agreement_id, minimum):
    at = Instant.parse(store.clock().isoformat())
    with _snapshot(store, minimum) as (cursor, checkpoint):
        revisions = load_revisions(cursor, checkpoint, agreement_id)
    if not revisions:
        raise ServiceError(404, "agreement_not_found", "Agreement was not found at this checkpoint")
    return {"agreementId": agreement_id, "checkpoint": checkpoint,
            "revisions": [revision.as_of(at) for revision in revisions]}


def read_evidence(store, receipt_id):
    with store.connect() as connection:
        row = connection.execute(
            """
            SELECT (jsonb_build_object(
                     'receipt', jsonb_build_object('receiptId', r.id, 'checkpoint', r.position, 'receivedAt', e.received_at),
                     'sourceId', coalesce(e.payload #>> '{correction,sourceId}', r.source_id, e.payload #>> '{data,sourceId}'),
                     'normalized', CASE e.kind
                         WHEN 'coverage_command' THEN e.payload - 'command'
                         WHEN 'coverage_gap' THEN e.payload
                         WHEN 'register_scope' THEN e.payload -> 'data'
                         ELSE e.payload -> 'event' END,
                     'admission', e.payload -> 'admission'
                   ) || CASE WHEN e.kind = 'event_correction' THEN jsonb_build_object('correction', e.payload -> 'correction')
                        ELSE '{}'::jsonb END)::text AS body
              FROM receipt r JOIN ledger_entry e USING (position)
             WHERE r.id = %s AND e.kind IN ('run_event', 'event_correction', 'coverage_command', 'coverage_gap', 'register_scope')
            """,
            (receipt_id,),
        ).fetchone()
    if row is None:
        raise ServiceError(404, "evidence_not_found", "Normalized evidence was not found")
    return row["body"]


def read_diagnostic(store, receipt_id):
    with store.connect() as connection:
        row = connection.execute(
            """
            SELECT r.*, e.received_at, raw.body
              FROM receipt r JOIN ledger_entry e USING (position)
              LEFT JOIN raw_submission raw ON raw.receipt_id = r.id
             WHERE r.id = %s AND e.kind = 'diagnostic'
            """,
            (receipt_id,),
        ).fetchone()
    if row is None:
        raise ServiceError(404, "diagnostic_not_found", "Submission diagnostic was not found")
    result = {"receipt": receipt_body(row), "code": row["code"], "reason": row["message"]}
    if row["error_path"] is not None:
        result["path"] = row["error_path"]
    if row["body"] is not None:
        try:
            result["rawPayload"] = row["body"].decode("utf-8")
        except UnicodeDecodeError:
            result["rawPayload"] = b64encode(row["body"]).decode("ascii")
            result["rawPayloadEncoding"] = "base64"
    return result
