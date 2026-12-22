"""Draft agreement proposals from the evidence behind a report's undeclared flows.

A draft covers one report row: one provider, one consumer and one dataset. It reads the confirmed observations the
row cites as undeclared from the projection, which keeps their column evidence and volume measurements, and names
the basis of each term it drafts or leaves out. Drafting stores nothing. When a proposal cites a draft as its
origin, the registry drafts again and keeps its own draft in the proposal. See docs/m12-discovery-onboarding-plan.md.
"""

from decimal import Decimal
import json
import math
import statistics
from typing import Annotated
from uuid import UUID

from pydantic import Field, model_validator

from .agreements import endpoint_parties
from .aliases import canonical, load_aliases
from .attribute_checks import column_basis
from .coverage import Interval
from .models import MAX_CHECKPOINT, Identifier, InputModel, Instant, ReportRequest, ServiceError, stable_key
from .movement_checks import _number
from .query import _snapshot
from .reconciliation import evaluate, report_slice
from .schema_checks import load_columns_read


# Cadence and volume need this many deliveries, or measurements, before a draft states them.
MINIMUM_DELIVERIES = 5
UNDECLARED = "undeclared_flow"


class DraftRequest(InputModel):
    """Draft from an issued report, by its ID, or from a preview, by the preview's settings."""

    reportId: Identifier | None = None
    preview: ReportRequest | None = None
    draftIds: Annotated[list[Identifier], Field(min_length=1, max_length=500)] | None = None
    minCheckpoint: Annotated[int, Field(ge=0, le=MAX_CHECKPOINT)] | None = None

    @model_validator(mode="after")
    def one_report(self):
        if (self.reportId is None) == (self.preview is None):
            raise ValueError("Give either a report ID or a preview's settings")
        return self


def draft_id(edge):
    """A draft's ID comes from its row's edge, so each report gives one row's draft the same ID."""
    return stable_key("draft", edge["providerId"], edge["consumerId"], edge["dataset"]["namespace"],
                      edge["dataset"]["name"])[:16]


def _cited(row):
    return [item for item in row["observations"] if item["authority"] == "undeclared"]


def _observations(cursor, aliases, row):
    """The confirmed observations the row cites as undeclared, as the projection holds them now. An alias recorded
    after the report moves an observation to the canonical endpoint, so the edge is resolved first."""
    edge = row["edge"]
    provider, consumer = canonical(edge["providerId"], aliases), canonical(edge["consumerId"], aliases)
    namespace, name = edge["dataset"]["namespace"], edge["dataset"]["name"]
    cited = {(item["sourceId"], item["runId"], item["eventTime"]): set(item["evidenceReceipts"]) for item in _cited(row)}
    found = []
    for observation in cursor.execute(
        """SELECT data, event_second, event_fraction FROM graph_observation
            WHERE edge_key = %s AND strength = 'confirmed'
            ORDER BY event_second, event_fraction, run_key, delivery_key""",
        (stable_key(provider, consumer, namespace, name),),
    ):
        data = observation["data"]
        receipts = cited.get((data["sourceId"], data["runId"], data["eventTime"]))
        # The same run, time and receipts: the observation the report cited, whatever arrived for the run since.
        if receipts is not None and receipts & set(data["receipts"]):
            found.append(observation)
    return found


def _cadence(observations, tolerance):
    instants = sorted({Instant(item["event_second"], item["event_fraction"]) for item in observations})
    if len(instants) < MINIMUM_DELIVERIES:
        return None, {"status": "left_out", "reasonCode": "too_few_deliveries", "deliveries": len(instants),
                      "minimum": MINIMUM_DELIVERIES}
    gaps = [(before, after, after.seconds_since(before)) for before, after in zip(instants, instants[1:])]
    median = statistics.median(gap for _, _, gap in gaps)
    seconds = max(1, math.ceil(median))
    maximum = Decimal(seconds) * (1 + Decimal(str(tolerance)))
    outside = [{"interval": Interval(before, after).document, "elapsedSeconds": _number(gap)}
               for before, after, gap in gaps if gap > maximum]
    return seconds, {"status": "drafted", "basis": "median_gap", "deliveries": len(instants), "gaps": len(gaps),
                     "medianSeconds": _number(median), "tolerance": tolerance, "maximumSeconds": _number(maximum),
                     "gapsOutsideTolerance": outside}


