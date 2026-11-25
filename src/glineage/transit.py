"""Derive confirmed and inferred movement through explicitly registered transit endpoints."""

from collections import defaultdict
from dataclasses import dataclass

from .deliveries import Dataset, Delivery
from .models import stable_key


# Uncorrelated handoffs link every candidate in the transit window, so inferred paths multiply at each hop.
# Each final delivery explores at most this many inferred path steps. Confirmed steps are never limited.
INFERRED_STEP_LIMIT = 1024


@dataclass
class Leg:
    delivery: Delivery
    origin: Dataset
    form: Dataset
    provider: dict
    consumer: dict
    typed: bool
    indirect: tuple = ()

    @property
    def passage(self):
        return self.consumer["endpointId"], *self.form.identity

    @property
    def delivery_key(self):
        return self.delivery.update.run_key, self.delivery.key(self.form)

    @property
    def input_passage(self):
        return self.provider["endpointId"], *self.origin.identity

    def provenance(self):
        return {
            "jobEndpointId": self.delivery.job_endpoint["endpointId"],
            "sourceId": self.delivery.update.admission["sourceId"],
            "providerId": self.provider["endpointId"], "consumerId": self.consumer["endpointId"],
            "deliveryReceiptId": self.delivery.update.receipt, "eventTime": self.delivery.update.at.isoformat(),
            "input": self.origin.provenance(), "output": self.form.provenance(),
            "pairStrength": "confirmed" if self.typed else "inferred",
            "indirectDependencies": [part.provenance() for part in self.indirect],
        }


@dataclass
class Movement:
    legs: tuple
    strength: str
    reasons: tuple = ()

    @property
    def edge(self):
        return self.legs[0].provider["endpointId"], self.legs[-1].consumer["endpointId"], *self.legs[0].origin.identity

    @property
    def final(self):
        return self.legs[-1]


def _lineage(output):
    facet = output.facets.get("columnLineage")
    if not isinstance(facet, dict):
        return {}
    fields = facet.get("fields")
    field_lists = [item.get("inputFields") for item in fields.values() if isinstance(item, dict)] if isinstance(fields, dict) else []
    references = [(entry, True) for group in field_lists if isinstance(group, list) for entry in group]
    if isinstance(facet.get("dataset"), list):
        references.extend((entry, False) for entry in facet["dataset"])

    result = defaultdict(set)
    for entry, field_level in references:
        if not isinstance(entry, dict) or not all(isinstance(entry.get(key), str) for key in ("namespace", "name")):
            continue
        identity = entry["namespace"], entry["name"]
        transformations = entry.get("transformations")
        types = {item.get("type") for item in transformations
                 if isinstance(item, dict) and isinstance(item.get("type"), str)} if isinstance(transformations, list) else set()
        if field_level and "DIRECT" in types:
            result[identity].add("direct")
        elif types == {"INDIRECT"}:
            result[identity].add("indirect")
        else:
            result[identity].add("untyped")
    return result


def _transit_legs(delivery, emit):
    inputs = {item.identity: item for item in delivery.datasets.values() if item.direction == "inputs"}
    outputs = [item for item in delivery.datasets.values() if item.direction == "outputs"]
    if not inputs or not outputs:
        emit(delivery, "transit_incomplete_run", *delivery.datasets.values())
    for output in outputs:
        lineage = _lineage(output)
        absent = [{"namespace": namespace, "name": name} for namespace, name in sorted(lineage.keys() - inputs.keys())]
        if absent:
            emit(delivery, "transit_unresolved_reference", output, unresolvedDatasets=absent)
        indirect = tuple(item for key, item in inputs.items() if lineage.get(key) == {"indirect"})
        if indirect:
            emit(delivery, "transit_indirect_dependencies", output, *indirect)
        for key, origin in inputs.items():
            if lineage.get(key) == {"indirect"}:
                continue
            typed = "direct" in lineage.get(key, ())
            yield Leg(delivery, origin, output, origin.endpoint, output.endpoint, typed, indirect)


