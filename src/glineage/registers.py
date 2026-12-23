"""The consumer register: who reads a dataset, what an endpoint provides and consumes, and who reads the datasets a
contract describes, each edge with its terms and the evidence behind them.

A register reads the projection and the registry at one checkpoint and a time `at`, which defaults to now. A row is one
edge: a provider, a consumer and a dataset. The rows are the subject's confirmed edges, and the edges an agreement
active at `at` names, found as a report finds its declared edges. The agreement, contract pins, coverage and
classification are as at `at`. Measures come from the period from `since` to `at`, by default the report lookback.
The first and last movement come from all retained history before `at`. Inferred edges are listed apart, never as
consumers. See docs/m14-registers-impact-plan.md.
"""

from base64 import b64decode
import binascii
from collections import defaultdict, namedtuple
import json
import statistics

from . import query
from .agreements import _within, endpoint_parties, load_revisions, origin_summary, project_revision
from .aliases import canonical, load_aliases
from .attribute_checks import LINEAGE_OMITS_DATASET, NO_COLUMN_EVIDENCE, column_basis
from .checks import _time, report_rows
from .classification import _newest_first, load_classification_resolver
from .contract_join import described_datasets
from .coverage import EARLIEST, edge_completeness, edge_document, load_coverage
from .models import Instant, ServiceError, selector_matches, stable_key
from .movement_checks import _number, cadence_window
from .query import _after, _cursor, _snapshot
from .reconciliation import _authority, _pending
from .schema_checks import load_columns_read


# The default period matches a report's default lookback.
DEFAULT_PERIOD_SECONDS = 604_800
# How an observation's column evidence can show what it read, worst first. Only complete evidence can show that an
# attribute wasn't read.
COMPLETE, INCOMPLETE = "complete", "lineage_incomplete"
EVIDENCE_ORDER = (NO_COLUMN_EVIDENCE, LINEAGE_OMITS_DATASET, INCOMPLETE, COMPLETE)
_Registered = namedtuple("_Registered", "version position receipt_id")
# The fields of an observation that registers and impact analysis read. A period's observations are read with these
# alone, as fetching and decoding the rest was a quarter of the time of the largest registers.
OBSERVATION_FIELDS = ("eventTime", "volumeMeasurement", "transitPaths", "columnEvidence", "originDatasets")
_SUBJECTS = {
    "provider": "provider_id = %(provider)s",
    "consumer": "consumer_id = %(consumer)s",
    "dataset": "dataset_namespace = %(namespace)s AND dataset_name = %(name)s",
}


def _instant(value, name):
    try:
        return Instant.parse(value)
    except (ValueError, OverflowError, OSError) as error:
        raise ServiceError(422, "invalid_period", f"{name} must be an RFC 3339 time with an offset",
                           path=f"/{name}") from error


def period(store, at=None, since=None):
    """The time a register is read at, and the start of its period."""
    end = _instant(at, "at") if at is not None else Instant.parse(store.clock().isoformat())
    start = _instant(since, "since") if since is not None else max(EARLIEST, end.minus(DEFAULT_PERIOD_SECONDS))
    if start >= end:
        raise ServiceError(422, "invalid_period", "The period must start before it ends", path="/since")
    return end, start


def observation_evidence(data, namespace, name, columns_read):
    """What one observation's column evidence shows it read: how complete the evidence is, its basis and the
    attribute names. Evidence that may not show every attribute read is incomplete, as M8 counts it."""
    found = column_basis(data, namespace, name, columns_read)
    if isinstance(found, str):
        return found, None, ()
    basis, attributes, flags, _ = found
    if flags.get("lineageOmitsDataset"):
        status = LINEAGE_OMITS_DATASET
    elif flags.get("lineageIncomplete"):
        status = INCOMPLETE
    else:
        status = COMPLETE
    return status, basis, tuple(item["name"] for item in attributes)


def _path_endpoints(edge, observations):
    """Each endpoint an edge's transit paths name, but the edge's own: where legs meet, and the legs' jobs."""
    found = set()
    for data in observations:
        for path in data.get("transitPaths", []):
            for leg in path["legs"]:
                found.update((leg["providerId"], leg["consumerId"], leg["jobEndpointId"]))
    return found - set(edge[:2])


