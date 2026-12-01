"""Column evidence: the attributes of an observation's origin dataset that its column lineage shows were read or written.

Projection records only what columnLineage facets say. Reconciliation decides what the evidence proves, including
whether a source's input schemas count as the columns read, so an incremental projection and a rebuild always agree.
"""

from collections import defaultdict


class _Evidence:
    """Attributes of one dataset by name, each with its transformation types and the lineage receipts that carried it."""

    def __init__(self, omits_dataset=False, incomplete=False):
        self.attributes = defaultdict(lambda: (set(), set()))
        # The run reported column lineage, but none of it names the dataset.
        self.omits_dataset = omits_dataset
        # A transit leg's lineage can't trace every delivered field back to its input.
        self.incomplete = incomplete

    def add(self, name, types, receipts):
        known_types, known_receipts = self.attributes[name]
        known_types.update(types)
        known_receipts.update(receipts)


def _read(delivery, dataset):
    """What a job read from one of its inputs: every entry, field or dataset level, that names the input in the
    column lineage of any output of the same delivery."""
    lineages = [item.column_lineage for item in delivery.datasets.values()
                if item.direction == "outputs" and item.column_lineage is not None]
    if not lineages:
        return None
    evidence = _Evidence()
    for lineage in lineages:
        for entry in lineage.entries():
            if (entry.namespace, entry.name) == dataset.identity and entry.field is not None:
                evidence.add(entry.field, entry.types, {lineage.receipt})
    evidence.omits_dataset = not evidence.attributes
    return evidence


def _written(dataset):
    """What a job wrote to one of its outputs: the output fields the output's own column lineage describes."""
    lineage = dataset.column_lineage
    if lineage is None:
        return None
    evidence = _Evidence(omits_dataset=not lineage.fields)
    for name, entries in lineage.fields.items():
        evidence.add(name, {kind for entry in entries for kind in entry.types}, {lineage.receipt})
    return evidence


def _through(leg, evidence):
    """Trace a transit leg's delivered fields back to the leg's input through the output's field-level lineage.

    Evidence of None stands for every field the output's lineage lists, which is what a leg delivering to the
    consumer's endpoint delivers. Each traced attribute gathers the types and receipts of every entry it passed.
    """
    lineage = leg.form.column_lineage
    result = _Evidence(evidence is not None and evidence.omits_dataset, evidence is not None and evidence.incomplete)
    if lineage is None:
        result.incomplete = True
        return result
    for name in (lineage.fields if evidence is None else list(evidence.attributes)):
        if name not in lineage.fields:
            result.incomplete = True
            continue
        types, receipts = ((), ()) if evidence is None else evidence.attributes[name]
        for entry in lineage.fields[name]:
            if (entry.namespace, entry.name) == leg.origin.identity and entry.field is not None:
                result.add(entry.field, {*types, *entry.types}, {*receipts, lineage.receipt})
    return result


def _movement(movement):
    final = movement.legs[-1]
    if final.origin is final.form:
        # A job's own leg: it read the delivered dataset or wrote it.
        evidence = _read(final.delivery, final.form) if final.form.direction == "inputs" else _written(final.form)
        if evidence is None:
            return None
        earlier = movement.legs[:-1]
    else:
        evidence, earlier = None, movement.legs
    for leg in reversed(earlier):
        # A provider's job writing a transit dataset delivers that dataset itself, so only transit jobs map fields.
        if leg.origin is not leg.form:
            evidence = _through(leg, evidence)
    return evidence


def column_evidence(movements):
    """The columnEvidence document for an observation, merged over the movements it groups. None without lineage."""
    parts = [_movement(movement) for movement in movements]
    if all(part is None for part in parts):
        return None
    merged = _Evidence(incomplete=any(part is None for part in parts))
    for part in parts:
        if part is None:
            continue
        merged.omits_dataset |= part.omits_dataset
        merged.incomplete |= part.incomplete
        for name, (types, receipts) in part.attributes.items():
            merged.add(name, types, receipts)
    result = {"attributes": [
        {"name": name, "transformations": sorted(types), "receipts": [receipt for _, receipt in sorted(receipts)]}
        for name, (types, receipts) in sorted(merged.attributes.items())
    ]}
    if merged.omits_dataset:
        result["lineageOmitsDataset"] = True
    if merged.incomplete:
        result["lineageIncomplete"] = True
    return result
