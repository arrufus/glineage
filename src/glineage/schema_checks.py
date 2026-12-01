"""Compare the schema an observation carries with the contract dataset its agreement cites.

A path names an attribute by its physical names from the top of the dataset, with [] for array items. The observed
schema facet gives the same paths through its nested fields, where the OpenLineage child `_element` is an array's
items. Types compare a contract property's physicalType with the observed type after normalization. The alias table
is part of the report rules, so it changes only with the rule version. See docs/m8-schema-drift-attributes-plan.md.
"""

import json
import re


ELEMENT = "_element"
ITEMS = "[]"
# Spellings of one SQL type, after lower-casing and collapsing whitespace. A name not listed stands for itself.
TYPE_ALIASES = {
    "int": "integer", "int4": "integer",
    "int8": "bigint",
    "character varying": "varchar",
    "bool": "boolean",
    "decimal": "numeric",
    "timestamp without time zone": "timestamp",
    "timestamp with time zone": "timestamptz",
}
# A base name, optional parameters, an optional trailing phrase such as "with time zone", then array brackets.
# A type with nested parentheses or angle brackets doesn't match, and compares as written.
_TYPE = re.compile(r"(?P<base>[a-z0-9_ ]+?) ?(?:\((?P<parameters>[^()]*)\))?(?P<phrase>(?: [a-z ]+)?)(?P<arrays>(?: ?\[\])*)")

# Why a contract property's presence couldn't be checked.
FIELDS_NOT_LISTED = "fields_not_listed"
FIELDS_TRUNCATED = "fields_truncated"
SCHEMA_SHOWS_COLUMNS_READ = "schema_shows_columns_read"


def normalized_type(value):
    """A type's base name through the alias table, and its parameters, or None when it gives none."""
    text = " ".join(value.lower().split())
    match = _TYPE.fullmatch(text)
    if match is None:
        return text, None
    base = " ".join((match["base"] + match["phrase"]).split())
    parameters = None if match["parameters"] is None else "".join(match["parameters"].split())
    return TYPE_ALIASES.get(base, base) + ITEMS * match["arrays"].count(ITEMS), parameters


def same_type(expected, observed):
    """Whether two types agree. When only one side gives parameters, such as varchar(255) and varchar, only base
    names are compared."""
    (expected_base, expected_parameters), (observed_base, observed_parameters) = (
        normalized_type(expected), normalized_type(observed))
    if expected_base != observed_base:
        return False
    return None in (expected_parameters, observed_parameters) or expected_parameters == observed_parameters


def observed_paths(fields):
    """Index a projected schema facet's fields by path, in the facet's order. A repeated name keeps its first field."""
    index = {}
    pending = [((), item) for item in reversed(fields)]
    while pending:
        parent, item = pending.pop()
        path = (*parent, ITEMS if item["name"] == ELEMENT else item["name"])
        if path not in index:
            index[path] = item
            if isinstance(item.get("fields"), list):
                pending.extend((path, child) for child in reversed(item["fields"]))
    return index


def _folded(path):
    return tuple(segment.casefold() for segment in path)


def compare(properties, fields, *, columns_read=False):
    """Compare a contract dataset's properties with an observed schema.

    Only the outermost of a missing or added structure is listed. An observed field counts as added only where the
    contract describes the attributes beside it, so a structure the contract leaves undescribed adds nothing. When
    the schema shows only the columns a job read, it can't show that an attribute is missing.
    """
    contract = {tuple(item["path"]): item for item in properties}
    observed = observed_paths(fields)
    result = {"missing": [], "retyped": [], "added": [], "presenceUnchecked": [], "typeUnchecked": []}
    for path, item in contract.items():
        if path in observed:
            expected, actual = item.get("physicalType"), observed[path].get("type")
            if expected is None or actual is None:
                result["typeUnchecked"].append(list(path))
            elif not same_type(expected, actual):
                result["retyped"].append({"path": list(path), "expected": expected, "observed": actual})
            continue
        # The nearest observed ancestor decides whether absence shows. An unobserved ancestor the contract defines
        # is reported in its place.
        depth = next(index for index in range(len(path) - 1, -1, -1) if index == 0 or path[:index] in observed)
        if any(path[:index] in contract for index in range(depth + 1, len(path))):
            continue
        anchor = observed.get(path[:depth]) if depth else None
        if anchor is not None and anchor.get("fieldsTruncated"):
            reason = FIELDS_TRUNCATED
        elif anchor is not None and not isinstance(anchor.get("fields"), list):
            reason = FIELDS_NOT_LISTED
        elif columns_read:
            reason = SCHEMA_SHOWS_COLUMNS_READ
        else:
            result["missing"].append(list(path))
            continue
        result["presenceUnchecked"].append({"path": list(path), "reason": reason})

    described = {path[:index] for path in contract for index in range(len(path))}
    for path in observed:
        if path not in contract and path not in described and path[:-1] in described:
            result["added"].append(list(path))
    missing = {_folded(path): path for path in result["missing"]}
    result["caseHints"] = [{"contract": missing[_folded(path)], "observed": path}
                           for path in result["added"] if _folded(path) in missing]
    return {key: value for key, value in result.items() if value}


