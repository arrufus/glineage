"""Assemble batch and streaming deliveries from accepted, effective run updates."""

from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property
from typing import NamedTuple

from .models import Instant, stable_key
from .storage import receipt_body


TERMINAL = {"COMPLETE", "FAIL", "ABORT"}
_ORDER = {"START": 0, "OTHER": 1, "RUNNING": 2, "COMPLETE": 3, "FAIL": 3, "ABORT": 3}


@dataclass(frozen=True)
class Update:
    run_key: str
    receipt: str
    position: int
    received_at: str
    event: dict
    admission: dict
    at: Instant

    @classmethod
    def from_row(cls, row):
        event = row["payload"]["event"]
        return cls(row["run_key"], str(row["id"]), row["position"], receipt_body(row)["receivedAt"],
                   event, row["payload"]["admission"], Instant.parse(event["eventTime"]))

    @property
    def order(self):
        return self.at, _ORDER[self.event["eventType"]], self.position


@dataclass
class Dataset:
    direction: str
    namespace: str
    name: str
    original_endpoint: str
    endpoint: dict
    facets: dict = field(default_factory=dict)
    activity_facets: dict = field(default_factory=dict)
    mentions: dict = field(default_factory=dict)
    facet_receipts: dict = field(default_factory=dict)
    dataset_facet_receipts: dict = field(default_factory=dict)

    def update(self, dataset, update):
        self.mentions[update.position] = update.receipt
        facets = dataset.get("facets") or {}
        self.facets.update(facets)
        self.dataset_facet_receipts.update((key, update.receipt) for key in facets)
        container = "inputFacets" if self.direction == "inputs" else "outputFacets"
        activity_facets = dataset.get(container) or {}
        self.activity_facets.update(activity_facets)
        self.facet_receipts.update((key, update.receipt) for key in activity_facets)

    @property
    def identity(self):
        return self.namespace, self.name

    @property
    def reference(self):
        return {"namespace": self.namespace, "name": self.name}

    @property
    def share(self):
        return self.activity_facets.get("glineage_share", {})

    @property
    def delivery_id(self):
        return self.share.get("deliveryId")

    @property
    def period(self):
        value = self.share.get("period")
        if value is None:
            return None
        try:
            start, end = Instant.parse(value["start"]), Instant.parse(value["end"])
        except (ValueError, OverflowError):
            return None
        if start >= end:
            return None
        return {"start": start.isoformat(), "end": end.isoformat()}

    @property
    def marker(self):
        if self.delivery_id is not None:
            return stable_key("id", self.delivery_id)
        if self.period:
            return stable_key("period", self.period["start"], self.period["end"])
        return None

    def provenance(self):
        result = {
            "dataset": self.reference, "direction": self.direction, "endpointId": self.endpoint["endpointId"],
            "originalEndpointId": self.original_endpoint, "receipts": [self.mentions[p] for p in sorted(self.mentions)],
        }
        if self.share:
            result["share"] = self.share
            if "readCount" in self.share:
                # Event numbers parse as decimals. Ingest validated the count as a positive whole number.
                result["share"] = {**self.share, "readCount": self.read_count}
            result["shareReceiptId"] = self.facet_receipts["glineage_share"]
        if claim := self.activity_facets.get("glineage_agreement"):
            result["claim"] = {"agreementId": claim["agreementId"], "receiptId": self.facet_receipts["glineage_agreement"]}
            if "contract" in claim:
                result["claim"]["contract"] = claim["contract"]
        schema = self.facets.get("schema")
        if isinstance(schema, dict) and isinstance(schema.get("fields"), list):
            result["schema"] = {"fields": _schema_fields(schema["fields"])}
            result["schemaReceiptId"] = self.dataset_facet_receipts["schema"]
        if claims := _classification_claims(self.facets.get("tags")):
            receipt = self.dataset_facet_receipts["tags"]
            result["classificationClaims"] = [{"label": label, "receiptId": receipt, **({"source": source} if source else {})}
                                              for label, source in claims]
        version = self.facets.get("version")
        if isinstance(version, dict) and isinstance(version.get("datasetVersion"), str):
            result["version"] = version["datasetVersion"]
        row_count = self.row_count
        if row_count is not None:
            result["rowCount"] = row_count
        return result

    @cached_property
    def column_lineage(self):
        """The dataset's columnLineage facet, parsed once the delivery is assembled. None without the facet."""
        parsed = _column_lineage(self.facets.get("columnLineage"))
        if parsed is None:
            return None
        receipt = self.dataset_facet_receipts["columnLineage"]
        position = next(position for position, item in self.mentions.items() if item == receipt)
        return ColumnLineage((position, receipt), *parsed)

    @property
    def read_count(self):
        """The reads a summary of the period counts, from facet schema 0-3-0. None without a count."""
        count = _stat_count(self.share, "readCount")
        return count if count else None

    @property
    def row_count(self):
        statistics = self.activity_facets.get("outputStatistics", self.facets.get("outputStatistics"))
        return _stat_count(statistics, "rowCount")

    def volume_measurement(self, cumulative_stream):
        key = "inputStatistics" if self.direction == "inputs" else "outputStatistics"
        stats = self.activity_facets.get(key, self.facets.get(key))
        if not isinstance(stats, dict):
            return None
        result = {"receiptId": self.facet_receipts.get(key) or self.dataset_facet_receipts[key]}
        if cumulative_stream or stats.get("cumulative") is True:
            return {**result, "basis": "cumulative"}
        quantities = {unit: value for unit, name in (("rows", "rowCount"), ("bytes", "size"))
                      if (value := _stat_count(stats, name)) is not None}
        if not quantities:
            return None
        if "period" in self.share:
            return {**result, "basis": "interval", "period": self.period, "quantities": quantities}
        return {**result, "basis": "delivery", "quantities": quantities}


