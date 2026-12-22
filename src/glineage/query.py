"""Read the materialized graph and explain undeclared direct shares."""

from base64 import b64decode, b64encode, urlsafe_b64encode
import binascii
from contextlib import contextmanager
from datetime import timezone
import json

from .agreements import contract_key, endpoint_parties, load_revisions, project_revision, with_parties
from .aliases import canonical, load_aliases
from .classification import load_classification_resolver
from .contract_join import described_datasets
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
    "contracts": (("provider_id", "contract_type", "contract_id", "contract_version"), (str, str, str, str)),
    # Issued reports list newest first, so their cursor continues below its key.
    "reports": (("r.issued_at", "r.id"), (str, str)),
    # An agreement cursor carries its page's time, so a later page needs only the cursor and the same filters.
    "agreements": (("at", "agreement_id"), (str, str)),
    "neighbourhood": (("o.edge_key",), (str,)),
    # A register cursor carries its page's time and period start, then the last row's edge.
    "consumers": (("at", "since", "provider_id", "consumer_id", "dataset_namespace", "dataset_name"), (str,) * 6),
    # Impact lists affected consumers first, so its cursor also carries the last consumer's status.
    "impact": (("at", "since", "status", "provider_id", "consumer_id", "dataset_namespace", "dataset_name"),
               (str, str, int, str, str, str, str)),
    # Transfers list outbound first, then by sensitivity, authority and the newest movement, then by edge.
    "transfers": (("at", "since", "direction", "rank", "active", "second", "fraction", "provider_id", "consumer_id",
                   "dataset_namespace", "dataset_name"), (str, str, int, int, int, int, str, str, str, str, str)),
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


def _cursor_time(after):
    """The time an agreement cursor's page was read at. _after checks the rest of the cursor."""
    try:
        marker, at, *_ = json.loads(b64decode(after, altchars=b"-_", validate=True))
        if type(at) is not str:
            raise ValueError
    except (TypeError, ValueError, binascii.Error) as error:
        raise ServiceError(422, "invalid_cursor", "Cursor does not match this graph query") from error
    return at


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


# Filters on edges and observations, in the order a cursor records them.
GRAPH_FILTERS = ("providerId", "consumerId", "namespace", "name", "contractProviderId", "contractType", "contractId")
_CONTRACT_FILTER = ("contractProviderId", "contractType", "contractId")


def check_graph_filters(filters):
    """A dataset is named by its namespace and name together, and a contract by its provider, type and ID."""
    for group, message in ((("namespace", "name"), "namespace and name filter by a dataset together"),
                           (_CONTRACT_FILTER, "contractProviderId, contractType and contractId filter by a contract "
                                              "together")):
        given = [name for name in group if filters.get(name) is not None]
        if given and len(given) < len(group):
            missing = next(name for name in group if filters.get(name) is None)
            raise ServiceError(422, "invalid_filter", message, path=f"/{missing}")


def _filter_conditions(cursor, checkpoint, filters):
    """SQL conditions for a graph read's filters. Endpoints follow aliases, as the projection resolved them."""
    if not filters:
        return "", ()
    aliases = load_aliases(cursor, checkpoint)
    clauses, values = [], []
    for name, column in (("providerId", "o.provider_id"), ("consumerId", "o.consumer_id")):
        if filters.get(name) is not None:
            clauses.append(f"{column} = %s")
            values.append(canonical(filters[name], aliases))
    if filters.get("namespace") is not None:
        clauses.append("o.dataset_namespace = %s AND o.dataset_name = %s")
        values.extend((filters["namespace"], filters["name"]))
    if filters.get("contractId") is not None:
        # The contract's provider's edges for each dataset a registered version of the contract describes.
        provider = canonical(filters["contractProviderId"], aliases)
        revisions = [project_revision(revision, aliases) for revision in load_revisions(cursor, checkpoint)]
        datasets = sorted(described_datasets(cursor, aliases, revisions, provider, filters["contractType"],
                                             filters["contractId"]))
        clauses.append("o.provider_id = %s AND (o.dataset_namespace, o.dataset_name) IN "
                       "(SELECT * FROM unnest(%s::text[], %s::text[]))")
        values.extend((provider, [namespace for namespace, _ in datasets], [name for _, name in datasets]))
    return "".join(f" AND {clause}" for clause in clauses), tuple(values)