def _cadence(instants):
    """The median gap between distinct delivery times, as M12 measures cadence, shown however few it rests on."""
    result = {"deliveries": len(instants), "gaps": max(0, len(instants) - 1)}
    if len(instants) > 1:
        result["medianSeconds"] = _number(statistics.median(
            after.seconds_since(before) for before, after in zip(instants, instants[1:])))
    return result


def _volume(observations):
    """The range of delivery measurements, as M12 measures volume, shown however few it rests on."""
    measurements = [data["volumeMeasurement"] for data in observations if "volumeMeasurement" in data]
    delivery = [item for item in measurements if item["basis"] == "delivery"]
    unit = "rows" if delivery and all("rows" in item["quantities"] for item in delivery) else "bytes"
    values = [item["quantities"][unit] for item in delivery if unit in item["quantities"]]
    result = {"measurements": len(values), "otherBases": len(measurements) - len(delivery)}
    if values:
        result.update(unit=unit, min=min(values), max=max(values))
    return result


def _agreement(revision, at):
    """The revision that decides an edge at `at`, as a register shows it."""
    document = revision.as_of(at)
    data = revision.data
    result = {"agreementId": revision.identity[0], "revisionId": revision.identity[1], "status": document["status"],
              "purpose": data["purpose"], "validFrom": data["validFrom"],
              "proposalReceiptId": data["proposal"]["receiptId"]}
    for key in ("validTo", "effectiveFrom", "effectiveTo"):
        if key in document:
            result[key] = document[key]
    if "activation" in data:
        result["activationReceiptId"] = data["activation"]["receiptId"]
    if data.get("permittedAttributes"):
        result["permittedAttributes"] = data["permittedAttributes"]
    if "origin" in data:
        result["origin"] = origin_summary(data["origin"])
    return result


def deciding_revision(revisions, at):
    """The revision that decides an edge at `at`: the one active then, else the one that lapsed last, else the next
    scheduled. A proposal that awaits activation decides nothing."""
    current, previous = _authority(revisions, at)
    if current or previous:
        return current or previous
    scheduled = [revision for revision in revisions if revision.interval[0] is not None and at < revision.interval[0]]
    return min(scheduled, key=lambda revision: (revision.interval[0], revision.identity), default=None)