def _classification_claims(facet):
    """Classifications that an OpenLineage tags facet claims for the whole dataset: tags whose key is
    `classification`, in any case, that name no field. Each is a claim for a report to check, never a source."""
    tags = facet.get("tags") if isinstance(facet, dict) else None
    claims = {}
    for item in tags if isinstance(tags, list) else ():
        if (isinstance(item, dict) and isinstance(item.get("key"), str) and item["key"].strip().casefold() == "classification"
                and isinstance(item.get("value"), str) and item["value"].strip() and item.get("field") is None):
            source = item.get("source") if isinstance(item.get("source"), str) else None
            claims.setdefault((item["value"], source), None)
    return list(claims)


def _stat_count(statistics, key):
    count = statistics.get(key) if isinstance(statistics, dict) else None
    if type(count) in (int, Decimal) and 0 <= count <= 2**63 - 1 and count == int(count):
        return int(count)
    return None


class LineageEntry(NamedTuple):
    """One input field a columnLineage facet names. A dataset-level entry has no output field."""
    output_field: str | None
    namespace: str
    name: str
    field: str | None
    types: frozenset


@dataclass(frozen=True)
class ColumnLineage:
    receipt: tuple  # (ledger position, receipt ID) of the update whose facet this is
    fields: dict  # output field name -> the LineageEntry items of its inputFields
    dataset: tuple  # dataset-level LineageEntry items, which affect the whole output

    def entries(self):
        for group in self.fields.values():
            yield from group
        yield from self.dataset


def _lineage_entry(output_field, entry):
    if not isinstance(entry, dict) or not all(isinstance(entry.get(key), str) for key in ("namespace", "name")):
        return None
    transformations = entry.get("transformations") if isinstance(entry.get("transformations"), list) else ()
    types = frozenset(item["type"] for item in transformations if isinstance(item, dict) and isinstance(item.get("type"), str))
    field_name = entry.get("field") if isinstance(entry.get("field"), str) else None
    return LineageEntry(output_field, entry["namespace"], entry["name"], field_name, types)


def _column_lineage(facet):
    """Parse a columnLineage facet, skipping malformed parts. An output field counts only with an inputFields list."""
    if not isinstance(facet, dict):
        return None
    fields = {}
    for output_field, item in (facet["fields"].items() if isinstance(facet.get("fields"), dict) else ()):
        if isinstance(item, dict) and isinstance(item.get("inputFields"), list):
            entries = (_lineage_entry(output_field, part) for part in item["inputFields"])
            fields[output_field] = tuple(entry for entry in entries if entry is not None)
    dataset = facet.get("dataset")
    entries = (_lineage_entry(None, part) for part in dataset) if isinstance(dataset, list) else ()
    return fields, tuple(entry for entry in entries if entry is not None)


_SCHEMA_DEPTH = 32


def _schema_fields(fields):
    """Project nested schema fields without recursion, marking structures deeper than the projected depth."""
    result = []
    pending = [(fields, result, 1)]
    while pending:
        items, target, depth = pending.pop()
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            projected = {key: value for key, value in item.items()
                         if key in ("name", "type", "description") and isinstance(value, str)}
            if isinstance(item.get("fields"), list):
                if depth < _SCHEMA_DEPTH:
                    projected["fields"] = []
                    pending.append((item["fields"], projected["fields"], depth + 1))
                else:
                    projected["fieldsTruncated"] = True
            target.append(projected)
    return result


