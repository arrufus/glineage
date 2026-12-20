"""Import usage agreements and data products as agreement proposals.

`import_agreements` turns a Data Usage Agreement Specification document, or an Open Data Product Standard document,
into proposals. Reading, validating and refusing documents that name people happen before the ledger lock, and
depend only on the command. Identity, contracts and authority are checked under the lock, where the document's
ledger entry and its proposals are appended together. The schemas are vendored and pinned by SHA-256. See
docs/m12-discovery-onboarding-plan.md.
"""

from datetime import date, timedelta
from hashlib import sha256
import json
import re
from typing import Annotated, Literal

from jsonschema.exceptions import best_match
from jsonschema.validators import validator_for
from pydantic import AfterValidator, Field, StringConstraints, model_validator
from semver import Version

from .agreements import Proposal, authorize_command
from .aliases import canonical, load_aliases
from .contract_adapters.base import AdapterFailure, pointer
from .contract_adapters.odcs import _read
from .contract_registry import DIGEST_PATTERN, digest
from .contracts import SCHEMAS
from .models import Identifier, InputModel, NameScope, ServiceError, _postgres_text, stable_key


SCHEMA_REVISIONS = {
    ("DUAS", "0.0.1"): ("duas-json-schema-v0.0.1.json", "84b74e612b2697f2819c0f0575a98077db15f8c6d5f03ed6d1c8341a5746c596"),
    ("ODPS", "v1.0.0"): ("odps-json-schema-v1.0.0-20260329.json",
                         "1724c7a1bba8cbf5da971f2b16a354a5daa79b888b4ef4aeeefd8d3cd7a6d34f"),
    ("ODPS", "v1.1.0"): ("odps-json-schema-v1.1.0-20260908.json",
                         "b7eae1af15b3c6b18e5dffaa2119212acb38ec73286933c76d16c8712e0d90d1"),
}
_VERSION_FIELD = {"DUAS": "dataUsageAgreementSpecification", "ODPS": "apiVersion"}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _validator(name, checksum):
    raw = SCHEMAS.joinpath("vendor", name).read_bytes()
    if sha256(raw).hexdigest() != checksum:
        raise RuntimeError(f"The vendored schema {name} does not match its pinned checksum")
    schema = json.loads(raw)
    # No registry is given, so a reference outside the schema fails instead of reaching the network.
    return validator_for(schema)(schema)


_VALIDATORS = {key: _validator(*revision) for key, revision in SCHEMA_REVISIONS.items()}


class AgreementImport(InputModel):
    format: Literal["DUAS", "ODPS"]
    consumerId: Identifier
    mediaType: Literal["application/json", "application/yaml"]
    document: Annotated[str, StringConstraints(min_length=1), AfterValidator(_postgres_text)]
    digest: Annotated[str, StringConstraints(pattern=DIGEST_PATTERN)] | None = None
    # A purpose for items whose document gives none.
    purpose: Identifier | None = None
    # For a usage agreement that cites no registered contract.
    providerId: Identifier | None = None
    selectors: Annotated[list[NameScope], Field(min_length=1)] | None = None

    @model_validator(mode="after")
    def provider_with_selectors(self):
        if (self.providerId is None) != (self.selectors is None):
            raise ValueError("Give providerId and selectors together")
        if self.providerId is not None and self.format != "DUAS":
            raise ValueError("providerId and selectors apply only to a usage agreement, whose contract may be absent")
        return self


IMPORT_MODELS = {"import_agreements": AgreementImport}


def _refuse(code, message, *location, **detail):
    return ServiceError(422, code, message, path="/data/document", documentPath=pointer(*location), **detail)


