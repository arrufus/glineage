"""Exports of the consumer and transfer registers, as stamped CSV or JSON files.

An export holds a whole register, up to EXPORT_LIMIT rows, read at one checkpoint. The JSON export is the register's
document, unpaged, stamped with the service version and the time it was made. Each CSV row carries the checkpoint, `at`
and `since` beside its fields, so the stamp survives any tool that reads the file. Text that a spreadsheet would run as
a formula is prefixed with an apostrophe. See docs/m14-registers-impact-plan.md.
"""

import csv
from importlib.metadata import version
import io
import json
import re

from .registers import read_consumers, read_transfers


EXPORT_LIMIT = 10_000
FORMATS = ("csv", "json")
# Text a spreadsheet reads as a formula, or as a cell that ends early. OWASP adds tab and carriage return to the four.
_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
SEPARATOR = "; "


def safe(value):
    """A cell's text, with a formula's first character made inert."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    return "'" + text if text.startswith(_FORMULA) else text


def _pin(pin):
    version = pin.get("version") or f"{pin['versionRange']['min']}..{pin['versionRange']['max']}"
    text = f"{pin['type']} {pin['id']} {version} {pin['status']}"
    return text + (f" {pin['location']}" if pin["status"] == "by_reference" and "location" in pin else "")


def _joined(values):
    return SEPARATOR.join(values)


def _edge(edge):
    return {"providerId": edge["providerId"], "providerEnvironment": edge["providerEnvironment"],
            "consumerId": edge["consumerId"], "consumerEnvironment": edge["consumerEnvironment"],
            "namespace": edge["dataset"]["namespace"], "name": edge["dataset"]["name"]}


def _agreement(agreement, pending):
    agreement = agreement or {}
    return {"agreementId": agreement.get("agreementId"), "revisionId": agreement.get("revisionId"),
            "agreementStatus": agreement.get("status"), "purpose": agreement.get("purpose"),
            "pendingProposals": len(pending or [])}


def _classification(classification):
    return {"classification": classification.get("label"), "classificationRank": classification["rank"],
            "classificationSource": classification["source"]}


def subject_text(subject):
    if subject["kind"] == "dataset":
        text = f"dataset {subject['dataset']['namespace']} / {subject['dataset']['name']}"
        return text + (f" from {subject['providerId']}" if "providerId" in subject else "")
    if subject["kind"] == "endpoint":
        return f"endpoint {subject['endpointId']} as {subject['role']}"
    return f"contract {subject['type']} {subject['id']} from {subject['providerId']}"


CONSUMER_COLUMNS = (
    "checkpoint", "at", "since", "subject", "evidence", "providerId", "providerEnvironment", "providerPartyId",
    "consumerId", "consumerEnvironment", "consumerPartyId", "namespace", "name", "agreementId", "revisionId",
    "agreementStatus", "purpose", "permittedAttributes", "pendingProposals", "contractPins", "firstEventTime",
    "lastEventTime", "observations", "deliveries", "medianCadenceSeconds", "volumeUnit", "volumeMin", "volumeMax",
    "attributesRead", "completeObservations", "lineageIncompleteObservations", "lineageOmitsDatasetObservations",
    "noColumnEvidenceObservations", "classification", "classificationRank", "classificationSource", "coverage",
    "coverageReasonCode", "transitEndpointIds", "inferredReasons",
)


def consumer_rows(document):
    """One CSV row per register row, then one per inferred edge, whose evidence is inferred."""
    stamp = {"checkpoint": document["checkpoint"], "at": document["at"], "since": document["since"],
             "subject": subject_text(document["subject"])}
    for item in document["items"]:
        movement, attributes = item["movement"], item["attributes"]
        observations, agreement = attributes["observations"], item["agreement"] or {}
        yield {**stamp, "evidence": item["evidence"], **_edge(item["edge"]),
               "providerPartyId": (item["provider"] or {}).get("partyId"),
               "consumerPartyId": (item["consumer"] or {}).get("partyId"),
               **_agreement(item["agreement"], item.get("pendingProposals")),
               "permittedAttributes": _joined(agreement.get("permittedAttributes", [])),
               "contractPins": _joined(_pin(pin) for pin in item["contractPins"]),
               "firstEventTime": movement.get("firstEventTime"), "lastEventTime": movement.get("lastEventTime"),
               "observations": movement["observations"], "deliveries": movement["cadence"]["deliveries"],
               "medianCadenceSeconds": movement["cadence"].get("medianSeconds"),
               "volumeUnit": movement["volume"].get("unit"), "volumeMin": movement["volume"].get("min"),
               "volumeMax": movement["volume"].get("max"),
               "attributesRead": _joined(entry["name"] for entry in attributes["read"]),
               "completeObservations": observations["complete"],
               "lineageIncompleteObservations": observations["lineageIncomplete"],
               "lineageOmitsDatasetObservations": observations["lineageOmitsDataset"],
               "noColumnEvidenceObservations": observations["noColumnEvidence"],
               **_classification(item["classification"]), "coverage": item["coverage"]["level"],
               "coverageReasonCode": item["coverage"].get("reasonCode"),
               "transitEndpointIds": _joined(item.get("transitEndpointIds", []))}
    for item in document.get("inferred", []):
        yield {**stamp, "evidence": "inferred", **_edge(item["edge"]), "lastEventTime": item["lastEventTime"],
               "observations": item["observations"], **_classification(item["classification"]),
               "transitEndpointIds": _joined(item.get("transitEndpointIds", [])),
               "inferredReasons": _joined(item["reasons"])}


TRANSFER_COLUMNS = (
    "checkpoint", "at", "since", "direction", "counterpartyName", "counterpartyType", "boundaryEndpointId",
    "internalEndpointId", "providerId", "providerEnvironment", "consumerId", "consumerEnvironment", "namespace", "name",
    "classification", "classificationRank", "classificationSource", "agreementId", "revisionId", "agreementStatus",
    "purpose", "pendingProposals", "contractReferences", "firstEventTime", "lastEventTime", "observations", "reportId",
    "reportEnd", "reportIssuedAt", "primaryFinding", "findings", "transitEndpointIds",
)


def transfer_rows(document):
    stamp = {"checkpoint": document["checkpoint"], "at": document["at"], "since": document["since"]}
    for item in document["items"]:
        authority, movement, finding = item["authority"], item["movement"], item["finding"]
        report = finding["report"] or {}
        yield {**stamp, "direction": item["direction"], "counterpartyName": item["counterparty"]["name"],
               "counterpartyType": item["counterparty"]["type"], "boundaryEndpointId": item["boundary"]["endpointId"],
               "internalEndpointId": (item["internal"] or {}).get("endpointId"), **_edge(item["edge"]),
               **_classification(item["classification"]),
               **_agreement(authority["agreement"], authority.get("pendingProposals")),
               "contractReferences": _joined(_pin(pin) for pin in authority["contractReferences"]),
               "firstEventTime": movement.get("firstEventTime"), "lastEventTime": movement.get("lastEventTime"),
               "observations": movement["observations"], "reportId": report.get("reportId"),
               "reportEnd": report.get("reportEnd"), "reportIssuedAt": report.get("issuedAt"),
               "primaryFinding": finding.get("primary"), "findings": _joined(finding.get("findings", [])),
               "transitEndpointIds": _joined(item.get("transitEndpointIds", []))}


def to_csv(columns, rows):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([safe(row.get(column)) for column in columns])
    return output.getvalue()


def filename(register, part, checkpoint, extension):
    """A file name for the register, its subject and checkpoint, in characters every file system takes."""
    part = _UNSAFE.sub("_", part).strip("_")[:120] or "all"
    return f"glineage-{register}-{part}-checkpoint-{checkpoint}.{extension}"


def stamped(register, document, now):
    return {"register": register, **document, "serviceVersion": version("glineage"), "exportedAt": now}


def _file(register, document, part, columns, rows, file_format, now):
    name = filename(register, part, document["checkpoint"], file_format)
    if file_format == "json":
        body = json.dumps(stamped(register, document, now), ensure_ascii=False, indent=2) + "\n"
        return name, "application/json", body
    return name, "text/csv; charset=utf-8", to_csv(columns, rows(document))


def export_consumers(store, params, file_format, now, at=None, since=None, minimum=None):
    """The consumer register for one subject, whole, as a file: its name, media type and text."""
    document = read_consumers(store, params, at, since, minimum, limit=EXPORT_LIMIT)
    return _file("consumers", document, subject_text(document["subject"]), CONSUMER_COLUMNS, consumer_rows, file_format,
                 now)


def export_transfers(store, direction, file_format, now, at=None, since=None, minimum=None):
    """The external transfer register, whole, as a file: its name, media type and text."""
    document = read_transfers(store, direction, at, since, minimum, limit=EXPORT_LIMIT)
    return _file("transfers", document, direction or "all", TRANSFER_COLUMNS, transfer_rows, file_format, now)