@dataclass
class Delivery:
    update: Update
    job_endpoint: dict
    datasets: dict
    streaming: bool
    cumulative_statistics: bool = False

    def key(self, dataset):
        return (dataset.marker or str(self.update.position)) if self.streaming else "batch"

    def diagnostic(self, code, *datasets, **detail):
        admission = self.update.admission
        receipts = {position: receipt for dataset in datasets for position, receipt in dataset.mentions.items()}
        receipts[self.update.position] = self.update.receipt
        return {
            "code": code, "sourceId": admission["sourceId"], "runId": admission["runId"],
            "jobEndpointId": self.job_endpoint["endpointId"],
            "eventTime": self.update.at.isoformat(), "receipts": [receipts[pos] for pos in sorted(receipts)],
            "datasets": [dataset.provenance() for dataset in datasets], **detail,
        }


def _datasets(updates, resolve):
    result = {}
    for update in updates:
        for direction in ("inputs", "outputs"):
            endpoints = {(item["namespace"], item["name"]): item["endpoint"] for item in update.admission["datasets"]
                         if item["direction"] == direction}
            for item in update.event.get(direction, []):
                identity = item["namespace"], item["name"]
                original = endpoints[identity]
                key = (direction, *identity)
                if key not in result:
                    result[key] = Dataset(direction, *identity, original["endpointId"], resolve(original))
                result[key].update(item, update)
    return result


def assemble(updates, resolve, policy, emit):
    if not updates:
        return []
    ordered = sorted(updates, key=lambda update: update.order)
    terminals = [update for update in ordered if update.event["eventType"] in TERMINAL]
    terminal = terminals[0] if terminals else None
    eligible = [update for update in ordered if terminal is None or update.order <= terminal.order]
    job_endpoint = resolve(ordered[0].admission["jobEndpoint"])
    job_type = {}
    for update in eligible:
        facet = (update.event["job"].get("facets") or {}).get("jobType")
        if isinstance(facet, dict):
            job_type = facet
    value = job_type.get("processingType")
    processing = policy.get("processingType") or (
        {"STREAMING": "streaming", "SERVICE": "long_running"}.get(value) if isinstance(value, str) else None
    )
    streaming = processing in ("streaming", "long_running")

    if len(terminals) > 1:
        conflict = Delivery(terminal, job_endpoint, {}, streaming)
        before_last = [update for update in ordered if update.order <= terminals[-1].order]
        emit(conflict, "terminal_conflict", *_datasets(before_last, resolve).values(),
             terminalReceipts=[item.receipt for item in terminals],
             terminalTimes=sorted({item.at.isoformat() for item in terminals}))
    elif terminal and terminal.event["eventType"] in ("FAIL", "ABORT"):
        emit(Delivery(terminal, job_endpoint, {}, streaming), "run_attempt", eventType=terminal.event["eventType"])

    completed = len(terminals) == 1 and terminal.event["eventType"] == "COMPLETE"
    if not streaming:
        return [Delivery(terminal, job_endpoint, _datasets(eligible, resolve), False)] if completed else []

    deliveries = []
    seen = {}
    cumulative = False
    for update in eligible:
        facet = (update.event["job"].get("facets") or {}).get("jobType")
        if isinstance(facet, dict):
            emission = facet.get("emissionPattern")
            cumulative = isinstance(emission, dict) and emission.get("eventContentMode") == "ACCUMULATIVE"
        event_type = update.event["eventType"]
        if event_type != "RUNNING" and not (completed and event_type == "COMPLETE"):
            continue
        datasets = _datasets([update], resolve)
        delivery = Delivery(update, job_endpoint, {}, True, cumulative)
        for key, dataset in datasets.items():
            marker = dataset.marker
            if marker is None and (event_type == "COMPLETE" or policy.get("requireDeliveryMarker")):
                emit(delivery, "delivery_marker_missing", dataset)
                # An input can still describe a transit dependency in an explicit output delivery.
                if dataset.direction == "inputs" and job_endpoint.get("transit") and event_type == "COMPLETE":
                    delivery.datasets[key] = dataset
                continue
            dedup = (*key, marker)
            previous = seen.get(dedup) if marker else None
            if previous:
                previous.mentions.update(dataset.mentions)
                # Repeated inputs may be the pairing evidence for a different output on this update.
                if job_endpoint.get("transit") and dataset.direction == "inputs":
                    delivery.datasets[key] = dataset
                continue
            if marker:
                seen[dedup] = dataset
            delivery.datasets[key] = dataset
        if delivery.datasets:
            deliveries.append(delivery)
    return deliveries
