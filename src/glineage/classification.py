"""Classification commands, and the classification list and dataset overrides as of a ledger checkpoint.

Governance sets the list of labels, lowest first, and overrides the classification of single datasets. Both are
registry commands under `classification:write`. Each later command replaces the earlier one it concerns, and reports
read them at their checkpoint. See docs/m9-classification-adoption-plan.md.
"""

from dataclasses import dataclass, field
from datetime import timezone
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints, model_validator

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
