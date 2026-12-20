"""Suggest registrations from evidence: endpoint groups for unregistered endpoints, and job scopes for a source.

Discovery only reads. Each suggestion carries the registry commands that would apply it, without command IDs, and a
person sends them under their own grants. See docs/m12-discovery-onboarding-plan.md.
"""

from datetime import timezone
import re

from .aliases import load_aliases
from .models import PROVISIONAL_PREFIX, ServiceError, selector_matches, stable_key
from .query import _snapshot
from .storage import most_specific_rule, receipt_body


MAX_SPLIT = 8
# A name divides into segments after each separator, so `crm.public.customers` is `crm.`, `public.`, `customers`.
_SEGMENT = re.compile(r"[^./:]*[./:]|[^./:]+")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_PORT = re.compile(r":\d+(?=/|$)")


def _segments(name):
    return _SEGMENT.findall(name)


def _shared(names):
    """The segments every name starts with. A segment without a separator ends its name, so it is never shared."""
    split = [_segments(name) for name in names]
    shared = []
    for parts in zip(*split):
        if len(set(parts)) != 1 or parts[0][-1] not in "./:":
            break
        shared.append(parts[0])
    return shared


def selector_for(names):
    """An exact name for one name. Otherwise the longest prefix all names share, cut after a separator, and `*`."""
    names = sorted(set(names))
    if len(names) == 1:
        return names[0]
    return "".join(_shared(names)) + "*"


def partition(names, split):
    """Divide one namespace's names at the next `split` segments after the prefix they all share."""
    names = sorted(set(names))
    if split == 0 or len(names) < 2:
        return [names]
    depth = len(_shared(names)) + split
    parts = {}
    for name in names:
        segments = _segments(name)
        key = tuple(segments) if len(segments) <= depth else tuple(segments[:depth])
        parts.setdefault(key, []).append(name)
    return [parts[key] for key in sorted(parts)]


def _group_id(*parts):
    return stable_key(*parts)[:12]


def _validate_split(split):
    if not 0 <= split <= MAX_SPLIT:
        raise ServiceError(422, "invalid_split", f"split must be between 0 and {MAX_SPLIT}", path="/split")


def _rules(cursor, checkpoint, kind, namespaces):
    """The latest rule for each selector, as ingest resolves them, for each namespace of one kind."""
    rows = cursor.execute(
        """SELECT DISTINCT ON (rule_key) namespace, name, endpoint_id
             FROM registry_mapping
            WHERE entity_kind = %s AND namespace = ANY(%s) AND position <= %s
            ORDER BY rule_key, position DESC""",
        (kind, list(namespaces), checkpoint),
    ).fetchall()
    result = {}
    for row in rows:
        result.setdefault(row["namespace"], []).append(row)
    return result


def suggested_endpoint_id(kind, namespace, selector):
    """`store://` for datasets and `app://` for jobs, then the namespace without its scheme or port, then the prefix."""
    scheme = "store" if kind == "dataset" else "app"
    base = _PORT.sub("", _SCHEME.sub("", namespace)).strip("/") or namespace
    prefix = (selector[:-1] if selector.endswith("*") else selector).rstrip("./:")
    return f"{scheme}://{base}" + (f"/{prefix}" if prefix else "")


def _unique(candidate, taken):
    chosen, number = candidate, 2
    while chosen in taken:
        chosen, number = f"{candidate}-{number}", number + 1
    taken.add(chosen)
    return chosen


def _member_statistics(cursor, endpoint_ids):
    rows = cursor.execute(
        """WITH ids AS (SELECT unnest(%s::text[]) AS id),
                hits AS (
                    SELECT i.id, o.edge_key, o.event_second, o.event_fraction, o.data ->> 'eventTime' AS event_time
                      FROM ids i JOIN graph_observation o ON o.provider_id = i.id AND o.strength = 'confirmed'
                    UNION ALL
                    SELECT i.id, o.edge_key, o.event_second, o.event_fraction, o.data ->> 'eventTime' AS event_time
                      FROM ids i JOIN graph_observation o ON o.consumer_id = i.id AND o.strength = 'confirmed'
                )
           SELECT id, count(DISTINCT edge_key) AS edges, count(*) AS observations,
                  (array_agg(event_time ORDER BY event_second, event_fraction))[1] AS first_event_time,
                  (array_agg(event_time ORDER BY event_second DESC, event_fraction DESC))[1] AS last_event_time
             FROM hits GROUP BY id""",
        (list(endpoint_ids),),
    ).fetchall()
    return {row["id"]: row for row in rows}


