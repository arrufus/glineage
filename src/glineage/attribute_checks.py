"""Compare the attributes an observation shows moved with the attributes its agreement permits.

The basis is the observation's column lineage for the dataset or, without it, the input schema from a source
registered as showing only the columns a job read. Without either, the check is unknown, never permitted. Names
compare as written, and a permitted name also permits the names beneath it, so `address` permits `address.city`.
See docs/m8-schema-drift-attributes-plan.md.
"""

from .schema_checks import origin_dataset, shows_columns_read


COLUMN_LINEAGE = "columnLineage"
INPUT_SCHEMA = "inputSchema"
NO_COLUMN_EVIDENCE = "no_column_evidence"
LINEAGE_OMITS_DATASET = "lineage_omits_dataset"
LINEAGE_INCOMPLETE = "lineage_incomplete"


def is_permitted(name, permitted):
    return any(name == item or name.startswith(item + ".") for item in permitted)


def column_basis(data, namespace, name, columns_read):
    """The attributes an observation shows were read or moved, as M8 counts column evidence.

    Returns the basis, the attributes, the lineage flags and the input schema's receipt, or a reason code when the
    observation has no column evidence. Agreement drafts read the same evidence.
    """
    evidence = data.get("columnEvidence")
    origin = origin_dataset(data, namespace, name)
    if evidence is not None and (evidence["attributes"] or not evidence.get("lineageOmitsDataset")):
        flags = {key: True for key in ("lineageOmitsDataset", "lineageIncomplete") if evidence.get(key)}
        return COLUMN_LINEAGE, evidence["attributes"], flags, None
    if shows_columns_read(origin, columns_read):
        names = dict.fromkeys(item["name"] for item in origin["schema"]["fields"])
        return INPUT_SCHEMA, [{"name": item} for item in names], {}, origin["schemaReceiptId"]
    return LINEAGE_OMITS_DATASET if evidence is not None else NO_COLUMN_EVIDENCE


def attribute_check(revision, data, namespace, name, columns_read):
    """The check of one observation against its covering revision, or None when the revision permits every
    attribute."""
    permitted = revision.data.get("permittedAttributes", [])
    if not permitted:
        return None
    check = {"status": "unknown", "agreement": revision.reference(), "eventTime": data["eventTime"]}
    found = column_basis(data, namespace, name, columns_read)
    if isinstance(found, str):
        return {**check, "reasonCode": found}
    basis, attributes, flags, schema_receipt = found

    outside = [item["name"] for item in attributes if not is_permitted(item["name"], permitted)]
    check.update(basis=basis, attributes=attributes, **flags)
    if basis == INPUT_SCHEMA:
        check["schemaReceiptId"] = schema_receipt
    if outside:
        # Evidence of one attribute outside the list is enough, even where the lineage may not show every attribute.
        return {**check, "status": "out_of_scope", "outOfScope": outside}
    if flags.get("lineageIncomplete"):
        return {**check, "reasonCode": LINEAGE_INCOMPLETE}
    if flags.get("lineageOmitsDataset"):
        return {**check, "reasonCode": LINEAGE_OMITS_DATASET}
    return {**check, "status": "permitted"}


def evidence_receipts(check):
    """The receipts that show the attributes outside the permitted list."""
    if check["basis"] == INPUT_SCHEMA:
        return [check["schemaReceiptId"]]
    outside = set(check["outOfScope"])
    return [receipt for item in check["attributes"] if item["name"] in outside for receipt in item["receipts"]]
