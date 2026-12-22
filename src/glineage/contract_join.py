"""Join an observed dataset to the contract dataset that describes it, at a report's checkpoint.

For each contract reference on the agreement revision that covers an observation, the join chooses the registered
versions the reference covers. In each version it finds the contract dataset for the observed dataset: the one an
agreement mapping names or, without a mapping, the one whose OpenLineage identity the adapter derived. A reference
that can't be joined gives a reason, so a check can report it as unknown and never as conforming.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from semver import Version

from .agreements import _within
from .aliases import canonical


CONTRACT_NOT_REGISTERED = "contract_not_registered"
DATASET_NOT_JOINED = "dataset_not_joined"
JOIN_AMBIGUOUS = "join_ambiguous"
CONTRACT_DIGEST_MISMATCH = "contract_digest_mismatch"


@dataclass(frozen=True)
class RegisteredContract:
    type: str
    id: str
    version: str
    digest: str
    receipt_id: str
    parsed: dict

    def document(self):
        return {"type": self.type, "id": self.id, "version": self.version, "digest": self.digest,
                "receiptId": self.receipt_id, "adapter": self.parsed["adapter"]}


@dataclass(frozen=True)
class Candidate:
    """One registered version and the contract dataset in it that describes the observed dataset."""
    contract: RegisteredContract
    dataset: dict
    join: str  # "mapping" or "derived"

    def document(self):
        return {**self.contract.document(), "dataset": self.dataset["name"], "join": self.join}


@dataclass(frozen=True)
class Join:
    """The versions a reference can be checked against, highest first, or the reason it can't be joined."""
    candidates: tuple = ()
    reason: str | None = None
    detail: dict = field(default_factory=dict)


def _ordered(contracts):
    """Highest Semantic Versioning precedence first. Only a literal version, which is alone, can fail to parse."""
    if len(contracts) < 2:
        return list(contracts)
    return sorted(contracts, key=lambda contract: (Version.parse(contract.version), contract.version), reverse=True)


def _identities(dataset):
    return {(identity["namespace"], identity["name"]) for identity in dataset["identities"]}


class ContractCatalog:
    """The registered versions of the contracts some agreement revisions cite, keyed by canonical provider."""

    def __init__(self, versions):
        self._versions = versions
        self._joins = {}

    def join(self, provider, reference, namespace, name):
        versions = self._versions.get((provider, reference["type"], reference["id"]), {})
        covered = [contract for version, contract in versions.items() if _within(reference, version)]
        if not covered:
            return Join(reason=CONTRACT_NOT_REGISTERED)
        if declared := reference.get("digest"):
            # A digest names one document. Under a range it selects the covered version with that document.
            matching = [contract for contract in covered if contract.digest == declared]
            if not matching:
                registered = [{"version": contract.version, "digest": contract.digest} for contract in _ordered(covered)]
                return Join(reason=CONTRACT_DIGEST_MISMATCH, detail={"declaredDigest": declared, "registered": registered})
            covered = matching
        mapped = next((item["contractDataset"] for item in reference.get("datasets", ())
                       if (item["namespace"], item["name"]) == (namespace, name)), None)
        candidates, ambiguous = [], []
        for contract in _ordered(covered):
            if mapped is not None:
                matches = [dataset for dataset in contract.parsed["datasets"] if dataset["name"] == mapped]
            else:
                matches = [dataset for dataset in contract.parsed["datasets"] if (namespace, name) in _identities(dataset)]
            if len(matches) > 1:
                ambiguous.append({"version": contract.version, "contractDatasets": sorted(item["name"] for item in matches)})
            elif matches:
                candidates.append(Candidate(contract, matches[0], "derived" if mapped is None else "mapping"))
        if ambiguous:
            # Any covered version could be the one the data matches, so one ambiguous version makes the join unknown.
            return Join(reason=JOIN_AMBIGUOUS, detail={"versions": ambiguous})
        if not candidates:
            return Join(reason=DATASET_NOT_JOINED, detail={"contractDataset": mapped} if mapped is not None else {})
        return Join(tuple(candidates))

    def joins(self, revision, namespace, name):
        """Each contract reference on a revision with its join to the observed dataset, in the revision's order."""
        key = revision.identity, namespace, name
        if key not in self._joins:
            provider = revision.endpoints[0]
            self._joins[key] = [(reference, self.join(provider, reference, namespace, name))
                                for reference in revision.data.get("contractRefs", [])]
        return self._joins[key]


def load_catalog(cursor, aliases, revisions):
    """Read the registered versions of every contract the revisions cite, from the projection at the snapshot."""
    named = sorted({(reference["type"], reference["id"])
                    for revision in revisions for reference in revision.data.get("contractRefs", [])})
    if not named:
        return ContractCatalog({})
    rows = cursor.execute(
        """SELECT provider_id, contract_type, contract_id, contract_version, digest, receipt_id, parsed
             FROM projection_contract
            WHERE (contract_type, contract_id) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
            ORDER BY position""",
        ([kind for kind, _ in named], [identifier for _, identifier in named]),
    ).fetchall()
    versions = defaultdict(dict)
    for row in rows:
        registered = versions[canonical(row["provider_id"], aliases), row["contract_type"], row["contract_id"]]
        # As at registration, a version keeps its first document, including when an alias merges two providers.
        registered.setdefault(row["contract_version"], RegisteredContract(
            row["contract_type"], row["contract_id"], row["contract_version"], row["digest"], str(row["receipt_id"]),
            row["parsed"],
        ))
    return ContractCatalog(versions)


@dataclass(frozen=True)
class Description:
    """One registered version's contract dataset that describes an observed dataset, and how it was joined."""
    version: str
    dataset: dict
    join: str  # "derived" or "mapping"


def described_datasets(cursor, aliases, revisions, provider, kind, identifier):
    """The datasets any registered version of a provider's contract describes, each with the contract datasets
    that describe it.

    A version describes the identities its adapter derived, and the datasets an activated agreement revision of the
    provider maps to one of its contract datasets, where the revision's reference covers the version. Only the
    provider's party activates, so only then does a mapping count, as for classification. Revisions must already
    follow aliases.
    """
    versions = {}
    for row in cursor.execute(
        """SELECT provider_id, contract_version, parsed FROM projection_contract
            WHERE contract_type = %s AND contract_id = %s ORDER BY position""", (kind, identifier)
    ):
        if canonical(row["provider_id"], aliases) == provider:
            # As at registration, a version keeps its first document, including when an alias merges two providers.
            versions.setdefault(row["contract_version"], {item["name"]: item for item in row["parsed"]["datasets"]})
    found = defaultdict(list)
    for version, datasets in versions.items():
        for dataset in datasets.values():
            for identity in dataset["identities"]:
                found[identity["namespace"], identity["name"]].append(Description(version, dataset, "derived"))
    for revision in revisions:
        if "activation" not in revision.data or revision.endpoints[0] != provider:
            continue
        for reference in revision.data.get("contractRefs", []):
            if (reference["type"], reference["id"]) != (kind, identifier):
                continue
            for item in reference.get("datasets", []):
                target = item["namespace"], item["name"]
                for version, datasets in versions.items():
                    dataset = datasets.get(item["contractDataset"])
                    if dataset is not None and _within(reference, version) and not any(
                            known.version == version and known.dataset["name"] == dataset["name"]
                            for known in found[target]):
                        found[target].append(Description(version, dataset, "mapping"))
    return {key: value for key, value in found.items() if value}
