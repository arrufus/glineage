"""Offline validation for the OpenLineage wire contract."""

import json
from decimal import Decimal
from importlib.resources import files
import re

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


SCHEMAS = files("glineage").joinpath("schemas")
OPENLINEAGE_SCHEMA = json.loads(SCHEMAS.joinpath("vendor", "OpenLineage-2-0-2.json").read_text(encoding="utf-8"))
RUN_SCHEMA_URL = f'{OPENLINEAGE_SCHEMA["$id"]}#/$defs/RunEvent'
# Accepted facet schema versions, oldest first. Published versions are immutable. The last is current, and validation
# errors name it. Earlier versions stay accepted during their stated transition, because events already in ledgers
# carry them. See docs/m6-pilot-readiness.md for the transition policy. 0-3-0 adds only the share facet's read count,
# so the SDK writes 0-2-0 unless a facet has one, and services from 0.2.x still accept what it writes.
FACET_VERSIONS = ("0-1-0", "0-2-0", "0-3-0")
FACET_SCHEMAS = {
    version: json.loads(SCHEMAS.joinpath(f"GLineageFacets-{version}.json").read_text(encoding="utf-8"))
    for version in FACET_VERSIONS
}
FACET_SCHEMA = FACET_SCHEMAS[FACET_VERSIONS[-1]]
FACET_SCHEMA_URL = FACET_SCHEMA["$id"]
COMPATIBLE_FACET_SCHEMA_URL = FACET_SCHEMAS["0-2-0"]["$id"]
# Producers emit at most nanosecond precision. Event times index the graph, so precision is bounded.
MAX_FRACTION_DIGITS = 9
# Fixtures and producer payloads nest far less deeply. The bound keeps replay free of recursion limits.
MAX_JSON_DEPTH = 64
_EVENT_FRACTION = re.compile(r"[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}\.([0-9]+)")

_REGISTRY = Registry().with_resources(
    (schema["$id"], Resource.from_contents(schema))
    for schema in (OPENLINEAGE_SCHEMA, *FACET_SCHEMAS.values())
)
_FORMAT_CHECKER = Draft202012Validator.FORMAT_CHECKER
_RUN_VALIDATOR = Draft202012Validator(
    {"$ref": RUN_SCHEMA_URL, "required": ["eventType"]},
    registry=_REGISTRY,
    format_checker=_FORMAT_CHECKER,
)

_FACET_CLASSES = {
    ("job", "facets", "glineage_endpoint"): "GlineageEndpointJobFacet",
    ("inputs", "facets", "glineage_endpoint"): "GlineageEndpointDatasetFacet",
    ("outputs", "facets", "glineage_endpoint"): "GlineageEndpointDatasetFacet",
    ("inputs", "inputFacets", "glineage_agreement"): "GlineageAgreementInputDatasetFacet",
    ("outputs", "outputFacets", "glineage_agreement"): "GlineageAgreementOutputDatasetFacet",
    ("inputs", "inputFacets", "glineage_share"): "GlineageShareInputDatasetFacet",
    ("outputs", "outputFacets", "glineage_share"): "GlineageShareOutputDatasetFacet",
}
_FACET_VALIDATORS = {
    (schema["$id"], name): Draft202012Validator(
        {"$ref": f'{schema["$id"]}#/$defs/{name}'},
        registry=_REGISTRY,
        format_checker=_FORMAT_CHECKER,
    )
    for schema in FACET_SCHEMAS.values()
    for name in set(_FACET_CLASSES.values())
}


class ContractError(ValueError):
    def __init__(self, code: str, message: str, path: tuple = ()):
        super().__init__(message)
        self.code = code
        self.path = path


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("malformed_event", "JSON object contains a duplicate key")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ContractError("malformed_event", "JSON numbers must be finite")


