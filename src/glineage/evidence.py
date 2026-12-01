"""Normalized run evidence: the fields the supported rules read, exact JSON text and a comparison digest."""

from decimal import Decimal
from hashlib import sha256
import json


# Facets read by admission, projection, transit derivation and reconciliation.
_JOB_FACETS = ("jobType", "glineage_endpoint")
# From M9, `tags` too, for classification claims. Deduplication digests the whole event, so a retry of an event
# received before then still matches it.
_DATASET_FACETS = ("glineage_endpoint", "schema", "version", "columnLineage", "inputStatistics", "outputStatistics", "tags")
_ACTIVITY_FACETS = ("glineage_agreement", "glineage_share", "inputStatistics", "outputStatistics")


def _pick(facets, keys):
    return {key: facets[key] for key in keys if key in facets}


def retained_event(event, event_time):
    """Keep the fields the rules use. Unrelated facets remain only in the removable raw payload."""
    result = {key: event[key] for key in ("eventType", "producer", "schemaURL") if key in event}
    result["eventTime"] = event_time
    result["run"] = {"runId": event["run"]["runId"]}
    job = {"namespace": event["job"]["namespace"], "name": event["job"]["name"]}
    if isinstance(event["job"].get("facets"), dict):
        job["facets"] = _pick(event["job"]["facets"], _JOB_FACETS)
    result["job"] = job
    for direction, container in (("inputs", "inputFacets"), ("outputs", "outputFacets")):
        if direction not in event:
            continue
        datasets = []
        for dataset in event[direction]:
            item = {"namespace": dataset["namespace"], "name": dataset["name"]}
            if isinstance(dataset.get("facets"), dict):
                item["facets"] = _pick(dataset["facets"], _DATASET_FACETS)
            if isinstance(dataset.get(container), dict):
                item[container] = _pick(dataset[container], _ACTIVITY_FACETS)
            datasets.append(item)
        result[direction] = datasets
    return result


def encode_json(value):
    """Serialize parsed JSON exactly, writing decimal numbers as they were received."""
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(key)}:{encode_json(item)}" for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(encode_json(item) for item in value) + "]"
    if isinstance(value, Decimal):
        return str(value)
    return json.dumps(value)


def _number(value):
    sign, digits, exponent = Decimal(value).as_tuple()
    digits = list(digits)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1
    if digits == [0]:
        return "0"
    return f"{'-' if sign else ''}{''.join(map(str, digits))}E{exponent}"


def _canonical(value):
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(key)}:{_canonical(value[key])}" for key in sorted(value)) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_canonical(item) for item in value) + "]"
    if isinstance(value, bool) or value is None:
        return json.dumps(value)
    if isinstance(value, (int, Decimal)):
        return _number(value)
    return json.dumps(value)


def canonical_digest(value):
    """Digest JSON values, ignoring object key order and numeric formatting, as JSONB equality does."""
    return sha256(_canonical(value).encode("ascii")).hexdigest()
