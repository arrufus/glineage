"""Impact analysis: who a change to a provider's dataset would break, and how certain that is.

A change is a set of attributes of one dataset, or the difference between two registered versions of a contract. A
contract change compares the versions' parsed properties, for each contract dataset: dropped properties and changed
physical types break readers, while added properties, newly required ones and changed classifications are listed.
The consumers are the provider's edges for each dataset the change touches, as the consumer register finds them.

A consumer is affected when the period's column evidence shows it read a changed attribute. It is unaffected only
when every confirmed observation in the period has complete column evidence, none shows a changed attribute and, for
a contract change, every name it read matches a property of the old version. Otherwise it is unknown, with the
reason. Names compare as M8's attribute checks compare them, in both directions. Inferred consumers are listed apart,
each unknown. See docs/m14-registers-impact-plan.md.
"""

import json

from . import query
from .agreements import _within
from .attribute_checks import is_permitted
from .contract_join import described_datasets
from .models import ServiceError
from .query import _after, _cursor, _snapshot
from .registers import (
    COMPLETE, EVIDENCE_ORDER, Register, _agreement, _cursor_period, deciding_revision, observation_evidence, period,
    settings,
)
from .schema_checks import ITEMS, load_columns_read, same_type


AFFECTED, UNKNOWN, UNAFFECTED = "affected", "unknown", "unaffected"
STATUS_ORDER = (AFFECTED, UNKNOWN, UNAFFECTED)
NO_OBSERVATIONS = "no_observations"
UNMATCHED_NAMES = "unmatched_names"
MAX_ATTRIBUTES = 50


def attribute_name(path):
    """A contract property's path as attribute names compare: its names joined with `.`, without array items."""
    return ".".join(segment for segment in path if segment != ITEMS)


def overlaps(left, right):
    """Whether two attribute names name the same data: one is the other, or lies beneath it."""
    return left == right or left.startswith(right + ".") or right.startswith(left + ".")


def compare_versions(old, new):
    """The change from one contract dataset's properties to another's. Either may be None, for a dataset that one
    version doesn't define."""
    before = {tuple(item["path"]): item for item in (old or {}).get("properties", [])}
    after = {tuple(item["path"]): item for item in (new or {}).get("properties", [])}
    breaking = {"dropped": [], "retyped": []}
    listed = {"added": [], "newlyRequired": [], "classificationChanged": [], "typeUnchecked": []}
    for path, item in before.items():
        if path not in after:
            # Only the outermost of a dropped structure is listed.
            if not any(path[:index] in before and path[:index] not in after for index in range(1, len(path))):
                breaking["dropped"].append(list(path))
            continue
        other = after[path]
        old_type, new_type = item.get("physicalType"), other.get("physicalType")
        if old_type is not None and new_type is not None:
            if not same_type(old_type, new_type):
                breaking["retyped"].append({"path": list(path), "from": old_type, "to": new_type})
        elif old_type != new_type:
            listed["typeUnchecked"].append(list(path))
        if other.get("required") and not item.get("required"):
            listed["newlyRequired"].append(list(path))
        if item.get("classification") != other.get("classification"):
            listed["classificationChanged"].append({"path": list(path), "from": item.get("classification"),
                                                    "to": other.get("classification")})
    for path in after:
        if path not in before and not any(path[:index] in after and path[:index] not in before
                                          for index in range(1, len(path))):
            listed["added"].append(list(path))
    return ({key: value for key, value in breaking.items() if value},
            {key: value for key, value in listed.items() if value})


def changed_names(breaking):
    return sorted({attribute_name(path) for path in breaking.get("dropped", [])}
                  | {attribute_name(item["path"]) for item in breaking.get("retyped", [])})


def _change(params):
    """An attribute change or a contract change, named whole."""
    given = {key for key, value in params.items() if value is not None and value != []}

    def refuse(message, path):
        raise ServiceError(422, "invalid_change", message, path=path)

    if "providerId" not in given:
        refuse("Impact needs the provider whose data changes", "/providerId")
    contract = {"type", "id", "fromVersion", "toVersion"}
    attributes = {"namespace", "name", "attribute"}
    if given & contract and given & attributes:
        refuse("Choose attributes of a dataset or a contract change, not both", "/" + sorted(given & attributes)[0])
    if given & contract:
        for key in ("type", "id", "fromVersion", "toVersion"):
            if key not in given:
                refuse("A contract change needs type, id, fromVersion and toVersion", f"/{key}")
        if params["fromVersion"] == params["toVersion"]:
            refuse("A contract change compares two different versions", "/toVersion")
        return "contract"
    for key in ("namespace", "name", "attribute"):
        if key not in given:
            refuse("An attribute change needs namespace, name and at least one attribute", f"/{key}")
    return "attributes"


