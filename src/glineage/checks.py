"""Check registry commands without recording them: the outcome sending each would get, and what it would change.

A check builds each command document as the CLI would, runs the commands through the registry's own code in one
transaction, and rolls it back ([Store.check](storage.py)). Each command is checked as if the ones before it were
accepted, and the first refusal ends the check. While the transaction is open, the check captures what each accepted
command changes in the registry. Once it ends, it reads the edges each change concerns from the projection, each with
its findings in the newest issued report that holds it, or in the report the write started from.
"""

from datetime import timezone
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints

from .agreements import AGREEMENT_MODELS, load_revisions, project_revision
from .aliases import canonical, load_aliases
from .classification import SET_DATASET, load_classification_registry, load_classification_resolver
from .commands import build, encode
from .models import (MAX_CHECKPOINT, PROVISIONAL_PREFIX, Identifier, InputModel, Instant, ServiceError, selector_matches,
                     stable_key)
from .query import _snapshot
from .storage import most_specific_rule


MAX_COMMANDS = 50
# An effect lists at most this many edges, or refused jobs, and counts them all.
MAX_LISTED = 200
# An edge's findings come from the newest issued reports of its environments, at most this many of them.
REPORTS_READ = 20
# An agreement's exact selectors are looked up edge by edge, through the observations' edge index, for at most this
# many candidate edges. Past it, and for selectors that end in *, the observations are scanned.
MAX_PROBED = 5000


class CheckRequest(InputModel):
    commands: Annotated[list[dict], Field(min_length=1, max_length=MAX_COMMANDS)]
    reportId: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None = None


def _basis(value):
    """A checkpoint a suggestion was read at, or the time a source registration was built, as the CLI gives them."""
    if type(value) is int and 0 <= value <= MAX_CHECKPOINT or type(value) is str and 1 <= len(value) <= 64:
        return value
    raise ValueError("A basis is a checkpoint or a time")


class BuildItem(InputModel):
    """A command for the check to build: its kind, its data and, for a discovery suggestion, its basis."""
    kind: Identifier
    data: dict
    basis: Annotated[Any, AfterValidator(_basis)] = None


def plain(value):
    """JSON values as the CLI holds them, with numbers as Python's json module reads them, so IDs match the CLI's."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


def document(item):
    """The command document a request item names. An item with a command ID is a document already, as a command file
    holds it, and is checked as sending it would be. Any other item is built with the CLI's ID."""
    if "commandId" in item:
        return plain(item)
    built = BuildItem.model_validate(item)
    return build(built.kind, plain(built.data), built.basis)


def run(store, actor, documents, report_id, prepare, max_bytes):
    """Check the documents in order. `prepare` validates a document's bytes as the send route does."""
    if report_id is not None:
        report_id = _report_id(store, report_id)
    items = []
    for item in documents:
        raw = encode(item)
        try:
            if len(raw) > max_bytes:
                raise ServiceError(413, "payload_too_large", "Submission exceeds the configured payload limit")
            command, data, original_json, parsed = prepare(actor, raw)
        except ServiceError as error:
            items.append({"error": error})
            break
        items.append({"command": command, "data": data, "original_json": original_json, "parsed": parsed})
    head, results = store.check(actor, items, capture)

    outcomes = []
    with _snapshot(store, None) as (cursor, checkpoint):
        reader = _Reader(cursor, checkpoint, head, report_id)
        reader.prefetch([result[2] for result in results if isinstance(result, tuple) and result[0] != 200
                         and result[2] is not None and _readable(result[2], actor)])
        for index, item in enumerate(documents):
            if index >= len(results):
                outcomes.append({"command": item, "outcome": "not_checked"})
                continue
            result = results[index]
            if isinstance(result, ServiceError):
                outcomes.append({"command": item, "outcome": "refused",
                                 "refusal": {"status": result.status, **result.body()}})
                continue
            status, receipt, captured = result
            if status == 200:
                outcomes.append({"command": item, "outcome": "already_recorded", "receipt": receipt})
                continue
            outcome = {"command": item, "outcome": "accepted"}
            if captured is not None and _readable(captured, actor):
                outcome["effect"] = reader.effect(captured)
            outcomes.append(outcome)
    return {"checkpoint": checkpoint, "ledgerHead": head, "outcomes": outcomes}


