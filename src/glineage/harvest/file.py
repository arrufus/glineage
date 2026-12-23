"""The file harvester: access history from a JSON Lines log, for a first trial and for platforms that export one.

Each line is one successful query or a statement about the log. A query names its ID, the time it started, the
identities that ran it, and the objects it read with their columns:

    {"queryId": "q-1", "at": "2026-11-23T10:05:00Z", "user": "LOOKER_SVC", "tag": "finance-dashboard",
     "objects": [{"namespace": "snowflake://acme", "name": "CRM.PUBLIC.CUSTOMER", "columns": ["ID", "SEGMENT"]}]}

The log says how far it is complete with a line such as {"finalThrough": "2026-11-23T11:00:00Z"}, and where its
history starts with {"availableFrom": "2026-11-01T00:00:00Z"}. The last of each wins, so a writer appends them.
"""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from .kit import HistoryUnavailable, ObjectRead, Platform, Read, utc


_TIME = {"type": "string", "format": "date-time"}
_NAME = {"type": "string", "minLength": 1}
LINE_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "oneOf": [
        {"type": "object", "required": ["queryId", "at", "objects"], "additionalProperties": False, "properties": {
            "queryId": _NAME, "at": _TIME, "user": _NAME, "role": _NAME, "tag": _NAME,
            "objects": {"type": "array", "items": {
                "type": "object", "required": ["namespace", "name"], "additionalProperties": False,
                "properties": {"namespace": _NAME, "name": _NAME, "columns": {"type": "array", "items": _NAME}}}}}},
        {"type": "object", "required": ["finalThrough"], "additionalProperties": False,
         "properties": {"finalThrough": _TIME}},
        {"type": "object", "required": ["availableFrom"], "additionalProperties": False,
         "properties": {"availableFrom": _TIME}},
    ],
}
_LINE = Draft202012Validator(LINE_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
SETTINGS_SCHEMA = {"type": "object", "required": ["path"], "additionalProperties": False,
                   "properties": {"path": _NAME}}


class FilePlatform(Platform):
    kind = "file"
    integration = "GLINEAGE_FILE"

    def __init__(self, settings, base=Path(".")):
        Draft202012Validator(SETTINGS_SCHEMA).validate(settings)
        path = Path(settings["path"])
        self.path = path if path.is_absolute() else base / path

    def _lines(self):
        with self.path.open(encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    document = json.loads(line)
                except ValueError as error:
                    raise ValueError(f"{self.path} line {number} isn't JSON: {error}") from None
                errors = list(_LINE.iter_errors(document))
                if errors:
                    raise ValueError(f"{self.path} line {number}: {errors[0].message}")
                yield document

    def _bounds(self):
        """The log's statements about itself. A line that isn't one, readable or not, is a read's concern."""
        final = available = None
        with self.path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    document = json.loads(line)
                except ValueError:
                    continue
                if isinstance(document, dict) and not list(_LINE.iter_errors(document)):
                    if "finalThrough" in document:
                        final = utc(document["finalThrough"])
                    elif "availableFrom" in document:
                        available = utc(document["availableFrom"])
        return final, available

    def final_through(self, now):
        final, _ = self._bounds()
        return min(final, now) if final else utc("1970-01-01T00:00:00Z")

    def reads(self, start, end):
        _, available = self._bounds()
        if available and start < available:
            raise HistoryUnavailable(f"the log holds history from {available.isoformat()}")
        result = []
        for document in self._lines():
            if "queryId" not in document:
                continue
            at = utc(document["at"])
            if start <= at < end:
                objects = tuple(ObjectRead(item["namespace"], item["name"], tuple(item.get("columns", ())))
                                for item in document["objects"])
                result.append(Read(document["queryId"], at, objects, user=document.get("user"),
                                   role=document.get("role"), tag=document.get("tag")))
        return result
