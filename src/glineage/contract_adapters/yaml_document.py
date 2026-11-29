"""Read YAML contract documents under the YAML 1.2 core schema, with the features replay cannot rely on refused.

PyYAML implements YAML 1.1, where `no` is false, `2024-01-01` is a date and `017` is octal. Contract documents are
read as YAML 1.2 core instead: only true and false are booleans, dates stay strings, and integers are decimal unless
prefixed. Anchors, aliases, merge keys, explicit tags, duplicate keys and non-string keys are refused, so a document
reads as one plain JSON-compatible value and cannot expand into a much larger one.
"""

import re

import yaml
from yaml.events import AliasEvent, MappingStartEvent, SequenceStartEvent
from yaml.nodes import MappingNode, ScalarNode

from ..contracts import MAX_JSON_DEPTH


class YamlRefused(ValueError):
    def __init__(self, message, *, too_deep=False):
        super().__init__(message)
        self.too_deep = too_deep


_STR = "tag:yaml.org,2002:str"
_INT = re.compile(r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+")
_FLOAT = re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)")


class _Loader(yaml.SafeLoader):
    # An empty table in the class itself, so no YAML 1.1 resolver is inherited. The 1.2 core resolvers follow.
    yaml_implicit_resolvers = {}

    def __init__(self, stream):
        super().__init__(stream)
        self._depth = 0

    def compose_node(self, parent, index):
        event = self.peek_event()
        if isinstance(event, AliasEvent) or getattr(event, "anchor", None) is not None:
            raise YamlRefused("Anchors and aliases are not accepted in contract documents")
        if getattr(event, "tag", None) is not None:
            raise YamlRefused(f"Explicit tags such as {event.tag} are not accepted in contract documents")
        collection = isinstance(event, (MappingStartEvent, SequenceStartEvent))
        if collection:
            self._depth += 1
            if self._depth > MAX_JSON_DEPTH:
                raise YamlRefused(f"Contract documents may nest at most {MAX_JSON_DEPTH} levels", too_deep=True)
        try:
            return super().compose_node(parent, index)
        finally:
            if collection:
                self._depth -= 1

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, MappingNode):
            raise YamlRefused("Expected a mapping")
        seen = set()
        for key, _ in node.value:
            if not isinstance(key, ScalarNode) or key.tag != _STR:
                raise YamlRefused("Mapping keys must be strings")
            if key.style is None and key.value == "<<":
                raise YamlRefused("Merge keys are not accepted in contract documents")
            if key.value in seen:
                raise YamlRefused(f"The mapping key {key.value!r} appears twice")
            seen.add(key.value)
        return super().construct_mapping(node, deep=deep)


def _integer(loader, node):
    value = loader.construct_scalar(node)
    sign, digits = (-1, value[1:]) if value[0] == "-" else (1, value.lstrip("+"))
    if digits.startswith("0o"):
        return int(digits[2:], 8)
    if digits.startswith("0x"):
        return int(digits[2:], 16)
    # YAML 1.2 reads 017 as seventeen, not as an octal fifteen.
    return sign * int(digits, 10)


def _number(loader, node):
    value = loader.construct_scalar(node)
    lowered = value.lower()
    if lowered.endswith(".inf"):
        return float("-inf") if value.startswith("-") else float("inf")
    if lowered == ".nan":
        return float("nan")
    return float(value)


_Loader.add_implicit_resolver("tag:yaml.org,2002:null", re.compile(r"^(?:~|null|Null|NULL|)$"), ["~", "n", "N", ""])
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
                              list("tTfF"))
_Loader.add_implicit_resolver("tag:yaml.org,2002:int", re.compile(rf"^(?:{_INT.pattern})$"), list("-+0123456789"))
_Loader.add_implicit_resolver("tag:yaml.org,2002:float", re.compile(rf"^(?:{_FLOAT.pattern})$"), list("-+.0123456789"))
_Loader.add_constructor("tag:yaml.org,2002:bool", lambda loader, node: loader.construct_scalar(node).lower() == "true")
_Loader.add_constructor("tag:yaml.org,2002:int", _integer)
_Loader.add_constructor("tag:yaml.org,2002:float", _number)


def _invalid(error):
    mark = getattr(error, "problem_mark", None)
    where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark is not None else ""
    problem = getattr(error, "problem", None) or getattr(error, "reason", None) or str(error)
    return YamlRefused(f"The document is not valid YAML: {problem}{where}")


def load_yaml(text: str):
    """Read one YAML document into plain dicts, lists, strings, numbers, booleans and None."""
    try:
        # The reader checks every character when it is created, so unprintable text fails here.
        loader = _Loader(text)
    except yaml.YAMLError as error:
        raise _invalid(error) from error
    try:
        node = loader.get_single_node()
        if node is None:
            raise YamlRefused("The document is empty")
        return loader.construct_document(node)
    except YamlRefused:
        raise
    except yaml.YAMLError as error:
        raise _invalid(error) from error
    except (RecursionError, ValueError) as error:
        # A number too long for Python to convert, or nesting deeper than the composer can follow.
        raise YamlRefused("The document holds a value GLineage cannot read") from error
    finally:
        loader.dispose()