def check_depth(document, limit=MAX_JSON_DEPTH):
    """Reject documents whose objects and arrays nest more than `limit` levels."""
    pending = [(document, 1)]
    while pending:
        value, depth = pending.pop()
        if isinstance(value, dict):
            children = value.values()
        elif isinstance(value, list):
            children = value
        else:
            continue
        if depth > limit:
            raise ContractError("unsupported_value", f"JSON objects and arrays may nest at most {limit} levels")
        pending.extend((child, depth + 1) for child in children)


def parse_json_document(body: bytes, *, max_depth=MAX_JSON_DEPTH):
    """Decode strict JSON, preserving numeric precision."""
    try:
        document = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique_keys,
            parse_constant=_invalid_constant,
            parse_float=Decimal,
        )
    except ContractError:
        raise
    except (ValueError, ArithmeticError, RecursionError) as error:
        raise ContractError("malformed_event", "Expected a UTF-8 JSON document") from error
    if max_depth is not None:
        check_depth(document, max_depth)
    return document


def parse_run_event(body: bytes) -> dict:
    """Parse a UTF-8 HTTP body and validate it before admission."""
    event = parse_json_document(body)
    validate_run_event(event)
    return event


def _facet_validator(name, facet):
    """Select the accepted schema version the facet names, or the current one so the error names what is expected."""
    url = facet.get("_schemaURL") if isinstance(facet, dict) else None
    if isinstance(url, str):
        schema_id, _, pointer = url.partition("#")
        if pointer == f"/$defs/{name}" and (schema_id, name) in _FACET_VALIDATORS:
            return _FACET_VALIDATORS[schema_id, name]
    return _FACET_VALIDATORS[FACET_SCHEMA_URL, name]


def validate_facet(name, facet, path=()):
    error = next(_facet_validator(name, facet).iter_errors(facet), None)
    if error is not None:
        raise ContractError("invalid_facet", error.message, (*path, *error.absolute_path))


def validate_run_event(event: object) -> None:
    if not isinstance(event, dict) or not isinstance(event.get("schemaURL"), str):
        raise ContractError("malformed_event", "A run event requires a schemaURL", ("schemaURL",))
    check_depth(event)
    core_url = OPENLINEAGE_SCHEMA["$id"]
    if event["schemaURL"] in (f"{core_url}#/$defs/JobEvent", f"{core_url}#/$defs/DatasetEvent"):
        raise ContractError("unsupported_event", "Static lineage events are outside the ingest contract")
    if event["schemaURL"] not in (core_url, RUN_SCHEMA_URL):
        raise ContractError("unsupported_schema", "Unsupported OpenLineage run schema", ("schemaURL",))
    if "run" not in event and ("dataset" in event or "job" in event and "eventType" not in event):
        raise ContractError("unsupported_event", "Static lineage events are outside the ingest contract")

    error = next(_RUN_VALIDATOR.iter_errors(event), None)
    if error is not None:
        raise ContractError("malformed_event", error.message, tuple(error.absolute_path))
    fraction = _EVENT_FRACTION.search(event["eventTime"])
    if fraction and len(fraction.group(1).rstrip("0")) > MAX_FRACTION_DIGITS:
        raise ContractError("unsupported_value", "Event time precision may not exceed nanoseconds", ("eventTime",))

    locations = [((), event), (("job",), event["job"]), (("run",), event["run"])]
    for direction in ("inputs", "outputs"):
        locations.extend(((direction, index), dataset) for index, dataset in enumerate(event.get(direction, [])))

    for path, entity in locations:
        for container in ("facets", "inputFacets", "outputFacets"):
            facets = entity.get(container)
            if not isinstance(facets, dict):
                continue
            for key, value in facets.items():
                if not key.startswith("glineage_"):
                    continue
                facet_path = (*path, container, key)
                facet_class = _FACET_CLASSES.get((path[0] if path else "", container, key))
                if facet_class is None:
                    raise ContractError("invalid_facet_placement", "Unsupported GLineage facet placement", facet_path)
                validate_facet(facet_class, value, facet_path)