def graph_page(store, collection, environment, minimum=None, after=None, filters=None):
    columns, _ = _KEYS[collection]
    filters = {name: value for name, value in (filters or {}).items() if value is not None}
    if filters and collection not in ("edges", "observations"):
        raise ValueError(f"{collection} take no filters")
    check_graph_filters(filters)
    # A cursor is bound to its environment and filters. Without filters it keeps the form earlier releases issued.
    scope = json.dumps([environment, *(filters.get(name) for name in GRAPH_FILTERS)]) if filters else environment
    key = _after(after, collection, scope)
    condition, values = _continuation(collection, columns, key)
    order = ", ".join(columns)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        limit = _PAGE_SIZE + 1
        selected, chosen = _filter_conditions(cursor, checkpoint, filters)
        condition, values = selected + condition, chosen + values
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
            result["cursor"] = _cursor(collection, scope, keys[_PAGE_SIZE - 1])
        return result


def _receipt(receipt_id, position, received_at):
    return receipt_body({"id": receipt_id, "position": position, "received_at": received_at, "resource_id": None})


def _contract_identity(row):
    return {"providerId": row["provider_id"], "type": row["contract_type"], "id": row["contract_id"],
            "version": row["contract_version"], "mediaType": row["media_type"], "digest": row["digest"]}


def read_classification(store, provider, namespace, name, minimum=None):
    """A dataset's classification at the checkpoint, its sources, every override recorded for it, and the list."""
    with _snapshot(store, minimum) as (cursor, checkpoint):
        aliases = load_aliases(cursor, checkpoint)
        revisions = [project_revision(revision, aliases) for revision in load_revisions(cursor, checkpoint)]
        resolver = load_classification_resolver(cursor, checkpoint, aliases, revisions)
    provider = canonical(provider, aliases)
    result = {
        "checkpoint": checkpoint, "providerId": provider, "dataset": {"namespace": namespace, "name": name},
        "classification": resolver.resolve(provider, namespace, name),
        "overrides": [{"classification": item.data.get("classification"), **item.provenance()}
                      for item in resolver.registry.history.get((namespace, name), [])],
    }
    if scale := resolver.scale():
        result["scale"] = scale
    return result


def list_contracts(store, filters, minimum=None, after=None):
    """List registered contract versions with their parsed records. Filters are exact and optional."""
    columns, _ = _KEYS["contracts"]
    # The cursor is bound to the filters it was issued for, as graph cursors are bound to an environment.
    scope = json.dumps([filters.get(name) for name in ("providerId", "type", "id", "version")])
    key = _after(after, "contracts", scope)
    condition, values = _continuation("contracts", columns, key)
    clauses = [(column, filters.get(name)) for column, name in zip(columns, ("providerId", "type", "id", "version"))]
    selected = "".join(f" AND {column} = %s" for column, value in clauses if value is not None)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        rows = cursor.execute(
            "SELECT * FROM projection_contract WHERE true" + selected + condition
            + f" ORDER BY {', '.join(columns)} LIMIT %s",
            (*(value for _, value in clauses if value is not None), *values, _PAGE_SIZE + 1),
        ).fetchall()
    items = [{**_contract_identity(row), "receipt": _receipt(row["receipt_id"], row["position"], row["received_at"]),
              "parsed": row["parsed"]} for row in rows]
    result = {"checkpoint": checkpoint, "items": items[:_PAGE_SIZE]}
    if len(items) > _PAGE_SIZE:
        last = rows[_PAGE_SIZE - 1]
        result["cursor"] = _cursor("contracts", scope, [last[column] for column in columns])
    return result


