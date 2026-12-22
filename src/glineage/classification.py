"""Classification commands, and the classification list and dataset overrides as of a ledger checkpoint.

Governance sets the list of labels, lowest first, and overrides the classification of single datasets. Both are
registry commands under `classification:write`. Each later command replaces the earlier one it concerns, and reports
read them at their checkpoint. See docs/m9-classification-adoption-plan.md.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timezone
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints, model_validator
from semver import Version

from .agreements import _within
from .aliases import canonical
from .models import InputModel, Namespace, _postgres_text


SET_SCALE = "set_classification_scale"
SET_DATASET = "set_dataset_classification"


def label_key(label):
    """Labels compare case-insensitively after trimming. Reports show each label as its source wrote it."""
    return label.strip().casefold()


def _label(value):
    if not value.strip():
        raise ValueError("A classification label needs a character other than whitespace")
    return value


Label = Annotated[str, StringConstraints(min_length=1, max_length=512), AfterValidator(_postgres_text), AfterValidator(_label)]
Reason = Annotated[str, StringConstraints(min_length=1, max_length=4096), AfterValidator(_postgres_text)]
DatasetName = Annotated[str, StringConstraints(min_length=1, max_length=2048), AfterValidator(_postgres_text)]


class ClassificationScale(InputModel):
    """The labels, lowest first. A later list replaces this one."""
    labels: Annotated[list[Label], Field(min_length=1)]
    reason: Reason

    @model_validator(mode="after")
    def distinct_labels(self):
        keys = [label_key(label) for label in self.labels]
        if len(set(keys)) != len(keys):
            raise ValueError("Each label may appear once, ignoring case and surrounding spaces")
        return self


class DatasetClassification(InputModel):
    """One dataset's classification, replacing any earlier override for it. A null classification clears it."""
    namespace: Namespace
    name: DatasetName
    classification: Label | None
    reason: Reason


CLASSIFICATION_MODELS = {SET_SCALE: ClassificationScale, SET_DATASET: DatasetClassification}


@dataclass(frozen=True)
class Recorded:
    """A classification command's data with the receipt and principal that recorded it."""
    data: dict
    receipt_id: str
    checkpoint: int
    received_at: str
    subject: str

    def provenance(self):
        return {"receiptId": self.receipt_id, "checkpoint": self.checkpoint, "receivedAt": self.received_at,
                "subject": self.subject, "reason": self.data["reason"]}


@dataclass(frozen=True)
class ClassificationRegistry:
    """The classification list and the overrides in force at a checkpoint, and every override recorded by then."""
    scale: Recorded | None = None
    overrides: dict = field(default_factory=dict)  # (namespace, name) -> Recorded, for overrides not cleared
    history: dict = field(default_factory=dict)  # (namespace, name) -> every Recorded override and clearing, in order

    def override(self, namespace, name):
        return self.overrides.get((namespace, name))