def _correlate(leg, producers, legs, window):
    instant = leg.delivery.update.at
    earliest = instant.minus(window)
    delivery_id = leg.origin.delivery_id
    exact, possible = defaultdict(list), defaultdict(list)
    incompatible = False
    for index in producers[leg.input_passage]:
        candidate = legs[index]
        at = candidate.delivery.update.at
        other_id = candidate.form.delivery_id
        if at > instant or candidate.delivery.update.run_key == leg.delivery.update.run_key:
            continue
        if delivery_id is not None and other_id is not None:
            if delivery_id == other_id:
                exact[candidate.delivery_key].append(index)
            elif at >= earliest:
                incompatible = True
        elif at >= earliest:
            possible[candidate.delivery_key].append(index)
    if len(exact) == 1:
        return next(iter(exact.values())), None
    if exact:
        in_window = [index for group in exact.values() for index in group if legs[index].delivery.update.at >= earliest]
        in_window.extend(index for group in possible.values() for index in group)
        return sorted(in_window), "transit_delivery_ambiguous"
    if possible:
        return sorted(index for group in possible.values() for index in group), "transit_delivery_id_missing"
    return [], "transit_delivery_id_conflict" if incompatible else "transit_handoff_unresolved"


def _cycles(links):
    # Mark back edges even for transit components with no final destination.
    done, active, found = set(), set(), set()
    for start in links:
        if start in done:
            continue
        stack = [(start, iter(links[start][0]))]
        active.add(start)
        while stack:
            node, pending = stack[-1]
            previous = next(pending, None)
            if previous is None:
                stack.pop()
                active.remove(node)
                done.add(node)
            elif previous in active:
                found.add(node)
            elif previous in links and previous not in done:
                active.add(previous)
                stack.append((previous, iter(links[previous][0])))
    return found


def derive(deliveries, window, emit):
    transit = []
    for delivery in deliveries:
        job = delivery.job_endpoint
        if job.get("transit"):
            transit.extend(_transit_legs(delivery, emit))
            continue
        for dataset in delivery.datasets.values():
            if dataset.endpoint["endpointId"] == job["endpointId"]:
                continue
            provider, consumer = (dataset.endpoint, job) if dataset.direction == "inputs" else (job, dataset.endpoint)
            leg = Leg(delivery, dataset, dataset, provider, consumer, True)
            if dataset.endpoint.get("transit"):
                transit.append(leg)
            else:
                yield Movement((leg,), "confirmed")

    producers = defaultdict(list)
    for index, leg in enumerate(transit):
        if leg.consumer.get("transit"):
            producers[leg.passage].append(index)

    links, linked = {}, set()
    for index, leg in enumerate(transit):
        if not leg.provider.get("transit"):
            continue
        earlier, reason = _correlate(leg, producers, transit, window)
        links[index] = (earlier, reason)
        linked.update(earlier)
        if reason:
            receipts = sorted({transit[item].delivery.update.receipt for item in earlier})
            emit(leg.delivery, reason, leg.origin, leg.form, upstreamReceipts=receipts)

    for index in _cycles(links):
        leg = transit[index]
        emit(leg.delivery, "transit_cycle", leg.origin, leg.form)

    for index, final in enumerate(transit):
        if final.consumer.get("transit"):
            if index not in linked:
                emit(final.delivery, "transit_output_unmatched", final.form)
            continue
        stack = [(index, (), frozenset(), frozenset())]
        inferred_steps, truncated = 0, False
        while stack:
            step, suffix, passages, reasons = stack.pop()
            leg = transit[step]
            if not leg.typed:
                reasons = reasons | {"transit_pair_untyped"}
            if reasons:
                # A path with any inferred step stays inferred, so the limit never drops confirmed movement.
                if inferred_steps >= INFERRED_STEP_LIMIT:
                    truncated = True
                    continue
                inferred_steps += 1
            path = (leg, *suffix)
            if not leg.provider.get("transit"):
                if leg.provider["endpointId"] != path[-1].consumer["endpointId"]:
                    yield Movement(path, "inferred" if reasons else "confirmed", tuple(sorted(reasons)))
                continue
            if leg.input_passage in passages:
                emit(leg.delivery, "transit_cycle", leg.origin, leg.form)
                continue
            earlier, reason = links[step]
            if reason:
                reasons = reasons | {reason}
            stack.extend((item, path, passages | {leg.input_passage}, reasons) for item in reversed(earlier))
        if truncated:
            datasets = (final.origin,) if final.origin is final.form else (final.origin, final.form)
            emit(final.delivery, "transit_path_limit", *datasets, inferredStepLimit=INFERRED_STEP_LIMIT)