def _volume(observations, tolerance):
    measurements = [item["data"]["volumeMeasurement"] for item in observations if "volumeMeasurement" in item["data"]]
    delivery = [item for item in measurements if item["basis"] == "delivery"]
    unit = "rows" if delivery and all("rows" in item["quantities"] for item in delivery) else "bytes"
    counted = [item for item in delivery if unit in item["quantities"]]
    detail = {"measurements": len(counted), "otherBases": len(measurements) - len(delivery)}
    if len(counted) < MINIMUM_DELIVERIES:
        return None, {"status": "left_out", "reasonCode": "too_few_measurements", **detail, "minimum": MINIMUM_DELIVERIES}
    values = [item["quantities"][unit] for item in counted]
    limits = {"unit": unit, "basis": "delivery", "min": min(values), "max": max(values)}
    return limits, {"status": "drafted", "basis": "delivery_measurements", **detail, "tolerance": tolerance,
                    "measurementReceipts": list(dict.fromkeys(item["receiptId"] for item in counted))}


def _attributes(observations, namespace, name, columns_read):
    found, bases, incomplete, without = {}, set(), False, 0
    for item in observations:
        result = column_basis(item["data"], namespace, name, columns_read)
        if isinstance(result, str):
            without += 1
            continue
        basis, attributes, flags, schema_receipt = result
        bases.add(basis)
        incomplete = incomplete or bool(flags)
        for attribute in attributes:
            found.setdefault(attribute["name"], set()).update(attribute.get("receipts") or [schema_receipt])
    if not found:
        return None, {"status": "left_out", "reasonCode": "no_column_evidence", "observationsWithout": without}
    detail = {"status": "drafted", "bases": sorted(bases), "observationsWithout": without,
              "attributes": [{"name": key, "evidenceReceipts": sorted(found[key])} for key in sorted(found)]}
    if incomplete:
        # Lineage that omits the dataset or can't trace every field may not show every attribute that moved.
        detail["lineageIncomplete"] = True
    return sorted(found), detail


def _contracts(row):
    """The provider's contracts that describe the dataset, each at its newest version that does, as M9 resolves a
    dataset's classification. A contract joined only through another agreement's mapping keeps that mapping."""
    edge = row["edge"]
    namespace, name = edge["dataset"]["namespace"], edge["dataset"]["name"]
    sources = row.get("classification", {}).get("contracts", [])
    references = {}
    for source in sorted(sources, key=lambda item: item["join"] != "derived"):
        key = source["type"], source["id"]
        if key not in references:
            references[key] = {"type": source["type"], "id": source["id"], "version": source["version"]}
            if source["join"] == "mapping":
                references[key]["datasets"] = [{"contractDataset": source["dataset"], "namespace": namespace, "name": name}]
    if not references:
        return None, {"status": "left_out", "reasonCode": "no_describing_contract"}
    return [references[key] for key in sorted(references)], {
        "status": "drafted", "basis": "describing_contracts", "contracts": sources}


def draft(row, observations, columns_read, settings):
    """One row's draft: the proposal's terms, without a purpose, and the basis of each term."""
    edge = row["edge"]
    namespace, name = edge["dataset"]["namespace"], edge["dataset"]["name"]
    cited = _cited(row)
    earliest = min(cited, key=lambda item: Instant.parse(item["eventTime"]))
    proposal = {"providerId": edge["providerId"], "consumerId": edge["consumerId"],
                "selectors": [{"namespace": namespace, "name": name}], "validFrom": earliest["eventTime"]}
    terms = {
        "selectors": {"status": "drafted", "basis": "edge"},
        "validFrom": {"status": "drafted", "basis": "earliest_observation", "evidenceReceipts": earliest["evidenceReceipts"]},
    }
    for term, (value, basis) in (
        ("cadenceSeconds", _cadence(observations, settings["cadenceTolerance"])),
        ("volumeLimits", _volume(observations, settings["volumeTolerance"])),
        ("permittedAttributes", _attributes(observations, namespace, name, columns_read)),
        ("contractRefs", _contracts(row)),
    ):
        terms[term] = basis
        if value is not None:
            proposal[term] = value
    terms["purpose"] = {"status": "left_out", "reasonCode": "written_by_a_person"}
    identifier = draft_id(edge)
    terms_key = stable_key("draft-terms", json.dumps(proposal, sort_keys=True, separators=(",", ":")))
    proposal = {"agreementId": f"agreement-{stable_key('agreement', *_edge_key(edge))[:16]}",
                "revisionId": f"draft-{terms_key[:16]}", **proposal}
    return {"draftId": identifier, "edge": edge, "observations": len(cited), "proposal": proposal, "terms": terms}