def load_classification_registry(cursor, checkpoint):
    """Read the classification commands recorded at or before the checkpoint."""
    rows = cursor.execute(
        """SELECT e.kind, e.payload -> 'data' AS data, r.id::text AS receipt_id, e.position, e.received_at, r.subject
             FROM ledger_entry e JOIN receipt r USING (position)
            WHERE e.kind IN (%s, %s) AND e.position <= %s
            ORDER BY e.position""",
        (SET_SCALE, SET_DATASET, checkpoint),
    ).fetchall()
    scale, overrides, history = None, {}, {}
    for row in rows:
        received = row["received_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        recorded = Recorded(row["data"], row["receipt_id"], row["position"], received, row["subject"])
        if row["kind"] == SET_SCALE:
            scale = recorded
            continue
        key = row["data"]["namespace"], row["data"]["name"]
        history.setdefault(key, []).append(recorded)
        # Stored commands omit a null classification, which clears the override.
        if row["data"].get("classification") is None:
            overrides.pop(key, None)
        else:
            overrides[key] = recorded
    return ClassificationRegistry(scale, overrides, history)


# Resolution: a dataset's classification from its override or its provider's contracts.


def _newest_first(versions):
    """Registered versions, newest first. Semantic Versioning precedence orders them when every version is one.
    Otherwise registration order does, because precedence can't compare a version that isn't one."""
    try:
        return sorted(versions, key=lambda item: (Version.parse(item.version), item.version), reverse=True)
    except ValueError:
        return sorted(versions, key=lambda item: item.position, reverse=True)


@dataclass(frozen=True)
class _Version:
    type: str
    id: str
    version: str
    receipt_id: str
    position: int
    datasets: dict  # contract dataset name -> parsed dataset


@dataclass(frozen=True)
class Source:
    """A contract dataset that describes a dataset, and the label its most sensitive property carries."""
    contract: _Version
    dataset: str
    join: str  # "derived" or "mapping"
    label: str | None
    properties: tuple  # the paths of the properties that carry the label

    def document(self):
        result = {"type": self.contract.type, "id": self.contract.id, "version": self.contract.version,
                  "receiptId": self.contract.receipt_id, "dataset": self.dataset, "join": self.join}
        if self.label is not None:
            result.update(label=self.label, properties=[list(path) for path in self.properties])
        return result


class ClassificationResolver:
    """Resolve datasets' classifications at one checkpoint."""

    def __init__(self, registry, versions, mappings):
        self.registry = registry
        labels = registry.scale.data["labels"] if registry.scale else []
        self._ranks = {label_key(label): index for index, label in enumerate(labels, 1)}
        self._versions = versions  # canonical provider -> (type, id) -> [_Version]
        self._mappings = mappings  # (canonical provider, type, id) -> [(reference, contract dataset, (namespace, name))]
        self._sources = {}

    def with_registry(self, registry):
        """The same contracts and mappings under other classification commands, as a check reads what one changes."""
        return ClassificationResolver(registry, self._versions, self._mappings)

    def rank(self, label):
        """A label's position on the list, counting from 1, and whether it is on the list. A label off the list ranks
        above every label on it."""
        position = self._ranks.get(label_key(label))
        return (position, True) if position else (len(self._ranks) + 1, False)

    def scale(self):
        scale = self.registry.scale
        return {"labels": scale.data["labels"], **scale.provenance()} if scale else None

    def _label(self, dataset):
        """The highest-ranked label among a contract dataset's properties, and the properties that carry it."""
        labelled = [(item["classification"], tuple(item["path"])) for item in dataset["properties"] if "classification" in item]
        if not labelled:
            return None, ()
        label = max(labelled, key=lambda item: self.rank(item[0])[0])[0]
        return label, tuple(path for value, path in labelled if label_key(value) == label_key(label))

    def sources(self, provider, namespace, name):
        """For each of the provider's contracts, the datasets in its newest version that describes the dataset."""
        key = provider, namespace, name
        if key not in self._sources:
            self._sources[key] = self._find_sources(provider, namespace, name)
        return self._sources[key]

    def attribute_labels(self, provider, namespace, name):
        """The label each classified contract property gives, by the property's path joined with `.`, as attribute
        names compare. Where several contracts classify one property, the highest rank wins."""
        labels = {}
        for source in self.sources(provider, namespace, name):
            for item in source.contract.datasets[source.dataset]["properties"]:
                if "classification" in item:
                    path = ".".join(item["path"])
                    if path not in labels or self.rank(item["classification"])[0] > self.rank(labels[path])[0]:
                        labels[path] = item["classification"]
        return labels

    def _find_sources(self, provider, namespace, name):
        identity = namespace, name
        result = []
        for (kind, identifier), versions in sorted(self._versions.get(provider, {}).items()):
            mapped = [(reference, dataset) for reference, dataset, target in self._mappings.get((provider, kind, identifier), ())
                      if target == identity]
            for version in _newest_first(versions):
                joins = {}
                for dataset_name, dataset in version.datasets.items():
                    if identity in {(item["namespace"], item["name"]) for item in dataset["identities"]}:
                        joins[dataset_name] = "derived"
                for reference, dataset_name in mapped:
                    if dataset_name in version.datasets and _within(reference, version.version):
                        joins[dataset_name] = "mapping"
                if joins:
                    for dataset_name, join in sorted(joins.items()):
                        label, properties = self._label(version.datasets[dataset_name])
                        result.append(Source(version, dataset_name, join, label, properties))
                    break
        return result

    def resolve(self, provider, namespace, name):
        """The dataset's classification: its override, else the highest-ranked label its contracts give, else none."""
        sources = self.sources(provider, namespace, name)
        override = self.registry.override(namespace, name)
        if override is not None:
            label, source = override.data["classification"], "override"
        else:
            labelled = [item for item in sources if item.label is not None]
            # The first of the highest rank wins, so the result doesn't depend on the order contracts were registered.
            best = max(labelled, key=lambda item: self.rank(item.label)[0], default=None)
            label, source = (best.label, "contract") if best else (None, "none")
        result = {"rank": 0, "source": source}
        if label is not None:
            rank, on_list = self.rank(label)
            result.update(label=label, rank=rank, onList=on_list)
        if override is not None:
            result["override"] = {"classification": label, **override.provenance()}
        if sources:
            result["contracts"] = [item.document() for item in sources]
        return result


def load_classification_resolver(cursor, checkpoint, aliases, revisions):
    """Read what resolution needs at a checkpoint: the classification commands, the registered contracts and the
    contract mappings on activated agreement revisions. Revisions must already follow aliases."""
    versions = defaultdict(lambda: defaultdict(dict))
    for row in cursor.execute(
        """SELECT provider_id, contract_type, contract_id, contract_version, receipt_id, position, parsed
             FROM projection_contract ORDER BY position"""
    ):
        registered = versions[canonical(row["provider_id"], aliases)][row["contract_type"], row["contract_id"]]
        # As at registration, a version keeps its first document, including when an alias merges two providers.
        registered.setdefault(row["contract_version"], _Version(
            row["contract_type"], row["contract_id"], row["contract_version"], str(row["receipt_id"]), row["position"],
            {item["name"]: item for item in row["parsed"]["datasets"]},
        ))
    mappings = defaultdict(list)
    for revision in revisions:
        # Either party may propose, but only the provider's party activates, so only then does a mapping count.
        if "activation" not in revision.data:
            continue
        provider = revision.endpoints[0]
        for reference in revision.data.get("contractRefs", []):
            for item in reference.get("datasets", []):
                mappings[provider, reference["type"], reference["id"]].append(
                    (reference, item["contractDataset"], (item["namespace"], item["name"])))
    return ClassificationResolver(
        load_classification_registry(cursor, checkpoint),
        {provider: {key: list(found.values()) for key, found in contracts.items()} for provider, contracts in versions.items()},
        mappings,
    )


def check_claim(classification, data, claim):
    """Check a classification an event claimed for the dataset against the dataset's classification."""
    result = {"eventTime": data["eventTime"], "runId": data["runId"], **claim}
    if "label" not in classification:
        return {**result, "status": "unverifiable"}
    status = "matches" if label_key(claim["label"]) == label_key(classification["label"]) else "differs"
    return {**result, "status": status, "classification": classification["label"]}