def _readable(captured, actor):
    """An effect shows edges, findings and registry state, which graph:read reads. A source's refused jobs are
    diagnostics, which diagnostics:read reads. A principal without them, such as CI's, gets outcomes alone."""
    needed = {"graph:read", "diagnostics:read"} if captured["kind"] == "register_source" else {"graph:read"}
    return needed <= actor.permissions


def _report_id(store, value):
    try:
        report_id = str(UUID(value))
    except ValueError as error:
        raise ServiceError(422, "invalid_request", "Request does not match the interface contract",
                           path="/reportId") from error
    with store.connect() as connection:
        if connection.execute("SELECT 1 FROM issued_report WHERE id = %s", (report_id,)).fetchone() is None:
            raise ServiceError(404, "report_not_found", "Issued report was not found")
    return report_id


# Inside the check's transaction: what each accepted command changed, read at the position it was appended at.

def capture(cursor, kind, data, receipt):
    position = receipt["checkpoint"]
    if kind == "supersede_contract_version":
        return _supersession(cursor, position, data, receipt)
    if kind in AGREEMENT_MODELS:
        return _agreement(cursor, position, data, receipt)
    if kind == SET_DATASET:
        return {"kind": kind, "namespace": data["namespace"], "name": data["name"],
                "before": load_classification_registry(cursor, position - 1),
                "after": load_classification_registry(cursor, position)}
    if kind == "set_alias":
        aliases = load_aliases(cursor, position)
        return {"kind": kind, "endpointId": data["fromEndpointId"], "to": canonical(data["fromEndpointId"], aliases)}
    if kind == "register_mapping":
        return {"kind": kind, "rule": data, "rules": _rules(cursor, position, data["entityKind"], data["namespace"]),
                "aliased": set(load_aliases(cursor, position))}
    if kind == "register_source":
        previous = cursor.execute(
            """SELECT e.payload -> 'data' AS data FROM ledger_entry e
                WHERE e.kind = 'register_source' AND e.payload #>> '{data,sourceId}' = %s AND e.position < %s
                ORDER BY e.position DESC LIMIT 1""",
            (data["sourceId"], position),
        ).fetchone()
        return {"kind": kind, "registration": data, "previous": previous["data"] if previous else None,
                "rules": _rules(cursor, position, "job")}
    return None


def _members(endpoint, aliases):
    """The endpoint and every endpoint an alias resolves to it, as the projection records them."""
    return sorted({endpoint, *(source for source in aliases if canonical(source, aliases) == endpoint)})


def _agreement(cursor, position, data, receipt):
    agreement_id = data["agreementId"]
    before = {revision.identity[1]: revision for revision in load_revisions(cursor, position - 1, agreement_id)}
    after = load_revisions(cursor, position, agreement_id)
    aliases = load_aliases(cursor, position)
    closes = []
    for revision in after:
        earlier = before.get(revision.identity[1])
        for closure in revision.data.get("closures", [])[len(earlier.data.get("closures", [])) if earlier else 0:]:
            closes.append({"agreementId": agreement_id, "revisionId": revision.identity[1],
                           "status": closure["status"], "effectiveAt": closure["effectiveAt"]})
    revision = project_revision(next(item for item in after if item.identity[1] == data["revisionId"]), aliases)
    state = revision.as_of(Instant.parse(receipt["receivedAt"]))
    return {
        "kind": "agreement",
        "revision": {key: state[key] for key in ("agreementId", "revisionId", "status", "effectiveFrom", "effectiveTo")
                     if key in state},
        "closes": closes,
        "providers": _members(revision.endpoints[0], aliases),
        "consumers": _members(revision.endpoints[1], aliases),
        "selectors": revision.data["selectors"],
    }