def read_contract_document(store, provider_id, contract_type, contract_id, version):
    """Return one registered document exactly as registered. Operators only: documents may hold sensitive terms."""
    with store.connect() as connection:
        row = connection.execute(
            """SELECT c.*, r.id AS receipt_id, e.received_at, e.payload #>> '{command,data,document}' AS document,
                      e.payload #>> '{data,mediaType}' AS media_type
                 FROM contract_document c JOIN receipt r USING (position) JOIN ledger_entry e USING (position)
                WHERE c.contract_key = %s""",
            (contract_key(provider_id, {"type": contract_type, "id": contract_id, "version": version}),),
        ).fetchone()
    if row is None:
        raise ServiceError(404, "contract_not_found", "No document is registered for this contract version")
    return {**_contract_identity(row), "receipt": _receipt(row["receipt_id"], row["position"], row["received_at"]),
            "document": row["document"]}


def list_reports(store, environment=None, report_end=None, minimum=None, after=None):
    """Issued reports, newest issued first, each with the finding counts of its stored document."""
    from .reconciliation import finding_counts

    if report_end is not None:
        try:
            report_end = Instant.parse(report_end).isoformat()
        except (ValueError, OverflowError, OSError) as error:
            raise ServiceError(422, "invalid_report_window", "reportEnd must be an RFC 3339 time with an offset",
                               path="/reportEnd") from error
    scope = json.dumps([environment, report_end])
    after_time, after_id = _after(after, "reports", scope) or (None, None)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        rows = cursor.execute(
            """SELECT r.id::text AS id, r.checkpoint, r.issued_at, r.issued_by, r.data -> 'request' AS request,
                      r.data ->> 'reportEnd' AS report_end, r.data ->> 'ruleVersion' AS rule_version,
                      jsonb_path_query_array(r.data, '$.rows[*].findings') AS row_findings,
                      jsonb_path_query_array(r.data, '$.rows[*].primary') AS row_primary,
                      jsonb_path_query_array(r.data, '$.agreementFindings[*].findings') AS agreement_findings,
                      jsonb_path_query_array(r.data, '$.agreementFindings[*].primary') AS agreement_primary
                 FROM issued_report r
                WHERE (%s::text IS NULL OR r.data #>> '{request,environment}' = %s)
                  AND (%s::text IS NULL OR r.data ->> 'reportEnd' = %s)
                  AND (%s::timestamptz IS NULL OR (r.issued_at, r.id) < (%s::timestamptz, %s::uuid))
                ORDER BY r.issued_at DESC, r.id DESC LIMIT %s""",
            (environment, environment, report_end, report_end, after_time, after_time, after_id, _PAGE_SIZE + 1),
        ).fetchall()
    items = []
    for row in rows[:_PAGE_SIZE]:
        document = {"rows": [{"findings": findings, "primary": primary}
                             for findings, primary in zip(row["row_findings"], row["row_primary"], strict=True)],
                    "agreementFindings": [{"findings": findings, "primary": primary} for findings, primary
                                          in zip(row["agreement_findings"], row["agreement_primary"], strict=True)]}
        items.append({
            "reportId": row["id"], "reportEnd": row["report_end"], "environment": row["request"]["environment"],
            "request": row["request"], "ruleVersion": row["rule_version"], "checkpoint": row["checkpoint"],
            "issuedAt": row["issued_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "issuedBy": row["issued_by"], "findingCounts": finding_counts(document),
        })
    result = {"checkpoint": checkpoint, "items": items}
    if len(rows) > _PAGE_SIZE:
        last = rows[_PAGE_SIZE - 1]
        result["cursor"] = _cursor("reports", scope, [last["issued_at"].isoformat(), last["id"]])
    return result


def list_agreements(store, at=None, provider=None, consumer=None, status=None, minimum=None, after=None):
    """Agreements in ID order, each with the revision that decides its status at `at`: the one active then, or else
    the one proposed last. Endpoints follow aliases, as reports show them."""
    if at is None and after is not None:
        at = _cursor_time(after)
    try:
        at = Instant.parse(at) if at is not None else Instant.parse(store.clock().isoformat())
    except (ValueError, OverflowError, OSError) as error:
        raise ServiceError(422, "invalid_time", "at must be an RFC 3339 time with an offset", path="/at") from error
    scope = json.dumps([at.isoformat(), provider, consumer, status])
    key = _after(after, "agreements", scope)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        aliases = load_aliases(cursor, checkpoint)
        recorded = load_revisions(cursor, checkpoint)
        parties = endpoint_parties(cursor, [endpoint for revision in recorded
                                            for endpoint in (revision.data["providerId"], revision.data["consumerId"])])
    revisions = [project_revision(revision, aliases) for revision in recorded]
    provider = canonical(provider, aliases) if provider else None
    consumer = canonical(consumer, aliases) if consumer else None
    by_agreement = {}
    for revision in revisions:
        by_agreement.setdefault(revision.identity[0], []).append(revision)
    items = []
    for agreement_id in sorted(by_agreement):
        if key is not None and agreement_id <= key[1]:
            continue
        group = by_agreement[agreement_id]
        deciding = next((revision for revision in group if revision.active(at)), None) or max(
            group, key=lambda revision: revision.data["proposal"]["checkpoint"])
        document = deciding.as_of(at)
        endpoints = deciding.endpoints
        if (provider and endpoints[0] != provider) or (consumer and endpoints[1] != consumer) or (
                status and document["status"] != status):
            continue
        items.append(with_parties({"agreementId": agreement_id, "providerId": endpoints[0], "consumerId": endpoints[1],
                                   "status": document["status"], "revisions": len(group), "revision": document},
                                  deciding, parties))
    result = {"checkpoint": checkpoint, "at": at.isoformat(), "items": items[:_PAGE_SIZE]}
    if len(items) > _PAGE_SIZE:
        result["cursor"] = _cursor("agreements", scope, [at.isoformat(), items[_PAGE_SIZE - 1]["agreementId"]])
    return result


def read_neighbourhood(store, endpoint_id, minimum=None, after=None):
    """One endpoint and the confirmed edges into and out of it, in edge order. The endpoint follows aliases."""
    with _snapshot(store, minimum) as (cursor, checkpoint):
        identity = canonical(endpoint_id, load_aliases(cursor, checkpoint))
        key = _after(after, "neighbourhood", identity)
        endpoint = cursor.execute("SELECT data FROM graph_endpoint WHERE endpoint_id = %s", (identity,)).fetchone()
        if endpoint is None:
            raise ServiceError(404, "endpoint_not_found", "The endpoint has no record in the graph at this checkpoint")
        condition, values = _continuation("neighbourhood", ("o.edge_key",), key)
        rows = cursor.execute(
            """SELECT DISTINCT o.edge_key, o.provider_id, o.consumer_id, o.dataset_namespace, o.dataset_name,
                      p.environment AS provider_environment, c.environment AS consumer_environment
                 FROM graph_observation o
                 JOIN graph_endpoint p ON p.endpoint_id = o.provider_id
                 JOIN graph_endpoint c ON c.endpoint_id = o.consumer_id
                WHERE o.strength = 'confirmed' AND (o.provider_id = %s OR o.consumer_id = %s)""" + condition
            + " ORDER BY o.edge_key LIMIT %s",
            (identity, identity, *values, _PAGE_SIZE + 1),
        ).fetchall()
    edges = [{"direction": "outgoing" if row["provider_id"] == identity else "incoming", **_edge(row)}
             for row in rows[:_PAGE_SIZE]]
    result = {"checkpoint": checkpoint, "endpoint": endpoint["data"], "edges": edges}
    if len(rows) > _PAGE_SIZE:
        result["cursor"] = _cursor("neighbourhood", identity, [rows[_PAGE_SIZE - 1]["edge_key"]])
    return result


def read_agreement(store, agreement_id, minimum):
    at = Instant.parse(store.clock().isoformat())
    with _snapshot(store, minimum) as (cursor, checkpoint):
        revisions = load_revisions(cursor, checkpoint, agreement_id)
        parties = endpoint_parties(cursor, [revision.data[key] for revision in revisions[:1]
                                            for key in ("providerId", "consumerId")])
    if not revisions:
        raise ServiceError(404, "agreement_not_found", "Agreement was not found at this checkpoint")
    return with_parties({"agreementId": agreement_id, "checkpoint": checkpoint,
                         "revisions": [revision.as_of(at) for revision in revisions]}, revisions[0], parties)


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
