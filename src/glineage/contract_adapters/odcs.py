"""The ODCS adapter: Open Data Contract Standard major version 3, from v3.0.0 to v3.2.0.

Each document is validated against the official JSON Schema for its own apiVersion, pinned to a dated revision and
checked by SHA-256, because Bitol republishes schema files under an unchanged version. Changing a pin, or what the
adapter reads, changes the adapter version. See docs/m7-contract-registry-plan.md for the mapping rules.
"""

from hashlib import sha256
import json
import re

from jsonschema.exceptions import best_match
from jsonschema.validators import validator_for

from ..contracts import MAX_JSON_DEPTH, SCHEMAS, ContractError, parse_json_document
from .base import (
    AdapterFailure, AdapterIdentity, ContractIdentity, Dataset, DatasetIdentity, FormatIdentity, ParsedContract, Property,
    Unjoined, document_bytes, duplicate, pointer,
)
from .yaml_document import YamlRefused, load_yaml


SCHEMA_REVISIONS = {
    "v3.0.0": ("odcs-json-schema-v3.0.0.json", "421d1bbcead745784d91c3f198f45aaea536fbadbceb83f3bbfa5b4ad1305922"),
    "v3.0.1": ("odcs-json-schema-v3.0.1.json", "346408469a760b4a484f7ad3d7c6779de810b93761c8c11d3d7111f323273cc6"),
    "v3.0.2": ("odcs-json-schema-v3.0.2.json", "fc9d774ea73d13b473a52868eb8e66784f3a031794d1d22dd94d76f8c9c07c79"),
    "v3.1.0": ("odcs-json-schema-v3.1.0-20261117.json", "4819daa4449267bb84c027b75a929ce1cef513585051ee6e8a5d116aa9e98060"),
    "v3.2.0": ("odcs-json-schema-v3.2.0-20261117.json", "16ebaf8e8e295ed82044d11305396dbf8e09f04ce2fd3f57a8fe2d54becba601"),
}
_IDENTIFIER_LIMIT, _NAME_LIMIT = 512, 2048


def _validator(name, checksum):
    raw = SCHEMAS.joinpath("vendor", name).read_bytes()
    if sha256(raw).hexdigest() != checksum:
        raise RuntimeError(f"The vendored ODCS schema {name} does not match its pinned checksum")
    schema = json.loads(raw)
    # No registry is given, so a reference outside the schema fails instead of reaching the network.
    return validator_for(schema)(schema)


_VALIDATORS = {version: _validator(*revision) for version, revision in SCHEMA_REVISIONS.items()}


def _server_values(server, *fields):
    """The server's text for each field, or the reason the identity cannot be derived."""
    values = []
    for field in fields:
        value = server.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, str)) or value == "":
            return None, "server_fields_incomplete"
        values.append(str(value))
    return values, None


def _postgres(server, table):
    values, reason = _server_values(server, "host", "port", "database", "schema")
    return reason or (f"postgres://{values[0]}:{values[1]}", f"{values[2]}.{values[3]}.{table}")


def _mysql(server, table):
    values, reason = _server_values(server, "host", "port", "database")
    return reason or (f"mysql://{values[0]}:{values[1]}", f"{values[2]}.{table}")


def _bigquery(server, table):
    values, reason = _server_values(server, "project", "dataset")
    return reason or ("bigquery", f"{values[0]}.{values[1]}.{table}")


def _trino(server, table):
    values, reason = _server_values(server, "host", "port", "catalog", "schema")
    return reason or (f"trino://{values[0]}:{values[1]}", f"{values[2]}.{values[3]}.{table}")


def _kafka(server, table):
    values, reason = _server_values(server, "host")
    if reason:
        return reason
    if "," in values[0]:
        return "kafka_multiple_hosts"
    if not re.fullmatch(r"[^\s:,/]+:[0-9]+", values[0]):
        return "kafka_host_without_port"
    return f"kafka://{values[0]}", table


# The server types whose ODCS fields give every value the OpenLineage naming conventions need.
_IDENTITIES = {"postgres": _postgres, "postgresql": _postgres, "mysql": _mysql, "bigquery": _bigquery,
               "trino": _trino, "kafka": _kafka}


class _Invalid(Exception):
    def __init__(self, message, location):
        super().__init__(message)
        self.location = location


def _text(value, location, *, limit=_IDENTIFIER_LIMIT, optional=False):
    """Check a value the parsed record holds. Optional empty text counts as absent."""
    if value is None or optional and value == "":
        if optional:
            return None
        raise _Invalid("A required name is missing", location)
    if value == "" or len(value) > limit or "\x00" in value:
        raise _Invalid(f"Names must be 1 to {limit} characters without a null character", location)
    return value