def _parsed(cursor, register, provider, kind, identifier, version, parameter):
    for row in cursor.execute(
        """SELECT provider_id, parsed FROM projection_contract
            WHERE contract_type = %s AND contract_id = %s AND contract_version = %s ORDER BY position""",
        (kind, identifier, version),
    ):
        if register.canonical(row["provider_id"]) == provider:
            return {item["name"]: item for item in row["parsed"]["datasets"]}
    raise ServiceError(404, "contract_version_not_found", f"{kind} {identifier} {version} is not registered for the "
                                                          "provider", path=f"/{parameter}")


def contract_change(register, provider, kind, identifier, old, new):
    """The contract change, by contract dataset, and for each observed dataset the old version describes, the names
    that change and the names the old version defines."""
    before = _parsed(register.cursor, register, provider, kind, identifier, old, "fromVersion")
    after = _parsed(register.cursor, register, provider, kind, identifier, new, "toVersion")
    described = described_datasets(register.cursor, register.aliases, register.revisions, provider, kind, identifier)
    datasets = []
    for name in sorted(set(before) | set(after)):
        breaking, listed = compare_versions(before.get(name), after.get(name))
        observed = sorted(identity for identity, items in described.items()
                          if any(item.dataset["name"] == name and item.version in (old, new) for item in items))
        entry = {"contractDataset": name, "datasets": [{"namespace": ns, "name": value} for ns, value in observed],
                 "breaking": breaking, "listed": listed}
        if name not in before:
            entry["addedInToVersion"] = True
        if name not in after:
            entry["droppedInToVersion"] = True
        datasets.append(entry)
    touched = {}
    for identity, items in described.items():
        names = [item.dataset["name"] for item in items if item.version == old]
        if not names:
            continue
        changes = {name for entry in datasets if entry["contractDataset"] in names
                   for name in changed_names(entry["breaking"])}
        defined = {attribute_name(item["path"]) for name in names for item in before[name]["properties"]}
        touched[identity] = (sorted(changes), defined)
    return datasets, touched


def _permission(revision, names):
    """Whether the active agreement permits reading names."""
    if revision is None:
        return "no_agreement"
    permitted = revision.data.get("permittedAttributes", [])
    if not permitted:
        return "unrestricted"
    return "permitted" if all(is_permitted(name, permitted) for name in names) else "not_permitted"


def _pin(revision, kind, identifier, version):
    """Whether the active agreement's pins to the contract admit the new version."""
    if revision is None:
        return {"admits": "no_pin", "pins": []}
    pins = [reference for reference in revision.data.get("contractRefs", [])
            if (reference["type"], reference["id"]) == (kind, identifier)]
    if not pins:
        return {"admits": "no_pin", "pins": []}
    outcomes = []
    for reference in pins:
        admits = ("pinned" if reference["version"] == version else "not_admitted") if "version" in reference else (
            "in_range" if _within(reference, version) else "not_admitted")
        outcomes.append({**{key: reference[key] for key in ("version", "versionRange") if key in reference},
                         "admits": admits})
    best = next((item["admits"] for item in outcomes if item["admits"] != "not_admitted"), "not_admitted")
    return {"admits": best, "pins": outcomes}


def assess(edge, observations, changed, defined, columns_read):
    """One consumer's status, reason and affected attributes, from the period's confirmed observations."""
    namespace, name = edge[2:]
    reads, worst = {}, COMPLETE
    for row in observations:
        status, _, names = observation_evidence(row["data"], namespace, name, columns_read)
        if EVIDENCE_ORDER.index(status) < EVIDENCE_ORDER.index(worst):
            worst = status
        for attribute in names:
            reads[attribute] = row["data"]["eventTime"]
    affected = []
    for attribute in changed:
        matched = sorted(read for read in reads if overlaps(read, attribute))
        if matched:
            affected.append({"attribute": attribute, "reads": matched, "lastRead": max(reads[read] for read in matched)})
    result = {"readNames": sorted(reads)}
    if affected:
        return {**result, "status": AFFECTED, "affectedAttributes": affected}
    if not observations:
        return {**result, "status": UNKNOWN, "reasonCode": NO_OBSERVATIONS}
    if worst != COMPLETE:
        return {**result, "status": UNKNOWN, "reasonCode": worst}
    if defined is not None:
        unmatched = sorted(read for read in reads if not any(overlaps(read, item) for item in defined))
        if unmatched:
            return {**result, "status": UNKNOWN, "reasonCode": UNMATCHED_NAMES, "unmatchedNames": unmatched}
    return {**result, "status": UNAFFECTED}