def _attributable_counts(movements):
    owners = defaultdict(set)
    for movement in movements:
        final = movement.final
        owners[(*final.delivery_key, final.passage)].add(movement.edge)
    return owners


def observations(movements):
    groups = defaultdict(list)
    owners = _attributable_counts(movements)
    for movement in movements:
        groups[(*movement.final.delivery_key, *movement.edge, movement.strength)].append(movement)

    for (run_key, delivery_key, provider, consumer, namespace, name, strength), group in sorted(groups.items()):
        final = min((part.final for part in group), key=lambda leg: leg.delivery.update.order)
        update = final.delivery.update
        edge = {"providerId": provider, "consumerId": consumer, "dataset": {"namespace": namespace, "name": name}}
        result = {
            "edge": edge, "eventTime": update.at.isoformat(), "receivedAt": update.received_at, "strength": strength,
            "sourceId": update.admission["sourceId"], "runId": update.admission["runId"],
            "job": {key: update.event["job"][key] for key in ("namespace", "name")},
        }
        forms, origins, receipts, periods, claims, purposes, mechanisms, paths = {}, {}, {}, {}, [], [], [], []
        for part in group:
            origin, destination = part.legs[0].origin, part.final.form
            origins.setdefault(origin.identity, origin)
            forms.setdefault(destination.identity, destination)
            for dataset in (origin, destination):
                data = dataset.provenance()
                if data.get("claim") and data["claim"] not in claims:
                    claims.append(data["claim"])
                if dataset.period:
                    periods[tuple(dataset.period.values())] = dataset.period
                if purpose := dataset.share.get("purpose"):
                    if purpose not in purposes:
                        purposes.append(purpose)
                if mechanism := dataset.share.get("mechanism"):
                    if mechanism not in mechanisms:
                        mechanisms.append(mechanism)
            for leg in part.legs:
                receipts[leg.delivery.update.position] = leg.delivery.update.receipt
                for dataset in (leg.origin, leg.form, *leg.indirect):
                    receipts.update(dataset.mentions)
            if any(leg.delivery.job_endpoint.get("transit") or leg.provider.get("transit") or leg.consumer.get("transit")
                   for leg in part.legs):
                paths.append({"legs": [leg.provenance() for leg in part.legs], "reasons": list(part.reasons)})

        result["receipts"] = [receipts[pos] for pos in sorted(receipts)]
        result["originDatasets"] = [origins[key].provenance() for key in sorted(origins)]
        result["deliveredForms"] = [forms[key].provenance() for key in sorted(forms)]
        if claims:
            result["claims"] = claims
        if purposes:
            result["reportedPurposes"] = purposes
        if mechanisms:
            result["reportedMechanisms"] = mechanisms
        if periods:
            result["reportedPeriods"] = [periods[key] for key in sorted(periods)]
        if paths:
            result["transitPaths"] = paths
        if strength == "confirmed" and len(forms) == 1 and len(owners[(*final.delivery_key, final.passage)]) == 1:
            if final.form.direction == "outputs" and final.form.row_count is not None:
                result["rowCount"] = final.form.row_count
            if measurement := final.form.volume_measurement(final.delivery.cumulative_statistics):
                result["volumeMeasurement"] = measurement
        yield (run_key, stable_key(provider, consumer, namespace, name), delivery_key, provider, consumer,
               namespace, name, update.at.second, update.at.fraction, strength, result)