class Register:
    """What registers read at one checkpoint, time and period. Lookups are cached for the read."""

    def __init__(self, cursor, checkpoint, at, since, settings):
        self.cursor, self.checkpoint, self.at, self.since, self.settings = cursor, checkpoint, at, since, settings
        self.aliases = load_aliases(cursor, checkpoint)
        self.revisions = [project_revision(revision, self.aliases) for revision in load_revisions(cursor, checkpoint)]
        self.by_endpoints = defaultdict(list)
        for revision in self.revisions:
            self.by_endpoints[revision.endpoints].append(revision)
        self._bounds, self._known, self._endpoints = {}, {}, {}
        self._classifier = self._scopes = self._versions = self._superseded = None

    def canonical(self, endpoint):
        return canonical(endpoint, self.aliases)

    # Edges

    def edges(self, subject, parameters, strength="confirmed"):
        """Each edge with an observation of this strength for the subject, read one edge at a time from the
        subject's index, so a busy edge costs no more than a quiet one."""
        condition = _SUBJECTS[subject]
        rows = self.cursor.execute(f"""
            WITH RECURSIVE edge (key) AS (
                (SELECT edge_key FROM graph_observation WHERE {condition} AND strength = %(strength)s
                  ORDER BY edge_key LIMIT 1)
              UNION ALL
                SELECT (SELECT candidate.edge_key FROM graph_observation candidate
                         WHERE {condition} AND candidate.strength = %(strength)s AND candidate.edge_key > edge.key
                         ORDER BY candidate.edge_key LIMIT 1)
                  FROM edge WHERE edge.key IS NOT NULL
            )
            SELECT o.edge_key, o.provider_id, o.consumer_id, o.dataset_namespace, o.dataset_name
              FROM edge CROSS JOIN LATERAL (
                  SELECT * FROM graph_observation WHERE {condition} AND strength = %(strength)s AND edge_key = edge.key
                   LIMIT 1) o
             WHERE edge.key IS NOT NULL""", {**parameters, "strength": strength}).fetchall()
        return {(row["provider_id"], row["consumer_id"], row["dataset_namespace"], row["dataset_name"]): row["edge_key"]
                for row in rows}

    def bounds(self, edges):
        """Each edge's first and last confirmed observation before `at`. An edge with none before it has no entry."""
        wanted = [stable_key(*edge) for edge in edges if stable_key(*edge) not in self._bounds]
        if wanted:
            for key in wanted:
                self._bounds[key] = None
            for row in self.cursor.execute(
                """SELECT k.key, f.data ->> 'eventTime' AS first, l.data ->> 'eventTime' AS last,
                          l.data -> 'transitPaths' AS paths
                     FROM unnest(%(keys)s::text[]) AS k (key)
                     JOIN LATERAL (
                         SELECT data FROM graph_observation
                          WHERE edge_key = k.key AND strength = 'confirmed'
                            AND (event_second, event_fraction) < (%(second)s, %(fraction)s)
                          ORDER BY event_second, event_fraction LIMIT 1) f ON true
                     JOIN LATERAL (
                         SELECT data FROM graph_observation
                          WHERE edge_key = k.key AND strength = 'confirmed'
                            AND (event_second, event_fraction) < (%(second)s, %(fraction)s)
                          ORDER BY event_second DESC, event_fraction DESC LIMIT 1) l ON true""",
                {"keys": wanted, "second": self.at.second, "fraction": self.at.fraction},
            ):
                self._bounds[row["key"]] = (row["first"], row["last"], row["paths"] or [])
        return {edge: self._bounds[stable_key(*edge)] for edge in edges if self._bounds[stable_key(*edge)]}

    def moved(self, subject, parameters):
        """The subject's confirmed edges with movement before `at`."""
        edges = self.edges(subject, parameters)
        return set(self.bounds(edges))

    def known(self, provider):
        """The datasets a provider moved, confirmed, before `at`, which a wildcard selector can name."""
        if provider not in self._known:
            self._known[provider] = {edge[2:] for edge in self.moved("provider", {"provider": provider})}
        return self._known[provider]

    def declared(self, keep, *, known=None):
        """The edges revisions active at `at` name, among those `keep` accepts: each exact selector's dataset, and
        each dataset of the provider's confirmed movement before `at` that a wildcard selector matches. `keep` sees
        a revision's endpoints and the selector's namespace."""
        edges = set()
        for revision in self.revisions:
            if not revision.active(self.at):
                continue
            provider, consumer = revision.endpoints
            for selector in revision.data["selectors"]:
                namespace, name = selector["namespace"], selector["name"]
                if not keep(provider, consumer, namespace, None):
                    continue
                if name.endswith("*"):
                    datasets = known(provider) if known else self.known(provider)
                    matches = [(ns, value) for ns, value in datasets if ns == namespace and selector_matches(name, value)]
                else:
                    matches = [(namespace, name)]
                edges.update(edge for edge in ((provider, consumer, ns, value) for ns, value in matches) if keep(*edge))
        return edges

    def matching(self, edge):
        return [revision for revision in self.by_endpoints[edge[:2]] if revision.matches(*edge[2:])]

    # Registry lookups

    @property
    def classifier(self):
        if self._classifier is None:
            self._classifier = load_classification_resolver(self.cursor, self.checkpoint, self.aliases, self.revisions)
        return self._classifier

    @property
    def scopes(self):
        if self._scopes is None:
            self._scopes = load_coverage(self.cursor, self.checkpoint, self.at, self.aliases)
        return self._scopes

    def versions(self, provider, kind, identifier):
        """A contract's registered versions, newest first, after aliases."""
        if self._versions is None:
            found = defaultdict(dict)
            for row in self.cursor.execute(
                """SELECT provider_id, contract_type, contract_id, contract_version, position, receipt_id
                     FROM projection_contract ORDER BY position"""
            ):
                found[self.canonical(row["provider_id"]), row["contract_type"], row["contract_id"]].setdefault(
                    row["contract_version"], _Registered(row["contract_version"], row["position"], str(row["receipt_id"])))
            self._versions = {key: _newest_first(value.values()) for key, value in found.items()}
        return self._versions.get((provider, kind, identifier), [])

    def superseded(self, provider, kind, identifier):
        """A contract's versions superseded by `at`, each with its first supersession recorded."""
        if self._superseded is None:
            self._superseded = defaultdict(dict)
            for row in self.cursor.execute(
                "SELECT data FROM contract_supersession WHERE position <= %s ORDER BY position", (self.checkpoint,)
            ):
                data = row["data"]
                if Instant.parse(data["effectiveAt"]) <= self.at:
                    self._superseded[self.canonical(data["providerId"]), data["type"], data["id"]].setdefault(
                        data["version"], data)
        return self._superseded.get((provider, kind, identifier), {})

    def pin(self, provider, reference):
        """A contract reference on a revision, and its status as the adoption view gives it. A reference to a
        contract with no registered versions, such as a data sharing agreement, is cited by reference."""
        result = {key: reference[key] for key in ("type", "id", "version", "versionRange", "location", "digest")
                  if key in reference}
        versions = [item.version for item in self.versions(provider, reference["type"], reference["id"])]
        superseded = self.superseded(provider, reference["type"], reference["id"])
        if not versions:
            return {**result, "status": "by_reference", "registeredVersions": []}
        result["registeredVersions"] = [version for version in versions if _within(reference, version)]
        if "version" in reference:
            record = superseded.get(reference["version"])
            if record is not None:
                return {**result, "status": "superseded",
                        "supersession": {"effectiveAt": record["effectiveAt"], "receiptId": record["receiptId"]}}
            return {**result, "status": "current" if result["registeredVersions"] else "unregistered"}
        result["status"] = "range"
        if within := sorted(version for version in superseded if _within(reference, version)):
            result["supersededVersions"] = within
        return result

    def endpoints(self, identities):
        """Each endpoint's record in the graph, with its party."""
        wanted = sorted({identity for identity in identities if identity not in self._endpoints})
        if wanted:
            parties = endpoint_parties(self.cursor, wanted)
            for row in self.cursor.execute("SELECT endpoint_id, data FROM graph_endpoint WHERE endpoint_id = ANY(%s)",
                                           (wanted,)):
                data = row["data"]
                record = {"endpointId": row["endpoint_id"], "environment": data.get("environment"),
                          "registered": data.get("registered", False)}
                for key in ("endpointType", "partyId", "transit", "direction", "counterparty"):
                    if key in data:
                        record[key] = data[key]
                if parties.get(row["endpoint_id"]):
                    record["partyId"] = parties[row["endpoint_id"]]
                self._endpoints[row["endpoint_id"]] = record
        return {identity: self._endpoints.get(identity) for identity in identities}

    def transit_endpoints(self, edge, observations):
        """The transit endpoints an edge's paths passed through: the endpoints its legs meet at, and its legs' jobs
        that are transit endpoints."""
        named = _path_endpoints(edge, observations)
        meeting = {leg["providerId"] for data in observations for path in data.get("transitPaths", [])
                   for leg in path["legs"][1:]} - set(edge[:2])
        records = self.endpoints(sorted(named))
        return sorted(endpoint for endpoint in named
                      if endpoint in meeting or (records[endpoint] or {}).get("transit"))

    # Rows

    def period_observations(self, edges, strength="confirmed", condition=None, parameters=None):
        """The period's observations of each edge, in event order, each with the fields in OBSERVATION_FIELDS."""
        if not edges:
            return {}
        keys = {stable_key(*edge): edge for edge in edges}
        if strength == "confirmed":
            where, values = "edge_key = ANY(%(keys)s)", {}
        else:
            # Inferred observations have no edge index of their own, so they are read through the subject's.
            where, values = f"{condition} AND edge_key = ANY(%(keys)s)", parameters
        found = defaultdict(list)
        for row in self.cursor.execute(
            f"""SELECT edge_key, event_second, event_fraction,
                       (SELECT jsonb_object_agg(field.key, field.value) FROM jsonb_each(data) field
                         WHERE field.key = ANY(%(fields)s)) AS data
                  FROM graph_observation
                 WHERE {where} AND strength = %(strength)s
                   AND (event_second, event_fraction) >= (%(since_second)s, %(since_fraction)s)
                   AND (event_second, event_fraction) < (%(at_second)s, %(at_fraction)s)
                 ORDER BY edge_key, event_second, event_fraction, run_key, delivery_key""",
            {**values, "keys": sorted(keys), "strength": strength, "since_second": self.since.second,
             "since_fraction": self.since.fraction, "at_second": self.at.second, "at_fraction": self.at.fraction,
             "fields": list(OBSERVATION_FIELDS)},
        ):
            found[keys[row["edge_key"]]].append(row)
        return found

    def rows(self, edges):
        """The register's rows for these edges, in the order given."""
        bounds = self.bounds(edges)
        observed = self.period_observations(edges)
        columns_read = load_columns_read(self.cursor, self.checkpoint,
                                         [row for rows in observed.values() for row in rows])
        records = self.endpoints([endpoint for edge in edges for endpoint in edge[:2]])
        return [self.row(edge, bounds.get(edge), observed.get(edge, []), columns_read, records) for edge in edges]

    def row(self, edge, bounds, observations, columns_read, records):
        provider, consumer, namespace, name = edge
        matching = self.matching(edge)
        deciding = deciding_revision(matching, self.at)
        provider_record, consumer_record = records[provider], records[consumer]
        result = {
            "edge": {**edge_document(edge), "providerEnvironment": (provider_record or {}).get("environment"),
                     "consumerEnvironment": (consumer_record or {}).get("environment")},
            "provider": provider_record, "consumer": consumer_record,
            "agreement": _agreement(deciding, self.at) if deciding else None,
        }
        if deciding is None or not deciding.active(self.at):
            pending = sorted((revision for revision in matching if "activation" not in revision.data),
                             key=lambda revision: revision.data["proposal"]["checkpoint"])
            if pending:
                result["pendingProposals"] = [_pending(revision) for revision in pending]
        result["contractPins"] = [self.pin(provider, reference)
                                  for reference in (deciding.data.get("contractRefs", []) if deciding else [])]
        data = [row["data"] for row in observations]
        instants = sorted({Instant(row["event_second"], row["event_fraction"]) for row in observations})
        movement = {"observations": len(observations), "cadence": _cadence(instants), "volume": _volume(data)}
        if bounds:
            movement.update(firstEventTime=bounds[0], lastEventTime=bounds[1])
        result["movement"] = movement
        result["attributes"] = self.attributes(observations, namespace, name, columns_read)
        result["classification"] = self.classifier.resolve(provider, namespace, name)
        current, previous = _authority(matching, self.at)
        context = [monitor for monitor in self.scopes.values() if monitor.matches(edge)]
        result["coverage"] = edge_completeness(context, edge, self.at,
                                               cadence_window(current or previous, self.settings)).status
        paths = [*data, {"transitPaths": bounds[2]}] if bounds else data
        if transit := self.transit_endpoints(edge, paths):
            result["transitEndpointIds"] = transit
        result["evidence"] = "confirmed" if bounds else "declared"
        return result

    def attributes(self, observations, namespace, name, columns_read):
        """The attributes the period's column evidence shows were read, each with its last read and bases, and how
        many observations had each kind of evidence."""
        read, counts = {}, dict.fromkeys(EVIDENCE_ORDER, 0)
        for row in observations:
            status, basis, names = observation_evidence(row["data"], namespace, name, columns_read)
            counts[status] += 1
            for attribute in names:
                entry = read.setdefault(attribute, {"name": attribute, "lastRead": row["data"]["eventTime"],
                                                    "bases": set()})
                entry["lastRead"] = row["data"]["eventTime"]
                entry["bases"].add(basis)
        return {"read": [{**read[key], "bases": sorted(read[key]["bases"])} for key in sorted(read)],
                "observations": {"total": len(observations), "complete": counts[COMPLETE],
                                 "lineageIncomplete": counts[INCOMPLETE],
                                 "lineageOmitsDataset": counts[LINEAGE_OMITS_DATASET],
                                 "noColumnEvidence": counts[NO_COLUMN_EVIDENCE]}}

    def inferred(self, edges, subject, parameters):
        """Inferred edges, listed apart: what could have reached a consumer, not what did."""
        if not edges:
            return []
        observed = self.period_observations(edges, "inferred", _SUBJECTS[subject], parameters)
        last = {row["edge_key"]: row for row in self.cursor.execute(
            f"""SELECT DISTINCT ON (edge_key) edge_key, data ->> 'eventTime' AS event_time FROM graph_observation
                 WHERE {_SUBJECTS[subject]} AND strength = 'inferred' AND edge_key = ANY(%(keys)s)
                   AND (event_second, event_fraction) < (%(second)s, %(fraction)s)
                 ORDER BY edge_key, event_second DESC, event_fraction DESC""",
            {**parameters, "keys": sorted(stable_key(*edge) for edge in edges), "second": self.at.second,
             "fraction": self.at.fraction})}
        records = self.endpoints([endpoint for edge in edges for endpoint in edge[:2]])
        result = []
        for edge in sorted(edges):
            key = stable_key(*edge)
            if key not in last:
                continue
            data = [row["data"] for row in observed.get(edge, [])]
            reasons = sorted({reason for item in data for path in item.get("transitPaths", [])
                              for reason in path.get("reasons", [])})
            item = {"edge": {**edge_document(edge), "providerEnvironment": (records[edge[0]] or {}).get("environment"),
                             "consumerEnvironment": (records[edge[1]] or {}).get("environment")},
                    "observations": len(data), "lastEventTime": last[key]["event_time"], "reasons": reasons,
                    "classification": self.classifier.resolve(edge[0], edge[2], edge[3])}
            if transit := self.transit_endpoints(edge, data):
                item["transitEndpointIds"] = transit
            result.append(item)
        return result