def _supersession(cursor, position, data, receipt):
    """The revisions in force or awaiting activation that pin the version. Reports then show them with version_lag."""
    aliases = load_aliases(cursor, position)
    provider = canonical(data["providerId"], aliases)
    at = Instant.parse(receipt["receivedAt"])
    pinned = []
    for revision in load_revisions(cursor, position):
        revision = project_revision(revision, aliases)
        pin = (data["type"], data["id"], data["version"])
        if revision.endpoints[0] != provider or not any(
                (reference["type"], reference["id"], reference.get("version")) == pin
                for reference in revision.data.get("contractRefs", [])):
            continue
        status = revision.as_of(at)["status"]
        if status in ("proposed", "scheduled", "active"):
            pinned.append({"agreementId": revision.identity[0], "revisionId": revision.identity[1], "status": status})
    return {"kind": "supersession", "pinnedBy": pinned}


def _rules(cursor, position, kind, namespace=None):
    """The latest rule for each selector of one entity kind, by namespace, as ingest resolves them."""
    rows = cursor.execute(
        """SELECT DISTINCT ON (rule_key) namespace, name, endpoint_id
             FROM registry_mapping
            WHERE entity_kind = %s AND (%s::text IS NULL OR namespace = %s) AND position <= %s
            ORDER BY rule_key, position DESC""",
        (kind, namespace, namespace, position),
    ).fetchall()
    rules = {}
    for row in rows:
        rules.setdefault(row["namespace"], []).append(row)
    return rules


def _admitted(registration, rules, namespace, name):
    """Whether a source's registration admits a job, as ingest decides it."""
    if any(scope["namespace"] == namespace and selector_matches(scope["name"], name)
           for scope in registration["jobScopes"]):
        return True
    rule = most_specific_rule(rules.get(namespace, []), name)
    return rule is not None and rule["endpoint_id"] in registration.get("jobEndpointIds", [])


# After the transaction: the edges each change concerns, read from the projection, with their current findings.