def _member(endpoint, statistics):
    row = statistics.get(endpoint["endpointId"])
    member = {"endpointId": endpoint["endpointId"], "name": endpoint["unmatched"]["name"],
              "environment": endpoint["environment"], "edges": row["edges"] if row else 0,
              "observations": row["observations"] if row else 0}
    if row:
        member.update(firstEventTime=row["first_event_time"], lastEventTime=row["last_event_time"])
    return member


def endpoint_groups(store, environment=None, split=0, minimum=None):
    """Group the unregistered endpoints that no alias relinks yet, with the commands that would register each group.

    A name that a registered rule already resolves belongs to an `aliases_only` group for that rule: its runs began
    before the rule, and only aliases can relink them. Every other name is grouped by kind and namespace, so a group's
    selector can't take names from a registered rule: any less specific rule matching its names would resolve them.
    """
    _validate_split(split)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        aliases = load_aliases(cursor, checkpoint)
        provisional = [
            row["data"] for row in cursor.execute(
                "SELECT data FROM graph_endpoint WHERE starts_with(endpoint_id, %s) ORDER BY endpoint_id",
                (PROVISIONAL_PREFIX,),
            ).fetchall()
            if row["data"]["endpointId"] not in aliases
        ]
        by_namespace = {}
        for endpoint in provisional:
            unmatched = endpoint["unmatched"]
            by_namespace.setdefault((unmatched["entityKind"], unmatched["namespace"]), []).append(endpoint)
        rules = {kind: _rules(cursor, checkpoint, kind, [namespace for item, namespace in by_namespace if item == kind])
                 for kind in {kind for kind, _ in by_namespace}}
        statistics = _member_statistics(cursor, [endpoint["endpointId"] for endpoint in provisional])
        registered = {row["endpoint_id"]: row["data"] for row in cursor.execute(
            "SELECT endpoint_id, data FROM registry_endpoint").fetchall()}

    taken = set(registered)
    groups = []
    for (kind, namespace), endpoints in sorted(by_namespace.items()):
        mapped, unmapped = {}, []
        for endpoint in endpoints:
            rule = most_specific_rule(rules[kind].get(namespace, []), endpoint["unmatched"]["name"])
            if rule is None:
                unmapped.append(endpoint)
            else:
                mapped.setdefault((rule["name"], rule["endpoint_id"]), []).append(endpoint)
        for (selector, target), members in sorted(mapped.items()):
            groups.append(_aliases_only(kind, namespace, selector, registered[target], members, statistics))
        names = {}
        for endpoint in unmapped:
            names.setdefault(endpoint["unmatched"]["name"], []).append(endpoint)
        for part in partition(names, split):
            members = [endpoint for name in part for endpoint in names[name]]
            groups.append(_suggestion(kind, namespace, selector_for(part), members, statistics, taken))

    if environment is not None:
        groups = [group for group in groups if environment in group["environments"]]
    return {"checkpoint": checkpoint, "split": split, "groups": groups}


def _environments(members):
    return sorted({member["environment"] for member in members})


def _aliases(members, target):
    return [{"kind": "set_alias", "data": {"fromEndpointId": member["endpointId"], "toEndpointId": target}}
            for member in members]


def _aliases_only(kind, namespace, selector, target, members, statistics):
    return {
        "groupId": _group_id("aliases", kind, namespace, selector), "status": "aliases_only",
        "entityKind": kind, "namespace": namespace, "selector": selector, "environments": _environments(members),
        "endpoint": {**target, "registered": True},
        "members": [_member(member, statistics) for member in members],
        "commands": _aliases(members, target["endpointId"]),
    }