def _day(value, location):
    try:
        if not isinstance(value, str) or not _DATE.fullmatch(value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise _refuse("invalid_document", "Expected a calendar date such as 2026-12-20", *location) from None


def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _items(kind, document):
    """What each item of the document would propose, before contracts and authority are known."""
    if kind == "DUAS":
        info, provider = document["info"], document["provider"]
        start = _day(info["startDate"], ("info", "startDate"))
        end = _day(info["endDate"], ("info", "endDate")) if "endDate" in info else None
        item = {"item": {"agreement": document["id"]}, "agreementId": f"duas:{document['id']}",
                "contractId": _text(provider.get("dataContractId")), "purpose": _text(info["purpose"]),
                "status": info["status"], "validFrom": f"{start.isoformat()}T00:00:00Z"}
        if end is not None and end < start:
            raise _refuse("invalid_document", "The end date precedes the start date", "info", "endDate")
        if end is not None:
            # The end date is the last day of the agreement, so validity ends at the start of the next.
            item["validTo"] = f"{(end + timedelta(days=1)).isoformat()}T00:00:00Z"
        return [item]
    purpose = _text(document.get("description", {}).get("purpose"))
    names = [port["name"] for port in document.get("inputPorts", [])]
    for index, name in enumerate(names):
        if name in names[:index]:
            # A port's name is part of its agreement ID.
            raise _refuse("invalid_document", "Two input ports share a name", "inputPorts", index, "name")
    items = []
    for index, port in enumerate(document.get("inputPorts", [])):
        items.append({"item": {"inputPort": port["name"]}, "agreementId": f"odps:{document['id']}:{port['name']}",
                      "contractId": _text(port.get("contractId")), "contractVersion": _text(port.get("version")),
                      "purpose": purpose, "status": document.get("status"), "deprecated": port.get("deprecated") is True,
                      "location": ("inputPorts", index)})
    return items


def prepare(data):
    """Read, validate and check a document before the ledger lock. Returns the data to store, without the document,
    and the parsed record the lock needs."""
    computed = digest(data["document"])
    if data.get("digest", computed) != computed:
        raise ServiceError(422, "digest_mismatch", "The declared digest does not match the document", path="/data/digest",
                           declaredDigest=data["digest"], computedDigest=computed)
    kind = data["format"]
    document = _read(data["document"], data["mediaType"])
    if isinstance(document, AdapterFailure):
        raise ServiceError(422, "invalid_document", document.message.replace("Contract documents", "Documents"),
                           path="/data/document")
    if not isinstance(document, dict):
        raise _refuse("invalid_document", "The document is a mapping")
    stated = document.get(_VERSION_FIELD[kind])
    validator = _VALIDATORS.get((kind, stated)) if isinstance(stated, str) else None
    if validator is None:
        versions = ", ".join(version for format_, version in SCHEMA_REVISIONS if format_ == kind)
        raise _refuse("unsupported_document_version", f"GLineage imports {kind} {versions}", _VERSION_FIELD[kind])
    error = best_match(validator.iter_errors(document))
    if error is not None:
        raise _refuse("invalid_document", error.message, *error.absolute_path)
    # The ledger keeps documents for good, and GLineage records endpoints, not people.
    if kind == "DUAS" and "userId" in document["consumer"]:
        raise _refuse("consumer_is_person", "The usage agreement's consumer is a person. Import agreements whose "
                      "consumer is a team or a data product", "consumer", "userId")
    if kind == "ODPS" and document.get("team", {}).get("members"):
        raise _refuse("product_names_people", "The data product lists its team's members. Remove team.members "
                      "before importing, because GLineage keeps documents for good and records no people",
                      "team", "members")
    identity = {"id": document["id"]}
    if kind == "ODPS" and isinstance(document.get("version"), str):
        identity["version"] = document["version"]
    stored = {key: value for key, value in data.items() if key != "document"}
    return {**stored, "digest": computed}, {"format": kind, "version": stated, "identity": identity,
                                            "items": _items(kind, document)}


def import_key(parsed):
    return stable_key("import", parsed["format"], parsed["identity"]["id"], parsed["identity"].get("version", ""))


def _newest_first(rows):
    try:
        return sorted(rows, key=lambda row: (Version.parse(row["contract_version"]), row["contract_version"]), reverse=True)
    except ValueError:
        return sorted(rows, key=lambda row: row["position"], reverse=True)


def _contract(cursor, aliases, contract_id, version):
    """The provider, pinned version and selectors of the registered contract an item cites, or a reason code."""
    rows = cursor.execute(
        """SELECT c.provider_id, c.contract_type, c.contract_version, c.position,
                  e.payload -> 'parsed' -> 'datasets' AS datasets
             FROM contract_document c JOIN ledger_entry e USING (position)
            WHERE c.contract_id = %s""",
        (contract_id,),
    ).fetchall()
    if not rows:
        return "contract_not_registered"
    if len({canonical(row["provider_id"], aliases) for row in rows}) > 1:
        return "several_providers"
    if len({row["contract_type"] for row in rows}) > 1:
        return "several_contract_types"
    pinned = next((row for row in rows if row["contract_version"] == version), None)
    chosen = pinned or _newest_first(rows)[0]
    selectors = list({(identity["namespace"], identity["name"]): None
                      for dataset in chosen["datasets"] for identity in dataset["identities"]})
    if not selectors:
        return "no_matchable_dataset"
    return {"providerId": canonical(chosen["provider_id"], aliases),
            "selectors": [{"namespace": namespace, "name": name} for namespace, name in sorted(selectors)],
            "contractRefs": [{"type": chosen["contract_type"], "id": contract_id, "version": chosen["contract_version"]}],
            "pin": "document" if pinned else "newest_registered"}


_REASONS = {
    "rejected": "The usage agreement was rejected",
    "deprecated_port": "The input port is deprecated",
    "no_contract_cited": "The item cites no contract, and the import names no provider and selectors",
    "contract_not_registered": "No contract is registered under the ID the item cites",
    "several_providers": "More than one provider registered a contract under the ID the item cites",
    "several_contract_types": "Contracts of more than one type are registered under the ID the item cites",
    "no_matchable_dataset": "The contract names no dataset GLineage can match to OpenLineage",
    "no_purpose": "The document gives no purpose, and the import gives none",
}


def _listed(item, code):
    return {"item": item["item"], "reasonCode": code, "reason": _REASONS[code]}


def plan(cursor, checkpoint, actor, data, parsed, received_at):
    """The proposals an import would append, each with its parties and the agreement's revisions, and the items it
    lists without a proposal. Refuses the whole import if the principal can't propose any one of them."""
    aliases = load_aliases(cursor, checkpoint)
    revision_id = f"import-{data['digest'].removeprefix('sha256:')[:16]}"
    proposals, listed = [], []
    for item in parsed["items"]:
        if item["status"] == "rejected":
            listed.append(_listed(item, "rejected"))
            continue
        if item.get("deprecated"):
            listed.append(_listed(item, "deprecated_port"))
            continue
        if item["contractId"] is not None:
            found = _contract(cursor, aliases, item["contractId"], item.get("contractVersion"))
        elif data.get("providerId") is not None:
            found = {"providerId": data["providerId"], "selectors": data["selectors"], "contractRefs": [], "pin": None}
        else:
            found = "no_contract_cited"
        if isinstance(found, str):
            listed.append(_listed(item, found))
            continue
        purpose = item["purpose"] or data.get("purpose")
        if purpose is None:
            listed.append(_listed(item, "no_purpose"))
            continue
        origin = {"kind": "import", "format": parsed["format"], "formatVersion": parsed["version"],
                  "document": parsed["identity"], "digest": data["digest"], "item": item["item"]}
        if item["status"] is not None:
            origin["status"] = item["status"]
        if found["pin"] is not None:
            origin["contractPin"] = found["pin"]
        proposal = {"agreementId": item["agreementId"], "revisionId": revision_id, "providerId": found["providerId"],
                    "consumerId": data["consumerId"], "purpose": purpose, "selectors": found["selectors"],
                    "validFrom": item.get("validFrom") or received_at.isoformat().replace("+00:00", "Z")}
        if "validTo" in item:
            proposal["validTo"] = item["validTo"]
        if found["contractRefs"]:
            proposal["contractRefs"] = found["contractRefs"]
        try:
            proposal = Proposal.model_validate(proposal).model_dump(exclude_none=True)
        except ValueError as error:
            # The contract's provider can be the import's consumer, which no agreement can join to itself.
            raise ServiceError(422, "invalid_proposal", "The item would propose an agreement GLineage can't accept",
                               path="/data/consumerId", item=item["item"]) from error
        revisions, parties = authorize_command(cursor, checkpoint, actor, "propose_agreement", proposal)
        proposals.append(({**proposal, "origin": origin}, parties, revisions))
    return proposals, listed
