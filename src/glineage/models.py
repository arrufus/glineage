"""API input models, endpoint identities, and exact UTC instants."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR, localcontext
from hashlib import sha256
import json
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator


_RFC3339 = re.compile(
    r"(?P<whole>[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.(?P<fraction>[0-9]+))?(?P<offset>[Zz]|[+-][0-9]{2}:[0-9]{2})\Z"
)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
PROVISIONAL_PREFIX = "urn:glineage:unregistered:"


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str, **detail):
        super().__init__(message)
        self.status = status
        self.code = code
        self.detail = detail

    def body(self):
        return {"code": self.code, "message": str(self), **self.detail}


@dataclass(frozen=True, order=True)
class Instant:
    second: int
    fraction: str = ""

    @classmethod
    def parse(cls, value: str):
        match = _RFC3339.fullmatch(value)
        if not match:
            raise ValueError("Expected an RFC 3339 date and time with an offset")
        offset = match["offset"].upper()
        if offset != "Z" and (int(offset[1:3]) > 23 or int(offset[4:]) > 59):
            raise ValueError("Invalid UTC offset")
        clock = datetime.fromisoformat(match["whole"] + offset).astimezone(timezone.utc)
        elapsed = clock - _EPOCH
        return cls(elapsed.days * 86_400 + elapsed.seconds, (match["fraction"] or "").rstrip("0"))

    def isoformat(self):
        whole = datetime.fromtimestamp(self.second, timezone.utc).isoformat(timespec="seconds")[:-6]
        return whole + (f".{self.fraction}" if self.fraction else "") + "Z"

    def minus(self, seconds):
        delta = Decimal(seconds)
        places = max(len(self.fraction), 0, -delta.as_tuple().exponent)
        digits = max(len(str(abs(self.second))), delta.adjusted() + 1)
        with localcontext() as context:
            context.prec = digits + places + 2
            exact = Decimal(self.second) + Decimal("0." + self.fraction) - delta
            second = int(exact.to_integral_value(rounding=ROUND_FLOOR))
            fraction = format(exact - second, "f").partition(".")[2].rstrip("0")
        return Instant(second, fraction)

    def seconds_since(self, earlier):
        whole = self.second - earlier.second
        with localcontext() as context:
            context.prec = len(str(abs(whole))) + max(len(self.fraction), len(earlier.fraction)) + 2
            return Decimal(whole) + Decimal("0." + self.fraction) - Decimal("0." + earlier.fraction)


def stable_key(*parts: str) -> str:
    encoded = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return sha256(encoded).hexdigest()


def _postgres_text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Text may not contain a null character")
    value.encode("utf-8")
    return value


def _selector(value: str) -> str:
    if "*" in value[:-1]:
        raise ValueError("A selector may use one terminal '*' as a prefix wildcard")
    return value


Identifier = Annotated[str, StringConstraints(min_length=1, max_length=512), AfterValidator(_postgres_text)]
Namespace = Annotated[str, StringConstraints(max_length=2048), AfterValidator(_postgres_text)]
DatasetName = Annotated[str, StringConstraints(min_length=1, max_length=2048), AfterValidator(_postgres_text)]
Selector = Annotated[
    str, StringConstraints(min_length=1, max_length=2048), AfterValidator(_postgres_text), AfterValidator(_selector)
]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Counterparty(InputModel):
    name: Identifier
    type: Identifier


class EndpointCommand(InputModel):
    endpointId: Identifier
    endpointType: Literal["application", "data_store", "api", "report", "model", "agent", "boundary"]
    environment: Identifier
    partyId: Identifier
    transit: bool = False
    direction: Literal["inbound", "outbound"] | None = None
    counterparty: Counterparty | None = None

    @model_validator(mode="after")
    def validate_identity(self):
        if self.endpointId.startswith(PROVISIONAL_PREFIX):
            raise ValueError("Endpoint identity uses the reserved provisional prefix")
        if self.endpointType == "boundary":
            if self.direction is None or self.counterparty is None:
                raise ValueError("Boundary endpoints require direction and counterparty")
        elif self.direction is not None or self.counterparty is not None:
            raise ValueError("Direction and counterparty are boundary attributes")
        return self


class NameScope(InputModel):
    namespace: Namespace
    name: Selector


def _timestamp(value):
    try:
        return Instant.parse(value).isoformat()
    except (OverflowError, OSError, ValueError) as error:
        raise ValueError("Expected an RFC 3339 timestamp with a timezone offset") from error


Timestamp = Annotated[str, AfterValidator(_timestamp)]


class TimeInterval(InputModel):
    start: Timestamp
    end: Timestamp

    @model_validator(mode="after")
    def order_bounds(self):
        if Instant.parse(self.start) >= Instant.parse(self.end):
            raise ValueError("The interval end must follow its start")
        return self


class MonitoringScope(InputModel):
    scopeId: Identifier
    sourceId: Identifier
    endpointId: Identifier
    direction: Literal["inbound", "outbound"]
    dataset: NameScope
    counterpartyEndpointIds: Annotated[list[Identifier], Field(min_length=1)] | None = None
    allCounterparties: Literal[True] | None = None
    effectiveFrom: Timestamp
    effectiveTo: Timestamp | None = None
    heartbeatSeconds: Annotated[int, Field(gt=0)] | None = None
    # A harvester attests coverage from a platform's own history, which CV-2 ranks below instrumentation on a tie.
    coverageLevel: Literal["instrumented", "harvested"] | None = None

    @model_validator(mode="after")
    def validate_scope(self):
        if (self.counterpartyEndpointIds is None) == (self.allCounterparties is None):
            raise ValueError("Select one or more counterparties or explicitly select all counterparties")
        if self.effectiveTo and Instant.parse(self.effectiveTo) <= Instant.parse(self.effectiveFrom):
            raise ValueError("The scope end must follow its start")
        if self.counterpartyEndpointIds and len(set(self.counterpartyEndpointIds)) != len(self.counterpartyEndpointIds):
            raise ValueError("Counterparty IDs must be unique")
        return self


class ScopeClosure(InputModel):
    scopeId: Identifier
    effectiveTo: Timestamp


class CoverageCommand(InputModel):
    commandId: Identifier
    kind: Literal["heartbeat", "checkpoint", "gap", "repair"]
    scopeId: Identifier
    observedAt: Timestamp | None = None
    interval: TimeInterval | None = None
    supersedesReceiptId: Annotated[str, AfterValidator(lambda value: str(UUID(value)))] | None = None
    reason: Annotated[str, StringConstraints(min_length=1), AfterValidator(_postgres_text)] | None = None

    @model_validator(mode="after")
    def validate_fields(self):
        if self.kind == "heartbeat":
            if self.interval is not None or self.supersedesReceiptId is not None:
                raise ValueError("A heartbeat records a signal time")
        elif self.observedAt is not None:
            raise ValueError("observedAt applies to heartbeats")
        if self.kind in ("checkpoint", "gap") and self.interval is None:
            raise ValueError("Checkpoints and gaps require an interval")
        if self.kind in ("gap", "repair") and not self.reason:
            raise ValueError("Gaps and repairs require a reason")
        if self.kind == "gap" and self.supersedesReceiptId is not None:
            raise ValueError("Record a gap with the affected interval")
        if self.kind == "repair" and self.supersedesReceiptId is None:
            raise ValueError("Repair must identify the gap or invalidation receipt")
        return self


class MappingCommand(NameScope):
    entityKind: Literal["job", "dataset"]
    endpointId: Identifier
    processingType: Literal["batch", "streaming", "long_running"] | None = None
    requireDeliveryMarker: bool | None = None

    @model_validator(mode="after")
    def validate_run_policy(self):
        if self.entityKind != "job" and (self.processingType is not None or self.requireDeliveryMarker is not None):
            raise ValueError("Delivery policy applies to job mapping rules")
        if self.processingType == "batch" and self.requireDeliveryMarker:
            raise ValueError("A batch job does not use streaming delivery markers")
        return self


class AliasCommand(InputModel):
    fromEndpointId: Identifier
    toEndpointId: Identifier


class EventCorrection(InputModel):
    commandId: Identifier
    supersedesReceiptId: Identifier
    reason: Annotated[str, StringConstraints(min_length=1), AfterValidator(_postgres_text)]
    action: Literal["replace", "withdraw"]
    replacement: dict | None = None

    @model_validator(mode="after")
    def validate_replacement(self):
        if self.action == "replace" and self.replacement is None:
            raise ValueError("Replacement requires a run event")
        if self.action == "withdraw" and "replacement" in self.model_fields_set:
            raise ValueError("Withdrawal accepts only a receipt and reason")
        return self


class SourceCommand(InputModel):
    sourceId: Identifier
    environment: Identifier
    jobScopes: list[NameScope]
    jobEndpointIds: list[Identifier] = Field(default_factory=list)
    delegatedEndpointIds: list[Identifier] = Field(default_factory=list)
    # Set only for an integration whose input schema facets list just the columns a job read. Reports read the
    # registration as of their checkpoint, so a change applies to later reports.
    inputSchemaShowsColumnsRead: bool = False


REGISTRY_MODELS = {
    "register_endpoint": EndpointCommand,
    "register_mapping": MappingCommand,
    "register_source": SourceCommand,
    "register_scope": MonitoringScope,
    "close_scope": ScopeClosure,
    "set_alias": AliasCommand,
}


class RegistryCommand(InputModel):
    version: Literal[1]
    commandId: Identifier
    kind: Identifier
    data: dict


MAX_CHECKPOINT = 2**63 - 1


class ReportRequest(InputModel):
    reportEnd: str | None = None
    lookbackSeconds: Annotated[int, Field(ge=1)] | None = None
    environment: Identifier | None = None
    minCheckpoint: Annotated[int, Field(ge=0, le=MAX_CHECKPOINT)] | None = None


def selector_matches(selector: str, name: str) -> bool:
    return name.startswith(selector[:-1]) if selector.endswith("*") else selector == name


def provisional_endpoint(kind: str, environment: str, namespace: str, name: str):
    return {
        "endpointId": PROVISIONAL_PREFIX + stable_key(kind, environment, namespace, name),
        "environment": environment,
        "registered": False,
        "unmatched": {"entityKind": kind, "namespace": namespace, "name": name},
    }