def read_impact(store, params, at=None, since=None, minimum=None, after=None):
    kind = _change(params)
    if after is not None:
        cursor_at, cursor_since = _cursor_period(after)
        at, since = at or cursor_at, since or cursor_since
    end, start = period(store, at, since)
    attributes = sorted(set(params.get("attribute") or []))
    if len(attributes) > MAX_ATTRIBUTES:
        raise ServiceError(422, "invalid_change", f"Name at most {MAX_ATTRIBUTES} attributes", path="/attribute")
    scope = json_scope(kind, params, attributes, end, start)
    key = _after(after, "impact", scope)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        register = Register(cursor, checkpoint, end, start, settings(store))
        provider = register.canonical(params["providerId"])
        if kind == "contract":
            datasets, touched = contract_change(register, provider, params["type"], params["id"],
                                                params["fromVersion"], params["toVersion"])
            change = {"kind": "contract", "providerId": provider, "type": params["type"], "id": params["id"],
                      "fromVersion": params["fromVersion"], "toVersion": params["toVersion"], "datasets": datasets}
        else:
            identity = params["namespace"], params["name"]
            touched = {identity: (attributes, None)}
            change = {"kind": "attributes", "providerId": provider,
                      "dataset": {"namespace": identity[0], "name": identity[1]}, "attributes": attributes}
        consumers, inferred = [], []
        for identity in sorted(touched):
            namespace, name = identity
            parameters = {"namespace": namespace, "name": name}
            moved = {edge for edge in register.moved("dataset", parameters) if edge[0] == provider}

            def keep(edge_provider, consumer, ns, value, identity=identity):
                return edge_provider == provider and ns == identity[0] and value in (None, identity[1])

            declared = register.declared(keep, known=lambda _, moved=moved, identity=identity:
                                         {identity} if moved else set())
            edges = sorted(moved | declared)
            observed = register.period_observations(edges)
            columns_read = load_columns_read(cursor, checkpoint, [row for rows in observed.values() for row in rows])
            changed, defined = touched[identity]
            for edge in edges:
                consumers.append(consumer(register, edge, edge in moved, observed.get(edge, []), changed, defined,
                                          columns_read, change))
            listed = {edge for edge in register.edges("dataset", parameters, "inferred") if edge[0] == provider}
            inferred.extend({**item, "status": UNKNOWN, "reasonCode": "inferred"}
                            for item in register.inferred(sorted(listed - set(edges)), "dataset", parameters))
    consumers.sort(key=lambda item: (STATUS_ORDER.index(item["status"]), _edge_key(item)))
    counts = {status: sum(item["status"] == status for item in consumers) for status in STATUS_ORDER}
    following = [item for item in consumers
                 if key is None or [STATUS_ORDER.index(item["status"]), *_edge_key(item)] > key[2:]]
    page = following[:query._PAGE_SIZE]
    result = {"checkpoint": checkpoint, "at": end.isoformat(), "since": start.isoformat(), "change": change,
              "counts": {**counts, "inferred": len(inferred)}, "count": len(consumers), "consumers": page}
    if key is None:
        result["inferred"] = inferred
    if len(following) > query._PAGE_SIZE:
        last = page[-1]
        result["cursor"] = _cursor("impact", scope, [end.isoformat(), start.isoformat(),
                                                     STATUS_ORDER.index(last["status"]), *_edge_key(last)])
    return result


def _edge_key(item):
    edge = item["edge"]
    return [edge["providerId"], edge["consumerId"], edge["dataset"]["namespace"], edge["dataset"]["name"]]


def json_scope(kind, params, attributes, end, start):
    return json.dumps([kind, *(params.get(key) for key in ("providerId", "namespace", "name", "type", "id",
                                                            "fromVersion", "toVersion")), attributes,
                       end.isoformat(), start.isoformat()])


def consumer(register, edge, moved, observations, changed, defined, columns_read, change):
    """One consumer of a changed dataset: whether it reads a changed attribute, whether its agreement permits each,
    and, for a contract change, whether its pin admits the new version."""
    matching = register.matching(edge)
    deciding = deciding_revision(matching, register.at)
    active = deciding if deciding is not None and deciding.active(register.at) else None
    assessed = assess(edge, observations, changed, defined, columns_read)
    records = register.endpoints(list(edge[:2]))
    result = {"edge": {"providerId": edge[0], "consumerId": edge[1],
                       "dataset": {"namespace": edge[2], "name": edge[3]},
                       "providerEnvironment": (records[edge[0]] or {}).get("environment"),
                       "consumerEnvironment": (records[edge[1]] or {}).get("environment")},
              "evidence": "confirmed" if moved else "declared", **assessed,
              "agreement": _agreement(deciding, register.at) if deciding else None,
              "observations": register.attributes(observations, edge[2], edge[3], columns_read)["observations"]}
    if assessed["status"] == AFFECTED:
        for item in result["affectedAttributes"]:
            item["permission"] = _permission(active, item["reads"])
    elif assessed["status"] == UNKNOWN:
        result["permissions"] = [{"attribute": name, "permission": _permission(active, [name])} for name in changed]
    if change["kind"] == "contract":
        result["pin"] = _pin(active, change["type"], change["id"], change["toVersion"])
    if transit := register.transit_endpoints(edge, [row["data"] for row in observations]):
        result["transitEndpointIds"] = transit
    return result
