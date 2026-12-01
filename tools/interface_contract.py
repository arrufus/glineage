"""Check the API exchanges the browser tests recorded against the OpenAPI contract.

Each exchange must name a documented operation, use only the query parameters it declares, and get a status it
declares. Its request body and its response body must validate against the operation's schemas. The figures on each
screen are compared with the API by the browser tests themselves.
"""

from collections import Counter
import json
import re

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
import yaml

from check_m1 import ROOT
from glineage.contracts import OPENLINEAGE_SCHEMA


OPENAPI = ROOT / "contracts" / "openapi.yaml"
VENDOR = ROOT / "src" / "glineage" / "schemas" / "vendor" / "OpenLineage-2-0-2.json"
METHODS = ("get", "post", "put", "patch", "delete")


def _pointer(*parts):
    return "#/" + "/".join(str(part).replace("~", "~0").replace("/", "~1") for part in parts)


class Contract:
    def __init__(self):
        self.document = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
        self.uri = OPENAPI.as_uri()
        schema = json.loads((ROOT / "conformance" / "case-v1.schema.json").read_text(encoding="utf-8"))["$schema"]
        self.registry = Registry().with_resources((
            (self.uri, Resource.from_contents({"$schema": schema, **self.document})),
            (VENDOR.as_uri(), Resource.from_contents(OPENLINEAGE_SCHEMA)),
        ))
        # Literal paths before templated ones, so /reports/preview isn't read as a report ID.
        self.paths = sorted(self.document["paths"], key=lambda path: (path.count("{"), path))

    def operation(self, method, path):
        for template in self.paths:
            pattern = "^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(template)) + "$"
            if re.match(pattern, path) and method.lower() in self.document["paths"][template]:
                return template
        return None

    def validator(self, *parts):
        return Draft202012Validator({"$ref": self.uri + _pointer(*parts)}, registry=self.registry,
                                    format_checker=Draft202012Validator.FORMAT_CHECKER)

    def follow(self, node):
        """A response or parameter object, following its $ref into components."""
        while isinstance(node, dict) and "$ref" in node:
            target = self.document
            for part in node["$ref"].removeprefix("#/").split("/"):
                target = target[part.replace("~1", "/").replace("~0", "~")]
            node = target
        return node

    def check(self, exchange):
        """The problems with one recorded exchange, as sentences."""
        method, path, status = exchange["method"].lower(), exchange["path"], str(exchange["status"])
        template = self.operation(method, path)
        if template is None:
            return [f"{method.upper()} {path} is not a documented operation"]
        item = self.document["paths"][template]
        operation = item[method]
        problems = []
        declared = {self.follow(parameter)["name"] for parameter in (*item.get("parameters", ()), *operation.get("parameters", ()))
                    if self.follow(parameter)["in"] == "query"}
        for name, _ in exchange["query"]:
            if name not in declared:
                problems.append(f"{method.upper()} {template} sent the undeclared query parameter {name}")
        if exchange["request"] is not None and "requestBody" in operation:
            problems += self._validate(exchange["request"], f"{method.upper()} {template} request",
                                       "paths", template, method, "requestBody", "content", "application/json", "schema")
        responses = operation["responses"]
        key = status if status in responses else "default" if "default" in responses else None
        if key is None:
            return problems + [f"{method.upper()} {template} returned the undeclared status {status}"]
        response = responses[key]
        if "$ref" in response:
            parts = response["$ref"].removeprefix("#/").split("/")
            response = self.follow(response)
        else:
            parts = ["paths", template, method, "responses", key]
        if "application/json" in response.get("content", {}) and exchange["body"] is not None:
            problems += self._validate(exchange["body"], f"{method.upper()} {template} {status} response",
                                       *parts, "content", "application/json", "schema")
        return problems

    def _validate(self, document, what, *parts):
        errors = sorted(self.validator(*parts).iter_errors(document), key=lambda error: list(error.absolute_path))
        return [f"{what} at /{'/'.join(map(str, error.absolute_path))}: {error.message[:300]}" for error in errors[:5]]


def check_log(path):
    """Check every exchange in a log the browser tests wrote. Returns the operations seen and the problems found."""
    contract = Contract()
    seen, problems = Counter(), []
    for line in path.read_text(encoding="utf-8").splitlines():
        exchange = json.loads(line)
        template = contract.operation(exchange["method"], exchange["path"])
        seen[f"{exchange['method']} {template or exchange['path']}"] += 1
        problems += contract.check(exchange)
    return seen, sorted(set(problems))