def _identity(server, table, location):
    name = _text(server["server"], (*location, "server"))
    derive = _IDENTITIES.get(server["type"])
    if derive is None:
        return None, Unjoined(server=name, reason="server_type_unmapped")
    derived = derive(server, table)
    if isinstance(derived, str):
        return None, Unjoined(server=name, reason=derived)
    if any("${" in value for value in derived):
        # Variables take their values from an environment that replay does not have, so GLineage never substitutes.
        return None, Unjoined(server=name, reason="server_uses_variables")
    namespace, dataset = (_text(value, location, limit=_NAME_LIMIT) for value in derived)
    return DatasetIdentity(server=name, namespace=namespace, name=dataset), None


def _properties(items, parent, location):
    for index, item in enumerate(items):
        here = (*location, index)
        name = _text(item["name"], (*here, "name"))
        physical = _text(item.get("physicalName"), (*here, "physicalName"), optional=True)
        segment, source = (physical, "physicalName") if physical else (name, "name")
        yield from _property(item, [*parent, segment], name, here, source)


def _property(item, path, name, here, source):
    yield Property(
        path=path, name=name, logicalType=item.get("logicalType"),
        physicalType=_text(item.get("physicalType"), (*here, "physicalType"), optional=True),
        required=item.get("required", False),
        classification=_text(item.get("classification"), (*here, "classification"), optional=True),
    ), pointer(*here, source)
    yield from _properties(item.get("properties", []), path, (*here, "properties"))
    items = item.get("items")
    if isinstance(items, dict):
        # An array's items have no name of their own. Their path adds the segment [].
        name = _text(items.get("name"), (*here, "items", "name"), optional=True) or "[]"
        yield from _property(items, [*path, "[]"], name, (*here, "items"), "items")


def _datasets(data):
    objects = data.get("schema", [])
    failure = duplicate(((item["name"], pointer("schema", index, "name")) for index, item in enumerate(objects)),
                        "Two schema objects share a name")
    if failure:
        return failure
    servers = data.get("servers", [])
    datasets = []
    for index, item in enumerate(objects):
        location = ("schema", index)
        name = _text(item["name"], (*location, "name"))
        physical = _text(item.get("physicalName"), (*location, "physicalName"), optional=True)
        identities, unjoined = [], []
        for number, server in enumerate(servers):
            identity, missing = _identity(server, physical or name, ("servers", number))
            if identity:
                identities.append(identity)
            else:
                unjoined.append(missing)
        located = list(_properties(item.get("properties", []), [], (*location, "properties")))
        failure = duplicate(((tuple(entry.path), at) for entry, at in located), "Two properties share a path")
        if failure:
            return failure
        datasets.append(Dataset(name=name, physicalName=physical, identities=identities, unjoined=unjoined,
                                properties=[entry for entry, _ in located]))
    return datasets


def _read(document, media_type):
    if media_type == "application/json":
        body = document_bytes(document)
        if body is None:
            return AdapterFailure("contract_unreadable", "The document is not valid UTF-8 text")
        try:
            return parse_json_document(body)
        except ContractError as error:
            if error.code == "unsupported_value":
                return AdapterFailure("contract_invalid", f"Contract documents may nest at most {MAX_JSON_DEPTH} levels")
            return AdapterFailure("contract_unreadable", f"The document is not a JSON document: {error}")
    try:
        return load_yaml(document)
    except YamlRefused as error:
        return AdapterFailure("contract_invalid" if error.too_deep else "contract_unreadable", str(error))


class OdcsAdapter:
    contract_type = "ODCS"
    name = "odcs"
    version = "1.0.0"
    media_types = frozenset({"application/json", "application/yaml"})
    format_versions = tuple(SCHEMA_REVISIONS)
    schemas = {version: {"file": name, "sha256": checksum} for version, (name, checksum) in SCHEMA_REVISIONS.items()}

    def parse(self, document, media_type):
        data = _read(document, media_type)
        if isinstance(data, AdapterFailure):
            return data
        if not isinstance(data, dict):
            return AdapterFailure("contract_invalid", "A data contract is a mapping", pointer())
        stated = data.get("apiVersion")
        if not isinstance(stated, str):
            return AdapterFailure("contract_invalid", "A data contract names its apiVersion", pointer("apiVersion"))
        validator = _VALIDATORS.get(stated)
        if validator is None:
            return AdapterFailure("unsupported_contract_version",
                                  f"This adapter reads ODCS {', '.join(SCHEMA_REVISIONS)}, not {stated}",
                                  pointer("apiVersion"))
        error = best_match(validator.iter_errors(data))
        if error is not None:
            return AdapterFailure("contract_invalid", error.message, pointer(*error.absolute_path))
        try:
            identity = ContractIdentity(id=_text(data["id"], ("id",)), version=_text(data["version"], ("version",)))
            datasets = _datasets(data)
        except _Invalid as invalid:
            return AdapterFailure("contract_invalid", str(invalid), pointer(*invalid.location))
        if isinstance(datasets, AdapterFailure):
            return datasets
        return ParsedContract(
            adapter=AdapterIdentity(name=self.name, version=self.version),
            format=FormatIdentity(type=self.contract_type, version=stated),
            contract=identity,
            datasets=datasets,
        )
