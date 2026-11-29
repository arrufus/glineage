"""The contract adapter interface, the parsed contract record, and the checks every adapter's result passes."""

from dataclasses import dataclass, field
from typing import Annotated, Protocol

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..models import Identifier, _postgres_text


# Codes an adapter may return. The registry adds its own codes, such as digest_mismatch, before an adapter runs.
FAILURE_CODES = frozenset({
    "contract_unreadable", "unsupported_contract_version", "contract_invalid", "contract_identity_mismatch",
})
Name = Annotated[str, StringConstraints(min_length=1, max_length=2048), AfterValidator(_postgres_text)]


@dataclass(frozen=True)
class AdapterFailure:
    """A reasoned refusal. The pointer, when present, is a JSON pointer into the document."""

    code: str
    message: str
    pointer: str | None = None
    detail: dict = field(default_factory=dict)


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class AdapterIdentity(_Record):
    name: Identifier
    version: Identifier


class FormatIdentity(_Record):
    type: Identifier
    version: Identifier


class ContractIdentity(_Record):
    id: Identifier
    version: Identifier


class DatasetIdentity(_Record):
    server: Identifier | None = None
    namespace: Name
    name: Name


class Unjoined(_Record):
    server: Identifier
    reason: Identifier


class Property(_Record):
    path: Annotated[list[Identifier], Field(min_length=1)]
    name: Identifier
    logicalType: Identifier | None = None
    physicalType: Identifier | None = None
    required: bool
    classification: Identifier | None = None


class Dataset(_Record):
    name: Identifier
    physicalName: Identifier | None = None
    identities: list[DatasetIdentity]
    unjoined: list[Unjoined]
    properties: list[Property]

    @model_validator(mode="after")
    def unique_paths(self):
        paths = [tuple(item.path) for item in self.properties]
        if len(set(paths)) != len(paths):
            raise ValueError("Property paths must be unique within a dataset")
        return self


class ParsedContract(_Record):
    """What an adapter returns for a readable document. Registration stores it in the ledger as `document()`."""

    adapter: AdapterIdentity
    format: FormatIdentity
    contract: ContractIdentity
    datasets: list[Dataset]

    @model_validator(mode="after")
    def unique_datasets(self):
        names = [item.name for item in self.datasets]
        if len(set(names)) != len(names):
            raise ValueError("Dataset names must be unique within a contract")
        return self

    def document(self):
        return self.model_dump(mode="json", exclude_none=True)


class ContractAdapter(Protocol):
    """Parses one contract type. `parse` is a pure function: no network, files, clock or environment."""

    contract_type: str
    name: str
    # Changes whenever the adapter's output for any document could change.
    version: str
    media_types: frozenset[str]
    # The format versions it reads, and any schema files it pins, for the compatibility matrix.
    format_versions: tuple[str, ...]
    schemas: dict[str, dict[str, str]]

    def parse(self, document: str, media_type: str) -> ParsedContract | AdapterFailure: ...


class AdapterDefect(RuntimeError):
    """An adapter broke the interface. This is a bug in GLineage, never a property of the document."""


def pointer(*parts) -> str:
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def duplicate(entries, message):
    """Return a failure at the second of two entries that share a key. Entries are (key, pointer) pairs."""
    seen = set()
    for key, location in entries:
        if key in seen:
            return AdapterFailure("contract_invalid", message, location)
        seen.add(key)
    return None


def document_bytes(document: str):
    try:
        return document.encode("utf-8")
    except UnicodeEncodeError:
        return None


def parse_contract(adapter: ContractAdapter, document: str, media_type: str, *, contract_id: str, version: str):
    """Parse a document for registration, and check that it is the contract version the command names."""
    if media_type not in adapter.media_types:
        accepted = ", ".join(sorted(adapter.media_types))
        return AdapterFailure("contract_unreadable", f"The {adapter.contract_type} adapter reads {accepted}",
                              detail={"mediaType": media_type})
    result = adapter.parse(document, media_type)
    if isinstance(result, AdapterFailure):
        if result.code not in FAILURE_CODES or result.code == "contract_identity_mismatch":
            raise AdapterDefect(f"{adapter.name} returned the failure code {result.code!r}")
        return result
    if not isinstance(result, ParsedContract):
        raise AdapterDefect(f"{adapter.name} returned {type(result).__name__}, not a parsed contract")
    if (result.adapter != AdapterIdentity(name=adapter.name, version=adapter.version)
            or result.format.type != adapter.contract_type):
        raise AdapterDefect(f"{adapter.name} did not name itself and its contract type in its result")
    for name, expected in (("id", contract_id), ("version", version)):
        stated = getattr(result.contract, name)
        if stated != expected:
            return AdapterFailure(
                "contract_identity_mismatch", f"The document's {name} is {stated!r}, but the command names {expected!r}",
                detail={"field": name, "documentValue": stated, "commandValue": expected},
            )
    return result
