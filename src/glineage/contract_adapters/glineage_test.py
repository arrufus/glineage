"""A minimal contract format that exists only to prove the adapter interface does not depend on ODCS.

It is not a production format. The service runs it only when GLINEAGE_CONTRACT_ADAPTERS names GLINEAGE-TEST.
"""

from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match

from ..contracts import MAX_JSON_DEPTH, ContractError, parse_json_document
from .base import (
    AdapterFailure, AdapterIdentity, ContractIdentity, Dataset, DatasetIdentity, FormatIdentity, ParsedContract, Property,
    document_bytes, duplicate, pointer,
)


FORMAT_PREFIX = "glineage-test-contract/"
FORMAT = FORMAT_PREFIX + "1"
# The same bounds as the parsed record: identifiers up to 512 characters, OpenLineage names up to 2,048, no nulls.
_TEXT = {"type": "string", "minLength": 1, "maxLength": 512, "pattern": "^[^\\x00]*$"}
_NAME = {"type": "string", "minLength": 1, "maxLength": 2048, "pattern": "^[^\\x00]*$"}
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["format", "id", "version", "datasets"],
    "additionalProperties": False,
    "properties": {
        "format": {"const": FORMAT},
        "id": _TEXT,
        "version": _TEXT,
        "datasets": {"type": "array", "items": {"$ref": "#/$defs/dataset"}},
    },
    "$defs": {
        "dataset": {
            "type": "object",
            "required": ["name", "properties"],
            "additionalProperties": False,
            "properties": {
                "name": _TEXT,
                "openLineage": {
                    "type": "object",
                    "required": ["namespace", "name"],
                    "additionalProperties": False,
                    "properties": {"namespace": _NAME, "name": _NAME},
                },
                "properties": {"type": "array", "items": {"$ref": "#/$defs/property"}},
            },
        },
        "property": {
            "type": "object",
            "required": ["name"],
            "additionalProperties": False,
            "properties": {
                "name": _TEXT,
                "logicalType": _TEXT,
                "physicalType": _TEXT,
                "required": {"type": "boolean"},
                "classification": _TEXT,
                "properties": {"type": "array", "items": {"$ref": "#/$defs/property"}},
            },
        },
    },
}
_VALIDATOR = Draft202012Validator(SCHEMA)


def _properties(items, parent, location):
    for index, item in enumerate(items):
        path = [*parent, item["name"]]
        here = (*location, index)
        yield Property(
            path=path, name=item["name"], logicalType=item.get("logicalType"), physicalType=item.get("physicalType"),
            required=item.get("required", False), classification=item.get("classification"),
        ), pointer(*here, "name")
        yield from _properties(item.get("properties", []), path, (*here, "properties"))


class GlineageTestAdapter:
    contract_type = "GLINEAGE-TEST"
    name = "glineage-test"
    version = "1.0.0"
    media_types = frozenset({"application/json"})
    format_versions = (FORMAT,)
    schemas = {}

    def parse(self, document, media_type):
        body = document_bytes(document)
        if body is None:
            return AdapterFailure("contract_unreadable", "The document is not valid UTF-8 text")
        try:
            data = parse_json_document(body)
        except ContractError as error:
            if error.code == "unsupported_value":
                return AdapterFailure("contract_invalid", f"Contract documents may nest at most {MAX_JSON_DEPTH} levels")
            return AdapterFailure("contract_unreadable", f"The document is not a JSON document: {error}")

        stated = data.get("format") if isinstance(data, dict) else None
        if isinstance(stated, str) and stated.startswith(FORMAT_PREFIX) and stated != FORMAT:
            return AdapterFailure("unsupported_contract_version", f"This adapter reads {FORMAT}, not {stated}",
                                  pointer("format"))
        error = best_match(_VALIDATOR.iter_errors(data))
        if error is not None:
            return AdapterFailure("contract_invalid", error.message, pointer(*error.absolute_path))

        # The schema bounds every value the record holds, so building the record cannot fail on document content.
        datasets = data["datasets"]
        failure = duplicate(((item["name"], pointer("datasets", index, "name")) for index, item in enumerate(datasets)),
                            "Two datasets share a name")
        if failure:
            return failure
        parsed = []
        for index, item in enumerate(datasets):
            located = list(_properties(item["properties"], [], ("datasets", index, "properties")))
            failure = duplicate(((tuple(entry.path), location) for entry, location in located),
                                "Two properties share a path")
            if failure:
                return failure
            identity = item.get("openLineage")
            parsed.append(Dataset(
                name=item["name"],
                identities=[DatasetIdentity(namespace=identity["namespace"], name=identity["name"])] if identity else [],
                unjoined=[],
                properties=[entry for entry, _ in located],
            ))
        return ParsedContract(
            adapter=AdapterIdentity(name=self.name, version=self.version),
            format=FormatIdentity(type=self.contract_type, version=FORMAT),
            contract=ContractIdentity(id=data["id"], version=data["version"]),
            datasets=parsed,
        )
