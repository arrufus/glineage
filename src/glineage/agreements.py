"""Agreement command contracts, effective intervals and registry mutations."""

from dataclasses import dataclass
from functools import cached_property
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, FiniteFloat, StringConstraints, model_validator
from psycopg.types.json import Jsonb
from semver import Version

from .aliases import canonical, load_aliases
from .models import (
    Identifier, InputModel, Instant, Namespace, NameScope, ServiceError, Timestamp, _postgres_text, selector_matches,
    stable_key,
)


class VersionRange(InputModel):
    min: Identifier
    max: Identifier

    @model_validator(mode="after")
    def order_versions(self):
        if Version.parse(self.min) > Version.parse(self.max):
            raise ValueError("Version range minimum must precede its maximum")
        return self


class ContractDatasetMapping(InputModel):
    """Join one contract dataset to the OpenLineage dataset producers emit, where the contract cannot say it."""

    contractDataset: Identifier
    namespace: Namespace
    name: Annotated[str, StringConstraints(min_length=1, max_length=2048), AfterValidator(_postgres_text)]


class ContractReference(InputModel):
    type: Identifier
    id: Identifier
    version: Identifier | None = None
    versionRange: VersionRange | None = None
    location: Identifier | None = None
    digest: Identifier | None = None
    # Optional, so references written before M7 keep exactly their stored shape.
    datasets: Annotated[list[ContractDatasetMapping], Field(min_length=1)] | None = None

    @model_validator(mode="after")
    def one_version_constraint(self):
        if (self.version is None) == (self.versionRange is None):
            raise ValueError("Choose either a literal version or a closed version range")
        names = [item.contractDataset for item in self.datasets or []]
        if len(set(names)) != len(names):
            raise ValueError("Each contract dataset can be mapped once in a reference")
        return self