def settings(store):
    return {"defaultLookbackSeconds": DEFAULT_PERIOD_SECONDS, **store.report_settings}


# Subjects


def _subject(params):
    """One subject: a dataset, with an optional provider, an endpoint in a role, or a contract."""
    given = {key for key, value in params.items() if value is not None}

    def refuse(message, path):
        raise ServiceError(422, "invalid_subject", message, path=path)

    if "endpointId" in given:
        if given - {"endpointId", "role"}:
            refuse("An endpoint subject takes only endpointId and role", "/" + sorted(given - {"endpointId", "role"})[0])
        if "role" not in given:
            refuse("An endpoint subject needs role: provider or consumer", "/role")
        return "endpoint"
    if "role" in given:
        refuse("role needs an endpointId", "/endpointId")
    if given & {"type", "id"}:
        if given & {"namespace", "name"}:
            refuse("Choose a dataset or a contract, not both", "/namespace")
        for key in ("providerId", "type", "id"):
            if key not in given:
                refuse("A contract subject needs providerId, type and id", f"/{key}")
        return "contract"
    if given & {"namespace", "name"}:
        for key in ("namespace", "name"):
            if key not in given:
                refuse("A dataset subject needs namespace and name", f"/{key}")
        return "dataset"
    refuse("Name a dataset, an endpoint or a contract", "/namespace")