class _Reader:
    def __init__(self, cursor, checkpoint, head, report_id):
        self.cursor = cursor
        self.head = head
        self.report_id = report_id
        self.aliases = load_aliases(cursor, checkpoint)
        self.checkpoint = checkpoint
        self._resolver = None
        self._found = {}  # edge -> its row in the report its findings come from, or None
        self._by_endpoint = {}  # an endpoint, as the projection records it -> the edges it is part of
        self._agreement_edges = {}  # an agreement's endpoints and selectors -> the edges they match
        self._mapped = {}  # a mapping's captured state, by identity -> the endpoints it would map

    def prefetch(self, captured_items):
        """Read once what several commands' effects share. An endpoint group's mapping and aliases each concern
        endpoints, so their edges are read in one pass, and the findings of all of them in one query."""
        concerned = []
        for captured in captured_items:
            if captured["kind"] == "set_alias":
                concerned.append([captured["endpointId"]])
            elif captured["kind"] == "register_mapping":
                concerned.append(self._mapped_endpoints(captured))
        if not concerned:
            return
        self._endpoint_edges(sorted({endpoint for endpoints in concerned for endpoint in endpoints}))
        self._read_findings(sorted({edge for endpoints in concerned
                                    for edge in self._endpoint_edges(endpoints)[:MAX_LISTED]}))

    def effect(self, captured):
        kind = captured["kind"]
        if kind == "agreement":
            return {"revision": captured["revision"], "closes": captured["closes"],
                    **self._findings(self._agreement(captured))}
        if kind == "supersession":
            return {"pinnedBy": captured["pinnedBy"]}
        if kind == SET_DATASET:
            return self._classification(captured)
        if kind == "set_alias":
            edges = self._endpoint_edges([captured["endpointId"]])
            return {"endpoints": [{"endpointId": captured["endpointId"], "change": "relinked",
                                   "toEndpointId": captured["to"]}], **self._findings(edges)}
        if kind == "register_mapping":
            return self._mapping(captured)
        return self._source(captured)

    def _agreement(self, captured):
        """The edges from the provider's endpoints to the consumer's whose dataset a selector matches. An exact
        selector names each edge it can match, so those are looked up by key rather than found by a scan."""
        providers, consumers, selectors = captured["providers"], captured["consumers"], captured["selectors"]
        key = (tuple(providers), tuple(consumers), tuple((item["namespace"], item["name"]) for item in selectors))
        if key in self._agreement_edges:
            return self._agreement_edges[key]
        exact = [item for item in selectors if not item["name"].endswith("*")]
        scanned = [item for item in selectors if item["name"].endswith("*")]
        keys = [stable_key(provider, consumer, item["namespace"], item["name"])
                for provider in providers for consumer in consumers for item in exact]
        if len(keys) > MAX_PROBED:
            scanned, keys = selectors, []
        edges = set(self._probe(keys)) if keys else set()
        if scanned:
            def selected(edge):
                return any(item["namespace"] == edge[2] and selector_matches(item["name"], edge[3]) for item in scanned)

            edges.update(self._edges("o.provider_id = ANY(%s) AND o.consumer_id = ANY(%s) AND o.dataset_namespace = ANY(%s)",
                                     (providers, consumers, sorted({item["namespace"] for item in scanned})), selected))
        self._agreement_edges[key] = sorted(edges)
        return self._agreement_edges[key]

    def _probe(self, keys):
        """The edges with these keys that have a confirmed observation, each found with one index lookup."""
        rows = self.cursor.execute(
            """SELECT o.provider_id, o.consumer_id, o.dataset_namespace, o.dataset_name,
                      p.environment AS provider_environment, c.environment AS consumer_environment
                 FROM unnest(%s::text[]) AS k(edge_key)
                 CROSS JOIN LATERAL (SELECT provider_id, consumer_id, dataset_namespace, dataset_name
                                       FROM graph_observation
                                      WHERE edge_key = k.edge_key AND strength = 'confirmed' LIMIT 1) o
                 JOIN graph_endpoint p ON p.endpoint_id = o.provider_id
                 JOIN graph_endpoint c ON c.endpoint_id = o.consumer_id""",
            (sorted(set(keys)),),
        ).fetchall()
        return [self._edge(row) for row in rows]

    def _endpoint_edges(self, endpoints):
        """The edges each endpoint is the provider or the consumer of, read in one pass for those not read yet."""
        unread = [endpoint for endpoint in endpoints if endpoint not in self._by_endpoint]
        if unread:
            wanted = set(unread)
            for endpoint in unread:
                self._by_endpoint[endpoint] = set()
            for row in self._rows("(o.provider_id = ANY(%s) OR o.consumer_id = ANY(%s))", (unread, unread)):
                for endpoint in {row["provider_id"], row["consumer_id"]} & wanted:
                    self._by_endpoint[endpoint].add(self._edge(row))
        return sorted({edge for endpoint in endpoints for edge in self._by_endpoint[endpoint]})

    def _rows(self, condition, parameters):
        return self.cursor.execute(
            """SELECT DISTINCT o.provider_id, o.consumer_id, o.dataset_namespace, o.dataset_name,
                      p.environment AS provider_environment, c.environment AS consumer_environment
                 FROM graph_observation o
                 JOIN graph_endpoint p ON p.endpoint_id = o.provider_id
                 JOIN graph_endpoint c ON c.endpoint_id = o.consumer_id
                WHERE o.strength = 'confirmed' AND """ + condition,
            parameters,
        ).fetchall()

    def _edge(self, row):
        """An edge's identity after aliases, with its endpoints' environments."""
        return (canonical(row["provider_id"], self.aliases), canonical(row["consumer_id"], self.aliases),
                row["dataset_namespace"], row["dataset_name"], row["provider_environment"], row["consumer_environment"])

    def _edges(self, condition, parameters, keep=None):
        """Confirmed edges, after aliases, with their endpoints' environments. `keep` sees each edge's identity."""
        edges = {self._edge(row) for row in self._rows(condition, parameters)}
        return sorted(edge for edge in edges if keep is None or keep(edge))

    def _findings(self, edges, extra=None):
        """Each listed edge with its findings in the newest issued report that holds it, or the report a write
        started from. An edge in none of the reports read has no report."""
        listed = edges[:MAX_LISTED]
        self._read_findings(listed)
        rows = self._found
        items = []
        for edge in listed:
            item = {"edge": {"providerId": edge[0], "consumerId": edge[1],
                             "dataset": {"namespace": edge[2], "name": edge[3]},
                             "providerEnvironment": edge[4], "consumerEnvironment": edge[5]},
                    "report": None}
            if found := rows.get(edge):
                row = found["row"]
                item["report"] = {"reportId": found["report_id"], "reportEnd": found["report_end"],
                                  "issuedAt": _time(found["issued_at"])}
                item.update({key: row[key] for key in ("primary", "findings", "activeAgreement", "pendingProposals")
                             if key in row})
            if extra:
                item.update(extra(edge))
            items.append(item)
        return {"edges": items, "edgeCount": len(edges)}

    def _read_findings(self, edges):
        """Find, in one query, the report row of each edge not looked up yet."""
        unread = [edge for edge in edges if edge not in self._found]
        self._found.update(dict.fromkeys(unread))
        self._found.update(report_rows(self.cursor, unread, self.report_id))

    def _classification(self, captured):
        namespace, name = captured["namespace"], captured["name"]
        if self._resolver is None:
            revisions = [project_revision(revision, self.aliases)
                         for revision in load_revisions(self.cursor, self.checkpoint)]
            self._resolver = load_classification_resolver(self.cursor, self.checkpoint, self.aliases, revisions)
        before = self._resolver.with_registry(captured["before"])
        after = self._resolver.with_registry(captured["after"])
        edges = self._edges("o.dataset_namespace = %s AND o.dataset_name = %s", (namespace, name))

        def classifications(edge):
            return {"classification": {"before": _label(before.resolve(edge[0], namespace, name)),
                                       "after": _label(after.resolve(edge[0], namespace, name))}}

        overrides = [captured[side].override(namespace, name) for side in ("before", "after")]
        return {"dataset": {"namespace": namespace, "name": name},
                "override": {side: item.data["classification"] if item else None
                             for side, item in zip(("before", "after"), overrides)},
                **self._findings(edges, classifications)}

    def _mapped_endpoints(self, captured):
        """The unregistered endpoints no alias relinks whose later runs the mapping's rule would resolve."""
        if id(captured) in self._mapped:
            return self._mapped[id(captured)]
        rule = captured["rule"]
        endpoints = []
        for row in self.cursor.execute(
            """SELECT endpoint_id, data -> 'unmatched' ->> 'name' AS name FROM graph_endpoint
                WHERE starts_with(endpoint_id, %s) AND data -> 'unmatched' ->> 'entityKind' = %s
                  AND data -> 'unmatched' ->> 'namespace' = %s
                ORDER BY endpoint_id""",
            (PROVISIONAL_PREFIX, rule["entityKind"], rule["namespace"]),
        ):
            if row["endpoint_id"] in captured["aliased"]:
                continue
            resolving = most_specific_rule(captured["rules"].get(rule["namespace"], []), row["name"])
            if resolving is not None and (resolving["name"], resolving["endpoint_id"]) == (
                    rule["name"], rule["endpointId"]):
                endpoints.append(row["endpoint_id"])
        self._mapped[id(captured)] = endpoints
        return endpoints

    def _mapping(self, captured):
        """The endpoints the mapping would map, and their edges."""
        rule = captured["rule"]
        endpoints = self._mapped_endpoints(captured)
        edges = self._endpoint_edges(endpoints) if endpoints else []
        return {"endpoints": [{"endpointId": endpoint, "change": "mapped", "toEndpointId": rule["endpointId"]}
                              for endpoint in endpoints[:MAX_LISTED]],
                "endpointCount": len(endpoints), **self._findings(edges)}

    def _source(self, captured):
        """The jobs the source was refused for that the registration admits and the one before it didn't."""
        registration, previous, rules = captured["registration"], captured["previous"], captured["rules"]
        refused = self.cursor.execute(
            """SELECT payload #>> '{job,namespace}' AS namespace, payload #>> '{job,name}' AS name,
                      count(*) AS refused, min(received_at) AS first_refused, max(received_at) AS last_refused
                 FROM ledger_entry
                WHERE kind = 'diagnostic' AND payload ->> 'code' = 'job_out_of_scope'
                  AND payload ->> 'sourceId' = %s AND position <= %s
                GROUP BY 1, 2 ORDER BY 1, 2""",
            (registration["sourceId"], self.head),
        ).fetchall()
        admits = [row for row in refused if _admitted(registration, rules, row["namespace"], row["name"])
                  and not (previous and _admitted(previous, rules, row["namespace"], row["name"]))]
        return {"admits": [{"namespace": row["namespace"], "name": row["name"], "refused": row["refused"],
                            "firstRefusedAt": _time(row["first_refused"]), "lastRefusedAt": _time(row["last_refused"])}
                           for row in admits[:MAX_LISTED]],
                "admitCount": len(admits)}