def _suggestion(kind, namespace, selector, members, statistics, taken):
    environments = _environments(members)
    endpoint_id = _unique(suggested_endpoint_id(kind, namespace, selector), taken)
    endpoint = {"endpointId": endpoint_id, "endpointType": "data_store" if kind == "dataset" else "application",
                "registered": False}
    group = {
        "groupId": _group_id("endpoints", kind, namespace, selector), "status": "suggested",
        "entityKind": kind, "namespace": namespace, "selector": selector, "environments": environments,
        "endpoint": endpoint, "members": [_member(member, statistics) for member in members],
    }
    if len(environments) == 1:
        endpoint["environment"] = environments[0]
    else:
        # A run's unregistered endpoints take its source's environment, so one database read by sources in two
        # environments appears in both. Which environment the database is in is the operator's decision.
        group.update(status="flagged", reason={
            "code": "several_environments",
            "message": "Sources in more than one environment saw these names. Choose the endpoint's environment.",
        })
    group["commands"] = [
        {"kind": "register_endpoint", "data": {key: value for key, value in endpoint.items() if key != "registered"}},
        {"kind": "register_mapping",
         "data": {"entityKind": kind, "namespace": namespace, "name": selector, "endpointId": endpoint_id}},
        *_aliases(members, endpoint_id),
    ]
    return group


def _admitted(registration, job_rules, namespace, name):
    if any(scope["namespace"] == namespace and selector_matches(scope["name"], name) for scope in registration["jobScopes"]):
        return True
    rule = most_specific_rule(job_rules.get(namespace, []), name)
    return rule is not None and rule["endpoint_id"] in registration.get("jobEndpointIds", [])


def scope_suggestions(store, source_id, split=0, minimum=None):
    """Suggest job scopes for a source from the jobs it was refused for, which its registration still doesn't admit.

    Each suggestion carries the source's current registration with one scope added, because a registration
    replaces the whole binding. A refused run stays refused: the suggestion admits the producer's later runs.
    """
    _validate_split(split)
    with _snapshot(store, minimum) as (cursor, checkpoint):
        latest = cursor.execute(
            """SELECT e.payload -> 'data' AS data, r.id, r.position, e.received_at, r.resource_id
                 FROM ledger_entry e JOIN receipt r USING (position)
                WHERE e.kind = 'register_source' AND e.payload #>> '{data,sourceId}' = %s AND e.position <= %s
                ORDER BY e.position DESC LIMIT 1""",
            (source_id, checkpoint),
        ).fetchone()
        if latest is None:
            raise ServiceError(404, "source_not_found", "No source is registered with this ID")
        refused = cursor.execute(
            """SELECT payload #>> '{job,namespace}' AS namespace, payload #>> '{job,name}' AS name,
                      count(*) AS refused, min(received_at) AS first_refused, max(received_at) AS last_refused
                 FROM ledger_entry
                WHERE kind = 'diagnostic' AND payload ->> 'code' = 'job_out_of_scope'
                  AND payload ->> 'sourceId' = %s AND position <= %s
                GROUP BY 1, 2""",
            (source_id, checkpoint),
        ).fetchall()
        job_rules = _rules(cursor, checkpoint, "job", {row["namespace"] for row in refused})

    registration = latest["data"]
    jobs = {}
    for row in refused:
        if not _admitted(registration, job_rules, row["namespace"], row["name"]):
            jobs.setdefault(row["namespace"], {})[row["name"]] = row
    suggestions = []
    for namespace, names in sorted(jobs.items()):
        for part in partition(names, split):
            selector = selector_for(part)
            scope = {"namespace": namespace, "name": selector}
            suggestions.append({
                "groupId": _group_id("scopes", source_id, namespace, selector), "status": "suggested",
                "namespace": namespace, "selector": selector,
                "jobs": [_refused_job(names[name]) for name in part],
                "commands": [{"kind": "register_source",
                              "data": {**registration, "jobScopes": [*registration["jobScopes"], scope]}}],
            })
    return {
        "checkpoint": checkpoint, "sourceId": source_id, "split": split,
        "registration": {"data": registration, "receipt": receipt_body(latest)}, "suggestions": suggestions,
    }


def _time(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _refused_job(row):
    return {"name": row["name"], "refused": row["refused"], "firstRefusedAt": _time(row["first_refused"]),
            "lastRefusedAt": _time(row["last_refused"])}