def _scope(kind, params, at, since):
    return json.dumps([kind, *(params.get(key) for key in ("namespace", "name", "providerId", "endpointId", "role",
                                                            "type", "id")), at.isoformat(), since.isoformat()])


def _cursor_period(after):
    """The time and period start a register cursor was issued for. _after checks the rest of it."""
    try:
        _, at, since, *_ = json.loads(b64decode(after, altchars=b"-_", validate=True))
        if type(at) is not str or type(since) is not str:
            raise ValueError
    except (TypeError, ValueError, binascii.Error) as error:
        raise ServiceError(422, "invalid_cursor", "Cursor does not match this graph query") from error
    return at, since


def consumer_register(register, kind, params):
    """The subject's document, its rows' edges, sorted, and its inferred edges."""
    cursor = register.cursor
    if kind == "endpoint":
        endpoint = register.canonical(params["endpointId"])
        record = register.endpoints([endpoint])[endpoint]
        if record is None:
            raise ServiceError(404, "endpoint_not_found", "The endpoint has no record in the graph at this checkpoint")
        role = params["role"]
        parameters = {role: endpoint}
        confirmed = register.moved(role, parameters)
        index = 0 if role == "provider" else 1
        known = None
        if role == "provider":
            datasets = {edge[2:] for edge in confirmed}
            known = lambda provider: datasets  # noqa: E731 - the subject's own movement
        declared = register.declared(lambda *edge: edge[index] == endpoint, known=known)
        subject = {"kind": "endpoint", "endpointId": endpoint, "role": role, "endpoint": record}
        inferred = set(register.edges(role, parameters, "inferred"))
        inferred_subject = (role, parameters)
    elif kind == "dataset":
        namespace, name = params["namespace"], params["name"]
        provider = register.canonical(params["providerId"]) if params.get("providerId") else None
        parameters = {"namespace": namespace, "name": name}
        confirmed = {edge for edge in register.moved("dataset", parameters) if provider in (None, edge[0])}
        movers = {edge[0] for edge in confirmed}

        def keep(edge_provider, consumer, ns, value):
            return (provider in (None, edge_provider) and ns == namespace and value in (None, name))

        declared = register.declared(keep, known=lambda edge_provider: {(namespace, name)} if edge_provider in movers
                                     else set())
        inferred = {edge for edge in register.edges("dataset", parameters, "inferred") if provider in (None, edge[0])}
        inferred_subject = ("dataset", parameters)
        if not (confirmed or declared or inferred) and not _dataset_known(register, namespace, name):
            raise ServiceError(404, "dataset_not_found", "No observation, agreement or contract names the dataset")
        subject = {"kind": "dataset", "dataset": {"namespace": namespace, "name": name}}
        if provider:
            subject["providerId"] = provider
        providers = sorted({edge[0] for edge in (*confirmed, *declared, *inferred)} | ({provider} if provider else set()))
        subject["providers"] = [{"providerId": item, "classification": register.classifier.resolve(item, namespace, name)}
                                for item in providers]
    else:
        provider = register.canonical(params["providerId"])
        contract_type, identifier = params["type"], params["id"]
        described = described_datasets(cursor, register.aliases, register.revisions, provider, contract_type, identifier)
        citing = [revision for revision in register.revisions if revision.endpoints[0] == provider and any(
            (item["type"], item["id"]) == (contract_type, identifier) for item in revision.data.get("contractRefs", []))]
        versions = register.versions(provider, contract_type, identifier)
        if not versions and not citing:
            raise ServiceError(404, "contract_not_found", "No registered version or agreement names the contract")
        parameters = {"provider": provider}
        moved = register.moved("provider", parameters)
        datasets = {edge[2:] for edge in moved}
        confirmed = {edge for edge in moved if edge[2:] in described}
        active = {revision.identity for revision in citing if revision.active(register.at)}

        def keep(edge_provider, consumer, ns, value):
            return edge_provider == provider

        declared = {edge for edge in register.declared(keep, known=lambda _: datasets)
                    if edge[2:] in described or any(revision.identity in active and revision.matches(*edge[2:])
                                                     for revision in register.by_endpoints[edge[:2]])}
        inferred = {edge for edge in register.edges("provider", parameters, "inferred") if edge[2:] in described}
        inferred_subject = ("provider", parameters)
        subject = {"kind": "contract", "providerId": provider, "type": contract_type, "id": identifier,
                   "registeredVersions": [item.version for item in versions],
                   "datasets": [{"dataset": {"namespace": ns, "name": value},
                                 "contractDatasets": [{"version": item.version, "contractDataset": item.dataset["name"],
                                                       "join": item.join} for item in described[ns, value]]}
                                for ns, value in sorted(described)]}
    edges = sorted(confirmed | declared)
    return subject, edges, sorted(inferred - set(edges)), inferred_subject