def _label(resolved):
    return {key: resolved[key] for key in ("label", "rank", "onList", "source") if key in resolved}


def _time(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def report_rows(cursor, edges, report_id=None):
    """Each edge's row in the newest issued report that holds it, among the newest reports of its environments, or
    in the report a write started from. Edges are (provider, consumer, namespace, name, provider environment,
    consumer environment), and an edge in none of the reports read has no entry. One query reads them all."""
    found = {}
    if not edges:
        return found
    environments = sorted({edge[4] for edge in edges} | {edge[5] for edge in edges})
    columns = list(zip(*edges))
    for row in cursor.execute(
        """WITH wanted AS (
                SELECT * FROM unnest(%s::text[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[])
                       AS w(provider_id, consumer_id, namespace, name, provider_environment,
                            consumer_environment)),
                reports AS (
                (SELECT id, issued_at, data FROM issued_report
                  WHERE data #>> '{request,environment}' = ANY(%s) ORDER BY issued_at DESC, id DESC LIMIT %s)
                UNION ALL
                SELECT id, issued_at, data FROM issued_report WHERE id = %s::uuid)
           SELECT DISTINCT ON (w.provider_id, w.consumer_id, w.namespace, w.name, w.provider_environment,
                               w.consumer_environment)
                  w.*, r.id::text AS report_id, r.issued_at, r.data ->> 'reportEnd' AS report_end, item AS row
             FROM reports r CROSS JOIN LATERAL jsonb_array_elements(r.data -> 'rows') AS item
             JOIN wanted w ON item #>> '{edge,providerId}' = w.provider_id
                          AND item #>> '{edge,consumerId}' = w.consumer_id
                          AND item #>> '{edge,dataset,namespace}' = w.namespace
                          AND item #>> '{edge,dataset,name}' = w.name
                          AND item #>> '{edge,providerEnvironment}' = w.provider_environment
                          AND item #>> '{edge,consumerEnvironment}' = w.consumer_environment
            ORDER BY w.provider_id, w.consumer_id, w.namespace, w.name, w.provider_environment,
                     w.consumer_environment, coalesce(r.id = %s::uuid, false) DESC, r.issued_at DESC,
                     r.id DESC""",
        (*map(list, columns), environments, REPORTS_READ, report_id, report_id),
    ):
        key = (row["provider_id"], row["consumer_id"], row["namespace"], row["name"], row["provider_environment"],
               row["consumer_environment"])
        found[key] = row
    return found