def drifted(comparison):
    return bool(comparison.get("missing") or comparison.get("retyped"))


NO_SCHEMA_EVIDENCE = "no_schema_evidence"


def origin_dataset(data, namespace, name):
    """The provenance an observation keeps for its edge's dataset, or an empty mapping."""
    return next((item for item in data["originDatasets"] if item["dataset"] == {"namespace": namespace, "name": name}), {})


def shows_columns_read(origin, columns_read):
    """Whether an origin's schema is an input schema from a source registered as showing only the columns read.
    A provider's output schema describes the dataset it wrote, whatever its source's input schemas show."""
    return origin.get("direction") == "inputs" and origin.get("schemaReceiptId") in columns_read


def _cited(reference):
    """A contract reference as the agreement declares it, without its dataset mappings."""
    return {key: reference[key] for key in ("type", "id", "version", "versionRange", "digest") if key in reference}


class SchemaChecks:
    """A report's schema checks, from the contract catalog and source registrations at its checkpoint."""

    def __init__(self, catalog, columns_read=frozenset()):
        self._catalog = catalog
        # Schema receipts from sources registered as showing only the columns a job read in its input schemas.
        self.columns_read = columns_read
        self._comparisons = {}

    def _compare(self, candidate, fields, columns_read):
        # Successive deliveries usually carry the same schema, so each distinct pair is compared once per report.
        key = candidate.contract.receipt_id, candidate.dataset["name"], json.dumps(fields, sort_keys=True), columns_read
        if key not in self._comparisons:
            self._comparisons[key] = compare(candidate.dataset["properties"], fields, columns_read=columns_read)
        return self._comparisons[key]

    def checks(self, revision, data, namespace, name):
        """A check for each contract reference on the revision covering an observation, in the revision's order."""
        joins = self._catalog.joins(revision, namespace, name)
        if not joins:
            return []
        origin = origin_dataset(data, namespace, name)
        schema, receipt = origin.get("schema"), origin.get("schemaReceiptId")
        columns_read = shows_columns_read(origin, self.columns_read)
        result = []
        for reference, join in joins:
            check = {"status": "unknown", "agreement": revision.reference(), "eventTime": data["eventTime"],
                     "contractRef": _cited(reference)}
            if join.reason:
                check.update(reasonCode=join.reason, **join.detail)
            elif schema is None:
                check.update(contract=join.candidates[0].document(), reasonCode=NO_SCHEMA_EVIDENCE)
            else:
                # Under a range, the data conforms if it matches any covered version. Otherwise the highest is reported.
                chosen = None
                for candidate in join.candidates:
                    comparison = self._compare(candidate, schema["fields"], columns_read)
                    if chosen is None or not drifted(comparison):
                        chosen = candidate, comparison
                    if not drifted(comparison):
                        break
                candidate, comparison = chosen
                check.update(status="drift" if drifted(comparison) else "conforms", contract=candidate.document(),
                             **comparison)
            if receipt is not None:
                check["schemaReceiptId"] = receipt
            result.append(check)
        return result


def load_columns_read(cursor, checkpoint, rows):
    """The schema receipts, among these observations' input datasets, whose source's registration at the checkpoint
    says its input schemas show only the columns a job read."""
    receipts = sorted({item["schemaReceiptId"] for row in rows for item in row["data"]["originDatasets"]
                       if item["direction"] == "inputs" and "schemaReceiptId" in item})
    if not receipts:
        return frozenset()
    flagged = cursor.execute(
        """WITH schema_source AS (
               SELECT r.id::text AS receipt_id, e.payload #>> '{admission,sourceId}' AS source_id
                 FROM receipt r JOIN ledger_entry e USING (position)
                WHERE r.id = ANY(%s::uuid[])
           ), flagged AS (
               SELECT source.source_id
                 FROM (SELECT DISTINCT source_id FROM schema_source) source
                CROSS JOIN LATERAL (
                    SELECT payload -> 'data' AS data FROM ledger_entry
                     WHERE kind = 'register_source' AND payload #>> '{data,sourceId}' = source.source_id
                       AND position <= %s
                     ORDER BY position DESC LIMIT 1
                ) registration
                WHERE registration.data -> 'inputSchemaShowsColumnsRead' = 'true'::jsonb
           )
           SELECT receipt_id FROM schema_source JOIN flagged USING (source_id)""",
        (receipts, checkpoint),
    ).fetchall()
    return frozenset(row["receipt_id"] for row in flagged)