def _dataset_known(register, namespace, name):
    cursor = register.cursor
    if cursor.execute("SELECT 1 FROM graph_observation WHERE dataset_namespace = %s AND dataset_name = %s LIMIT 1",
                      (namespace, name)).fetchone():
        return True
    if any(revision.matches(namespace, name) for revision in register.revisions):
        return True
    return cursor.execute("SELECT 1 FROM projection_contract_dataset WHERE namespace = %s AND name = %s LIMIT 1",
                          (namespace, name)).fetchone() is not None


def within_limit(count, limit):
    """Refuse a whole register that holds more rows than an export may."""
    if limit is not None and count > limit:
        raise ServiceError(422, "export_too_large", f"The register holds {count} rows, more than an export's {limit}. "
                           "Export a narrower subject, or read the register a page at a time")


def read_consumers(store, params, at=None, since=None, minimum=None, after=None, *, limit=None):
    """The consumer register for one subject, a page of rows at a time. Inferred edges come with the first page. With a
    limit, the whole register in one document, refused when it holds more rows than the limit."""
    kind = _subject(params)
    if after is not None:
        cursor_at, cursor_since = _cursor_period(after)
        at, since = at or cursor_at, since or cursor_since
    end, start = period(store, at, since)
    scope = _scope(kind, params, end, start)
    key = _after(after, "consumers", scope)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        register = Register(cursor, checkpoint, end, start, settings(store))
        subject, edges, inferred, inferred_subject = consumer_register(register, kind, params)
        following = [edge for edge in edges if key is None or list(edge) > key[2:]]
        within_limit(len(edges), limit)
        page = following if limit is not None else following[:query._PAGE_SIZE]
        result = {"checkpoint": checkpoint, "at": end.isoformat(), "since": start.isoformat(), "subject": subject,
                  "count": len(edges), "items": register.rows(page)}
        if key is None:
            result["inferred"] = register.inferred(inferred, *inferred_subject)
            within_limit(len(edges) + len(result["inferred"]), limit)
    if len(following) > len(page):
        result["cursor"] = _cursor("consumers", scope, [end.isoformat(), start.isoformat(), *page[-1]])
    return result