def _edge_key(edge):
    return edge["providerId"], edge["consumerId"], edge["dataset"]["namespace"], edge["dataset"]["name"]


def _undeclared(report, draft_ids):
    rows = [row for row in report["rows"] if UNDECLARED in row["findings"]]
    if draft_ids is None:
        return rows
    by_id = {draft_id(row["edge"]): row for row in rows}
    missing = [item for item in draft_ids if item not in by_id]
    if missing:
        raise ServiceError(404, "draft_not_found", "The report has no undeclared flow for this draft ID", draftIds=missing)
    return [by_id[item] for item in dict.fromkeys(draft_ids)]


def _drafts(cursor, checkpoint, report, rows, defaults):
    aliases = load_aliases(cursor, checkpoint)
    found = [_observations(cursor, aliases, row) for row in rows]
    every = [item for observations in found for item in observations]
    columns_read = load_columns_read(cursor, checkpoint, every) if every else frozenset()
    # Reports issued before a setting existed fall back to the service's.
    settings = {**defaults, **report["settings"]}
    # Each endpoint's party, so a page knows whose proposal a draft would be. The registry keeps only the terms.
    parties = endpoint_parties(cursor, [row["edge"][key] for row in rows for key in ("providerId", "consumerId")])
    return [{**draft(row, observations, columns_read, settings),
             "providerPartyId": parties.get(row["edge"]["providerId"]),
             "consumerPartyId": parties.get(row["edge"]["consumerId"])}
            for row, observations in zip(rows, found, strict=True)]


def _issued(cursor, report_id):
    try:
        identifier = UUID(report_id)
    except ValueError:
        return None
    row = cursor.execute("SELECT data FROM issued_report WHERE id = %s", (identifier,)).fetchone()
    return row["data"] if row else None


def agreement_drafts(store, request, default_environment):
    """Drafts for an issued report's undeclared flows, or for a preview's. Only an issued report's can be proposed."""
    if request.reportId is not None:
        with store.connect() as connection, connection.cursor() as cursor:
            report = _issued(cursor, request.reportId)
        if report is None:
            raise ServiceError(404, "report_not_found", "Issued report was not found")
        rows = _undeclared(report, request.draftIds)
        # The projection reads at least the report's checkpoint, so it holds every observation the report cites.
        with _snapshot(store, max(request.minCheckpoint or 0, report["checkpoint"])) as (cursor, checkpoint):
            drafts = _drafts(cursor, checkpoint, report, rows, store.report_settings)
        source = {"reportId": report["reportId"]}
    else:
        preview = request.preview
        if request.minCheckpoint is not None and preview.minCheckpoint is None:
            preview = preview.model_copy(update={"minCheckpoint": request.minCheckpoint})
        report = evaluate(store, report_slice(store, preview, default_environment))
        rows = _undeclared(report, request.draftIds)
        with _snapshot(store, report["checkpoint"]) as (cursor, checkpoint):
            drafts = _drafts(cursor, checkpoint, report, rows, store.report_settings)
        source = {"request": report["request"]}
    return {"checkpoint": checkpoint, **source, "reportEnd": report["reportEnd"], "reportCheckpoint": report["checkpoint"],
            "ruleVersion": report["ruleVersion"], "proposable": "reportId" in source, "drafts": drafts}


def registry_draft(cursor, checkpoint, origin, defaults):
    """The registry's own draft for a proposal's origin, read in the command's transaction. Refuses an origin that
    names no undeclared row of an issued report."""
    report = _issued(cursor, origin["reportId"])
    rows = [row for row in report["rows"] if UNDECLARED in row["findings"]
            and draft_id(row["edge"]) == origin["draftId"]] if report else []
    if not rows:
        raise ServiceError(422, "draft_not_found", "The origin names no undeclared flow of an issued report",
                           path="/data/origin")
    result, = _drafts(cursor, checkpoint, report, rows, defaults)
    return {key: result[key] for key in ("proposal", "terms")}