class VolumeLimits(InputModel):
    unit: Literal["rows", "bytes"]
    basis: Literal["delivery", "interval"]
    min: Annotated[int, Field(ge=0)]
    max: Annotated[int, Field(ge=0)]
    tolerance: Annotated[int, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def order_limits(self):
        if self.min > self.max:
            raise ValueError("Volume minimum must not exceed its maximum")
        return self


class EvidenceOrigin(InputModel):
    """A proposal drafted from an issued report's undeclared flow. The registry drafts again and keeps its draft."""

    kind: Literal["evidence"]
    reportId: Identifier
    draftId: Identifier


def origin_summary(origin):
    """An origin as report rows show it: what it cites, without the registry's copy of the draft."""
    return {key: value for key, value in origin.items() if key != "draft"}


class Proposal(InputModel):
    agreementId: Identifier
    revisionId: Identifier
    providerId: Identifier
    consumerId: Identifier
    purpose: Identifier
    selectors: Annotated[list[NameScope], Field(min_length=1)]
    validFrom: Timestamp
    validTo: Timestamp | None = None
    cadenceSeconds: Annotated[int, Field(gt=0)] | None = None
    cadenceTolerance: Annotated[FiniteFloat, Field(ge=0)] | None = None
    volumeLimits: VolumeLimits | None = None
    permittedAttributes: list[Identifier] = Field(default_factory=list)
    contractRefs: list[ContractReference] = Field(default_factory=list)
    # Only an evidence origin can be sent. An import records its own, in the import command.
    origin: EvidenceOrigin | None = None

    @model_validator(mode="after")
    def validate_terms(self):
        if self.providerId == self.consumerId:
            raise ValueError("Provider and consumer must identify different endpoints")
        if self.validTo and Instant.parse(self.validTo) <= Instant.parse(self.validFrom):
            raise ValueError("Validity end must follow validity start")
        return self


class Transition(InputModel):
    agreementId: Identifier
    revisionId: Identifier
    effectiveAt: Timestamp | None = None


class Amendment(Transition):
    expectedPredecessorRevisionId: Identifier


class Supersession(InputModel):
    providerId: Identifier
    type: Identifier
    id: Identifier
    version: Identifier
    effectiveAt: Timestamp | None = None


AGREEMENT_MODELS = {
    "propose_agreement": Proposal,
    "activate_agreement": Transition,
    "amend_agreement": Amendment,
    "suspend_agreement": Transition,
    "terminate_agreement": Transition,
    "supersede_contract_version": Supersession,
}


def _value_at(data, key):
    return Instant.parse(data[key]) if key in data else None


@dataclass(frozen=True)
class Revision:
    data: dict
    projected_endpoints: tuple[str, str] | None = None

    @property
    def identity(self):
        return self.data["agreementId"], self.data["revisionId"]

    @property
    def endpoints(self):
        return self.projected_endpoints or (self.data["providerId"], self.data["consumerId"])

    @cached_property
    def interval(self):
        activation = self.data.get("activation")
        if activation is None:
            return None, None
        start = max(Instant.parse(self.data["validFrom"]), Instant.parse(activation["effectiveAt"]))
        bounds = [_value_at(self.data, "validTo")]
        bounds.extend(Instant.parse(item["effectiveAt"]) for item in self.data.get("closures", []))
        return start, min((bound for bound in bounds if bound is not None), default=None)

    def matches(self, namespace, name):
        return any(item["namespace"] == namespace and selector_matches(item["name"], name)
                   for item in self.data["selectors"])

    def active(self, at):
        start, end = self.interval
        return start is not None and start <= at and (end is None or at < end)

    def lapse(self, at):
        start, end = self.interval
        return end if start is not None and end is not None and start < end <= at else None

    def reference(self, *, lapsed=False):
        record = self.data["activation"]
        result = {"agreementId": self.identity[0], "revisionId": self.identity[1], "activationReceiptId": record["receiptId"]}
        if lapsed:
            end = self.interval[1]
            closing = next((item for item in self.data.get("closures", [])
                            if Instant.parse(item["effectiveAt"]) == end), None)
            result.update(lapsedAt=end.isoformat(), lapseReason=closing["status"] if closing else "expired")
            if closing:
                result["lapseReceiptId"] = closing["receiptId"]
        return result

    def as_of(self, at):
        start, end = self.interval
        result = {**self.data, "receivedAt": self.data["proposal"]["receivedAt"], "status": "proposed"}
        if start is not None:
            result["effectiveFrom"] = start.isoformat()
        if end is not None:
            # A revision closed before its validity started was never in effect: its interval is empty.
            result["effectiveTo"] = max(start, end).isoformat() if start is not None else end.isoformat()
        if self.active(at):
            result["status"] = "active"
        elif end is not None and end <= at:
            closures = [item for item in self.data.get("closures", []) if Instant.parse(item["effectiveAt"]) <= at]
            if closures:
                latest = max(closures, key=lambda item: (Instant.parse(item["effectiveAt"]), item["checkpoint"]))
                result["status"] = latest["status"]
            else:
                result["status"] = "expired"
        elif start is not None and at < start:
            result["status"] = "scheduled"
        return result


def load_revisions(cursor, checkpoint, agreement_id=None):
    rows = cursor.execute(
        """
        SELECT DISTINCT ON (agreement_id, revision_id) data
          FROM agreement_revision_state
         WHERE position <= %s AND (%s::text IS NULL OR agreement_id = %s)
         ORDER BY agreement_id, revision_id, position DESC
        """,
        (checkpoint, agreement_id, agreement_id),
    ).fetchall()
    return [Revision(row["data"]) for row in rows]


def _party(cursor, endpoint):
    row = cursor.execute("SELECT data ->> 'partyId' AS party FROM registry_endpoint WHERE endpoint_id = %s", (endpoint,)).fetchone()
    if not row:
        raise ServiceError(422, "unknown_endpoint", "Agreement refers to an unregistered endpoint")
    return row["party"]


def endpoint_parties(cursor, endpoint_ids):
    """Each endpoint's party. An endpoint registration never changes, so this holds at any checkpoint after it."""
    return {row["endpoint_id"]: row["party"] for row in cursor.execute(
        "SELECT endpoint_id, data ->> 'partyId' AS party FROM registry_endpoint WHERE endpoint_id = ANY(%s)",
        (sorted(set(endpoint_ids)),),
    )}


def with_parties(item, revision, parties):
    """An agreement read's party fields: the parties of the agreement's own endpoints, which authorize its commands.
    The endpoints themselves are shown after aliases, as reports show them."""
    return {**item, "providerPartyId": parties.get(revision.data["providerId"]),
            "consumerPartyId": parties.get(revision.data["consumerId"])}


def authorize_command(cursor, checkpoint, actor, kind, data):
    # Contract supersession and registration act for the provider, whose endpoint names the party.
    if kind in ("supersede_contract_version", "register_contract"):
        revisions = []
        parties = {_party(cursor, data["providerId"])}
    else:
        revisions = load_revisions(cursor, checkpoint, data["agreementId"])
        if kind == "propose_agreement":
            endpoints = revisions[0].endpoints if revisions else (data["providerId"], data["consumerId"])
            parties = {_party(cursor, endpoint) for endpoint in endpoints}
        else:
            if not revisions:
                raise ServiceError(404, "agreement_not_found", "Agreement was not found")
            parties = {_party(cursor, revisions[0].endpoints[0])}
    authorized = sorted(parties & actor.party_ids)
    if not authorized:
        raise ServiceError(403, "agreement_party_forbidden", "The principal lacks the required party authority")
    if kind == "propose_agreement" and revisions and revisions[0].endpoints != (data["providerId"], data["consumerId"]):
        raise ServiceError(409, "agreement_endpoints_conflict", "An agreement ID fixes its provider and consumer")
    return revisions, authorized


def _selectors_overlap(left, right):
    if left["namespace"] != right["namespace"]:
        return False
    a, b = left["name"], right["name"]
    if a.endswith("*") and b.endswith("*"):
        return a[:-1].startswith(b[:-1]) or b[:-1].startswith(a[:-1])
    return selector_matches(a, b) if a.endswith("*") else selector_matches(b, a)


def _overlap(successor, existing):
    start, end = successor.interval
    other_start, other_end = existing.interval
    return (start is not None and other_start is not None
            and (end is None or start < end and other_start < end)
            and (other_end is None or other_start < other_end and start < other_end)
            and any(_selectors_overlap(a, b) for a in successor.data["selectors"] for b in existing.data["selectors"]))


def _overlap_error(existing):
    return ServiceError(409, "agreement_overlap", "Another active agreement covers an intersecting selector and interval",
                        conflictingAgreementId=existing.identity[0], conflictingRevisionId=existing.identity[1])


def project_revision(revision, aliases):
    return Revision(revision.data, tuple(canonical(endpoint, aliases) for endpoint in revision.endpoints))


def _check_self_agreement(revision):
    start, end = revision.interval
    if start is not None and (end is None or start < end) and revision.endpoints[0] == revision.endpoints[1]:
        raise ServiceError(409, "agreement_self_edge", "Both parties would resolve to the same endpoint",
                           conflictingAgreementId=revision.identity[0])


def validate_alias_agreements(cursor, checkpoint, aliases):
    by_pair = {}
    for original in load_revisions(cursor, checkpoint):
        projected = project_revision(original, aliases)
        _check_self_agreement(projected)
        entries = by_pair.setdefault(projected.endpoints, [])
        for existing in entries:
            if existing.endpoints != original.endpoints and _overlap(original, existing):
                raise _overlap_error(existing)
        entries.append(original)


def _validate_overlap(cursor, checkpoint, successor, replacing):
    aliases = load_aliases(cursor, checkpoint)
    projected = project_revision(successor, aliases)
    _check_self_agreement(projected)
    for existing in load_revisions(cursor, checkpoint):
        if (existing.identity not in replacing and project_revision(existing, aliases).endpoints == projected.endpoints
                and _overlap(successor, existing)):
            raise _overlap_error(existing)


def contract_key(provider, contract):
    return stable_key(provider, contract["type"], contract["id"], contract["version"])


def persist_command(cursor, checkpoint, receipt, actor, parties, kind, data, revisions):
    provenance = {**receipt, "subject": actor.subject, "partyIds": parties}
    if kind == "supersede_contract_version":
        entry = {**data, **provenance, "effectiveAt": data.get("effectiveAt", receipt["receivedAt"])}
        result = cursor.execute(
            "INSERT INTO contract_supersession (contract_key, position, data) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (contract_key(data["providerId"], data), receipt["checkpoint"], Jsonb(entry)),
        )
        if not result.rowcount:
            raise ServiceError(409, "contract_already_superseded", "This provider already marked this contract version superseded")
        return

    by_id = {item.identity[1]: item for item in revisions}
    revision = by_id.get(data["revisionId"])
    if kind == "propose_agreement":
        if revision:
            raise ServiceError(409, "agreement_revision_exists", "Agreement revision already exists")
        _check_contract_mappings(cursor, data)
        changes = [{**data, "proposal": provenance}]
    else:
        if not revision:
            raise ServiceError(404, "agreement_revision_not_found", "Agreement revision was not found")
        activated = [item for item in revisions if "activation" in item.data]
        predecessor = max(activated, key=lambda item: item.data["activation"]["checkpoint"], default=None)
        event = {**provenance, "effectiveAt": data.get("effectiveAt", receipt["receivedAt"])}
        effective_at = Instant.parse(event["effectiveAt"])
        if kind in ("activate_agreement", "amend_agreement"):
            # Activation takes effect at receipt or earlier. A later start belongs in the revision's validFrom.
            if effective_at > Instant.parse(receipt["receivedAt"]):
                raise ServiceError(422, "future_effective_time",
                                   "Activation cannot take effect after its receipt time. Use validFrom to schedule a revision",
                                   path="/data/effectiveAt")
            changes = _activate(cursor, checkpoint, kind, data, revision, predecessor, event)
        else:
            if "activation" not in revision.data:
                raise ServiceError(409, "agreement_not_activated", "Transition requires an activated revision")
            if effective_at < Instant.parse(revision.data["activation"]["effectiveAt"]):
                raise ServiceError(422, "invalid_closure_time",
                                   "A suspension or termination cannot take effect before the revision's activation",
                                   path="/data/effectiveAt")
            status = "suspended" if kind == "suspend_agreement" else "terminated"
            closure = {**event, "status": status}
            closures = revision.data.get("closures", [])
            if any(item["status"] == "superseded" and Instant.parse(item["effectiveAt"]) <= Instant.parse(event["effectiveAt"])
                   for item in closures):
                raise ServiceError(409, "stale_predecessor", "The revision was superseded by the transition time")
            if any(item["status"] == status for item in closures):
                raise ServiceError(409, "agreement_already_closed", "This transition was already recorded")
            changes = [{**revision.data, "closures": [*closures, closure]}]

    cursor.executemany(
        "INSERT INTO agreement_revision_state (agreement_id, revision_id, position, data) VALUES (%s, %s, %s, %s)",
        [(item["agreementId"], item["revisionId"], receipt["checkpoint"], Jsonb(item)) for item in changes],
    )


def _within(reference, version):
    if "version" in reference:
        return reference["version"] == version
    bounds = reference["versionRange"]
    try:
        return Version.parse(bounds["min"]) <= Version.parse(version) <= Version.parse(bounds["max"])
    except ValueError:
        return False


def _registered_datasets(cursor, provider, reference):
    """Dataset names in the registered versions the reference covers, or None when it covers none yet."""
    rows = cursor.execute(
        """SELECT c.contract_version, jsonb_path_query_array(e.payload, '$.parsed.datasets[*].name') AS names
             FROM contract_document c JOIN ledger_entry e USING (position)
            WHERE c.provider_id = %s AND c.contract_type = %s AND c.contract_id = %s""",
        (provider, reference["type"], reference["id"]),
    ).fetchall()
    covered = [row["names"] for row in rows if _within(reference, row["contract_version"])]
    return {name for names in covered for name in names} if covered else None


def _check_contract_mappings(cursor, data):
    """A mapping names a dataset the agreement selects and, once a covered version is registered, one it defines.

    A registered version is checked so that a mistyped dataset fails at proposal. Under a version range the dataset
    may be absent from some versions, so it only needs to appear in one registered version the range covers.
    """
    proposed = Revision(data)
    for index, reference in enumerate(data.get("contractRefs", [])):
        mappings = reference.get("datasets", [])
        for number, mapping in enumerate(mappings):
            if not proposed.matches(mapping["namespace"], mapping["name"]):
                raise ServiceError(422, "contract_mapping_outside_selectors",
                                   "A contract dataset mapping must name a dataset the agreement selects",
                                   path=f"/data/contractRefs/{index}/datasets/{number}")
        registered = _registered_datasets(cursor, data["providerId"], reference) if mappings else None
        for number, mapping in enumerate(mappings):
            if registered is not None and mapping["contractDataset"] not in registered:
                raise ServiceError(422, "unknown_contract_dataset",
                                   "No registered version this reference covers defines this dataset",
                                   path=f"/data/contractRefs/{index}/datasets/{number}/contractDataset")


def _activate(cursor, checkpoint, kind, data, revision, predecessor, event):
    if kind == "activate_agreement" and predecessor is not None:
        raise ServiceError(409, "agreement_already_activated", "Further revisions must name their predecessor in an amendment")
    if kind == "amend_agreement" and (predecessor is None or predecessor.identity[1] != data["expectedPredecessorRevisionId"]):
        raise ServiceError(409, "stale_predecessor", "Amendment does not name the latest activated revision")
    if "activation" in revision.data:
        raise ServiceError(409, "agreement_revision_active", "The successor must be a proposed revision")

    successor = Revision({**revision.data, "activation": event})
    start, end = successor.interval
    if end is not None and start >= end:
        raise ServiceError(422, "empty_effective_interval", "Activation leaves no time within the revision validity")
    replacing = {revision.identity}
    changes = [successor.data]
    if predecessor:
        if start < predecessor.interval[0]:
            raise ServiceError(422, "invalid_amendment_time", "Successor cannot start before its predecessor starts")
        replacing.add(predecessor.identity)
        closure = {**event, "effectiveAt": start.isoformat(), "status": "superseded", "successorRevisionId": revision.identity[1]}
        changes.append({**predecessor.data, "closures": [*predecessor.data.get("closures", []), closure]})
    _validate_overlap(cursor, checkpoint, successor, replacing)
    return changes


def permits_contract(revision, claim):
    for reference in revision.data.get("contractRefs", []):
        if (reference["type"], reference["id"]) != (claim["type"], claim["id"]):
            continue
        if "version" in reference:
            if reference["version"] == claim["version"]:
                return True
            continue
        bounds = reference["versionRange"]
        try:
            version = Version.parse(claim["version"])
        except ValueError:
            continue
        if Version.parse(bounds["min"]) <= version <= Version.parse(bounds["max"]):
            return True
    return False