# The external transfer register


def _descending(time):
    """A sort key that orders times newest first: the second negated, and each digit of the fraction complemented,
    ended by a mark that sorts after every digit, so a shorter fraction, which is earlier, sorts later."""
    instant = Instant.parse(time)
    return -instant.second, "".join(str(9 - int(digit)) for digit in instant.fraction) + "~"


def _transfer_key(row):
    direction = 0 if row["direction"] == "outbound" else 1
    active = 0 if row["authority"]["agreement"] is None or row["authority"]["agreement"]["status"] != "active" else 1
    edge = row["edge"]
    return [direction, -row["classification"]["rank"], active, *_descending(row["movement"]["lastEventTime"]),
            edge["providerId"], edge["consumerId"], edge["dataset"]["namespace"], edge["dataset"]["name"]]


def transfer_rows(register):
    """Every confirmed edge whose provider or consumer is a boundary endpoint, across environments, in the register's
    order: outbound first, then the most sensitive, then those without an active agreement, then the most recent."""
    boundaries = [row["endpoint_id"] for row in register.cursor.execute(
        "SELECT endpoint_id FROM graph_endpoint WHERE data ->> 'endpointType' = 'boundary' ORDER BY endpoint_id")]
    edges = set()
    for boundary in boundaries:
        edges |= register.moved("provider", {"provider": boundary})
        edges |= register.moved("consumer", {"consumer": boundary})
    edges = sorted(edges)
    rows = register.rows(edges)
    environments = [(*edge, row["edge"]["providerEnvironment"], row["edge"]["consumerEnvironment"])
                    for edge, row in zip(edges, rows, strict=True)]
    found = report_rows(register.cursor, [item for item in environments if None not in item[4:]])
    result = []
    for edge, row, key in zip(edges, rows, environments, strict=True):
        boundary, internal = (row["consumer"], row["provider"]) if edge[1] in boundaries else (row["provider"],
                                                                                              row["consumer"])
        finding = {"report": None}
        if report := found.get(key):
            finding = {"report": {"reportId": report["report_id"], "reportEnd": report["report_end"],
                                  "issuedAt": _time(report["issued_at"])},
                       "primary": report["row"]["primary"], "findings": report["row"]["findings"]}
        item = {"direction": boundary["direction"], "counterparty": boundary["counterparty"], "boundary": boundary,
                "internal": internal, "edge": row["edge"], "classification": row["classification"],
                "authority": {"agreement": row["agreement"], "contractReferences": row["contractPins"]},
                "movement": row["movement"], "finding": finding}
        if "pendingProposals" in row:
            item["authority"]["pendingProposals"] = row["pendingProposals"]
        if "transitEndpointIds" in row:
            item["transitEndpointIds"] = row["transitEndpointIds"]
        result.append(item)
    return sorted(result, key=_transfer_key)


def read_transfers(store, direction=None, at=None, since=None, minimum=None, after=None, *, limit=None):
    """The external transfer register, a page of rows at a time. With a limit, the whole register in one document,
    refused when it holds more rows than the limit."""
    if after is not None:
        cursor_at, cursor_since = _cursor_period(after)
        at, since = at or cursor_at, since or cursor_since
    end, start = period(store, at, since)
    scope = json.dumps(["transfers", direction, end.isoformat(), start.isoformat()])
    key = _after(after, "transfers", scope)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        register = Register(cursor, checkpoint, end, start, settings(store))
        rows = [row for row in transfer_rows(register) if direction in (None, row["direction"])]
    following = [row for row in rows if key is None or _transfer_key(row) > key[2:]]
    within_limit(len(rows), limit)
    page = following if limit is not None else following[:query._PAGE_SIZE]
    result = {"checkpoint": checkpoint, "at": end.isoformat(), "since": start.isoformat(), "count": len(rows),
              "items": page}
    if direction is not None:
        result["direction"] = direction
    if len(following) > len(page):
        result["cursor"] = _cursor("transfers", scope, [end.isoformat(), start.isoformat(), *_transfer_key(page[-1])])
    return result
