"""Read the materialized graph and explain undeclared direct shares."""

from base64 import b64decode, b64encode, urlsafe_b64encode
import binascii
from contextlib import contextmanager
import json

from .agreements import load_revisions
from .contracts import ContractError, parse_json_document
from .evidence import encode_json
from .models import Instant, ServiceError, stable_key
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


# Each list continues after the sort key of the previous page's last item. Keys derive from content,
# so a cursor stays valid while the projection advances. Each page reports the checkpoint it read.
_KEYS = {
    "endpoints": (("endpoint_id",), (str,)),
    "edges": (("o.edge_key",), (str,)),
    "projection-diagnostics": (("diagnostic_key",), (str,)),
    "observations": (("o.event_second", "o.event_fraction", "o.edge_key", "o.run_key", "o.delivery_key", "o.strength"),
                     (int, str, str, str, str, str)),
}


def _after(after, collection, environment):
    columns, types = _KEYS[collection]
    if after is None:
        return None
    try:
        marker, *key = json.loads(b64decode(after, altchars=b"-_", validate=True))
        if marker != stable_key(collection, environment) or len(key) != len(types):
            raise ValueError
        if any(type(value) is not kind for value, kind in zip(key, types, strict=True)):
            raise ValueError
    except (TypeError, ValueError, binascii.Error) as error:
        raise ServiceError(422, "invalid_cursor", "Cursor does not match this graph query") from error
    return key


def _continuation(collection, columns, after):
    if after is None:
        return "", ()
    names = ", ".join(columns)
    return f" AND ({names}) > ({', '.join(['%s'] * len(columns))})", tuple(after)


def _cursor(collection, environment, key):
    return urlsafe_b64encode(json.dumps([stable_key(collection, environment), *key]).encode()).decode()


def _edge(row):
    return {
        "providerId": row["provider_id"],
        "consumerId": row["consumer_id"],
        "dataset": {"namespace": row["dataset_namespace"], "name": row["dataset_name"]},
        "providerEnvironment": row["provider_environment"],
        "consumerEnvironment": row["consumer_environment"],
    }


def graph_page(store, collection, environment, minimum=None, after=None):
    columns, _ = _KEYS[collection]
    key = _after(after, collection, environment)
    condition, values = _continuation(collection, columns, key)
    order = ", ".join(columns)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        limit = _PAGE_SIZE + 1
        if collection == "endpoints":
            rows = cursor.execute(
                "SELECT endpoint_id, data FROM graph_endpoint WHERE environment = %s" + condition
                + f" ORDER BY {order} LIMIT %s",
                (environment, *values, limit),
            ).fetchall()
            items = [row["data"] for row in rows]
            keys = [[row["endpoint_id"]] for row in rows]
        elif collection == "edges":
            rows = cursor.execute(
                """
                SELECT DISTINCT o.edge_key, o.provider_id, o.consumer_id, o.dataset_namespace, o.dataset_name,
                       p.environment AS provider_environment, c.environment AS consumer_environment
                """ + _OBSERVATIONS + " AND o.strength = 'confirmed'" + condition + f" ORDER BY {order} LIMIT %s",
                (environment, environment, *values, limit),
            ).fetchall()
            items = [_edge(row) for row in rows]
            keys = [[row["edge_key"]] for row in rows]
        elif collection == "projection-diagnostics":
            rows = cursor.execute(
                "SELECT diagnostic_key, data FROM projection_diagnostic WHERE %s = ANY(environments)" + condition
                + f" ORDER BY {order} LIMIT %s",
                (environment, *values, limit),
            ).fetchall()
            items = [row["data"] for row in rows]
            keys = [[row["diagnostic_key"]] for row in rows]
        else:
            rows = cursor.execute(
                "SELECT o.data, o.event_second, o.event_fraction, o.edge_key, o.run_key, o.delivery_key, o.strength, "
                "p.environment AS provider_environment, c.environment AS consumer_environment"
                + _OBSERVATIONS + condition + f" ORDER BY {order} LIMIT %s",
                (environment, environment, *values, limit),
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
            keys = [[row["event_second"], row["event_fraction"], row["edge_key"], row["run_key"], row["delivery_key"],
                     row["strength"]] for row in rows]
        result = {"checkpoint": checkpoint, "items": items[:_PAGE_SIZE]}
        if len(items) > _PAGE_SIZE:
            result["cursor"] = _cursor(collection, environment, keys[_PAGE_SIZE - 1])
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
                        ELSE '{}'::jsonb END)::text AS body,
                   e.kind, raw.body AS raw
              FROM receipt r JOIN ledger_entry e USING (position)
              LEFT JOIN raw_submission raw ON raw.receipt_id = r.id AND e.kind IN ('run_event', 'event_correction')
             WHERE r.id = %s AND e.kind IN ('run_event', 'event_correction', 'coverage_command', 'coverage_gap', 'register_scope')
            """,
            (receipt_id,),
        ).fetchone()
    if row is None:
        raise ServiceError(404, "evidence_not_found", "Normalized evidence was not found")
    original = _original(row["kind"], row["raw"])
    if original is None:
        return row["body"]
    # Splice the exact submitted JSON so that numbers keep their precision.
    return row["body"][:-1] + ',"original":' + original + "}"


def _original(kind, raw):
    """Return the submitted event, with facets the rules do not read, until raw retention removes it."""
    if raw is None:
        return None
    try:
        document = parse_json_document(raw)
    except ContractError:
        return None
    if kind == "event_correction":
        document = document.get("replacement") if isinstance(document, dict) else None
    return None if document is None else encode_json(document)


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
