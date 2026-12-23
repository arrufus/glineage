"""Policies: built-in rules over one report, checked in CI and on schedules.

A check reports whether a report meets a policy. It never blocks a data flow. Each rule reads one report, and the
registrations of the boundary endpoints its rows name, so a check of the same report gives the same result whenever
it runs. A policy is versioned like a contract: a version means one document, and the newest version is the policy.
"""

from datetime import timezone
from decimal import Decimal
from typing import Annotated, Literal, Union
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints, ValidationError, model_validator

from .classification import Label, label_key
from .coverage import COVERED, LEVELS
from .models import MAX_CHECKPOINT, Identifier, InputModel, Instant, ReportRequest, ServiceError, _postgres_text
from .reconciliation import FINDING_ORDER, preview


SCHEMA_ID = "https://arrufus.github.io/glineage/spec/policy/1/Policy.json"
REGISTER = "register_policy"
MAX_VERSION = 2**31 - 1
MAX_RULES = 50
# A rule lists at most this many of the rows, agreements or pins behind its result, and counts them all.
MAX_ITEMS = 100
_DAY = 86_400

Code = Literal[FINDING_ORDER]
Title = Annotated[str, StringConstraints(min_length=1, max_length=200), AfterValidator(_postgres_text)]
Description = Annotated[str, StringConstraints(min_length=1, max_length=4096), AfterValidator(_postgres_text)]
Version = Annotated[int, Field(ge=1, le=MAX_VERSION)]


def _distinct(values, what):
    if len(set(values)) != len(values):
        raise ValueError(f"Each {what} may appear once")


class _Rule(InputModel):
    ruleId: Identifier


class NoFindings(_Rule):
    """Fails when a selected row has one of the codes."""
    kind: Literal["no_findings"]
    codes: Annotated[list[Code], Field(min_length=1)]
    minimumClassification: Label | None = None
    boundary: Literal["outbound", "inbound"] | None = None

    @model_validator(mode="after")
    def distinct_codes(self):
        _distinct(self.codes, "finding code")
        return self


class EdgeCoverage(_Rule):
    """Fails when the share of the report's edges whose coverage has one of the levels is below the minimum."""
    kind: Literal["edge_coverage"]
    minimum: Annotated[float, Field(ge=0, le=1)]
    # Without levels, instrumented and harvested coverage both count, since both meet CV-2.
    levels: Annotated[list[Literal[COVERED]], Field(min_length=1)] | None = None

    @model_validator(mode="after")
    def distinct_levels(self):
        _distinct(self.levels or [], "coverage level")
        return self


class CurrentPins(_Rule):
    """Fails when an agreement pins a contract version superseded more than maxDays before the report end."""
    kind: Literal["current_pins"]
    maxDays: Annotated[int, Field(ge=0, le=36_500)]


class OutboundAuthority(_Rule):
    """Fails when a row whose consumer is an outbound boundary endpoint has no active agreement."""
    kind: Literal["outbound_authority"]
    minimumClassification: Label | None = None


Rule = Annotated[Union[NoFindings, EdgeCoverage, CurrentPins, OutboundAuthority], Field(discriminator="kind")]


class Policy(InputModel):
    policyId: Identifier
    policyVersion: Version
    title: Title
    description: Description | None = None
    environments: Annotated[list[Identifier], Field(min_length=1, max_length=100)] | None = None
    # Neither is a safe default, so every policy states what a rule the evidence can't decide counts as.
    unknown: Literal["fail", "pass"]
    rules: Annotated[list[Rule], Field(min_length=1, max_length=MAX_RULES)]

    @model_validator(mode="after")
    def distinct_parts(self):
        _distinct([rule.ruleId for rule in self.rules], "rule ID")
        _distinct(self.environments or [], "environment")
        return self


POLICY_MODELS = {REGISTER: Policy}


def validate_policy(document, prefix=()):
    """A policy document's data as registering it would store it."""
    try:
        return Policy.model_validate(document).model_dump(exclude_none=True)
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False)[0]
        path = "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in (*prefix, *issue["loc"]))
        raise ServiceError(422, "invalid_request", "Request does not match the interface contract", path=path) from error


def _uuid(value):
    return str(UUID(value))


class PolicyCheckRequest(InputModel):
    """A registered policy or a whole document, and an issued report, a schedule's newest report or a preview."""
    policyId: Identifier | None = None
    policyVersion: Version | None = None
    policy: dict | None = None
    reportId: Annotated[str, StringConstraints(max_length=64), AfterValidator(_uuid)] | None = None
    scheduleId: Identifier | None = None
    preview: ReportRequest | None = None

    @model_validator(mode="after")
    def one_policy_and_one_report(self):
        if (self.policyId is None) == (self.policy is None):
            raise ValueError("Name a registered policy or give a policy document, not both")
        if self.policyVersion is not None and self.policyId is None:
            raise ValueError("A policy version names a version of a registered policy")
        if sum(value is not None for value in (self.reportId, self.scheduleId, self.preview)) != 1:
            raise ValueError("Name one report: an issued report, a schedule or a preview")
        return self


# Registering and reading policies

_REGISTERED = """
    SELECT e.payload -> 'data' AS data, e.position, e.received_at, r.*
      FROM ledger_entry e JOIN receipt r USING (position)
     WHERE e.kind = 'register_policy' AND e.payload #>> '{data,policyId}' = %s AND e.position <= %s
"""


def registered(cursor, policy_id, version=None, checkpoint=MAX_CHECKPOINT):
    """A policy's registered versions at a checkpoint, oldest first, or the one version asked for."""
    rows = cursor.execute(_REGISTERED + " ORDER BY (e.payload #>> '{data,policyVersion}')::bigint",
                          (policy_id, checkpoint)).fetchall()
    if version is not None:
        rows = [row for row in rows if row["data"]["policyVersion"] == version]
    return rows


def check_registration(cursor, data):
    """The receipt a registration repeats, or None for a new version. A version keeps its first document, and a new
    version follows every registered one, so the newest version is the highest."""
    versions = registered(cursor, data["policyId"])
    same = next((row for row in versions if row["data"]["policyVersion"] == data["policyVersion"]), None)
    if same is not None:
        if same["data"] != data:
            raise ServiceError(409, "policy_version_conflict",
                               "This policy version is already registered with a different document",
                               path="/data/policyVersion")
        return same
    if versions and versions[-1]["data"]["policyVersion"] > data["policyVersion"]:
        raise ServiceError(409, "stale_policy_version", "A newer version of this policy is already registered",
                           path="/data/policyVersion", newestVersion=versions[-1]["data"]["policyVersion"])
    return None


def registration(row):
    received = row["received_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return {"receiptId": str(row["id"]), "checkpoint": row["position"], "receivedAt": received, "subject": row["subject"]}


def policy_ids(cursor):
    return [row["policy_id"] for row in cursor.execute(
        """SELECT DISTINCT payload #>> '{data,policyId}' AS policy_id FROM ledger_entry
            WHERE kind = 'register_policy' ORDER BY 1""")]


def applies(policy, environment):
    return "environments" not in policy or environment in policy["environments"]


def list_policies(store, policy_id=None, version=None, environment=None):
    """Each policy at its newest version, or the version asked for, with its registration and every version."""
    with store.connect() as connection, connection.cursor() as cursor:
        checkpoint = cursor.execute("SELECT position FROM ledger_head").fetchone()["position"]
        ids = policy_ids(cursor) if policy_id is None else [policy_id]
        items = []
        for identity in ids:
            versions = registered(cursor, identity, checkpoint=checkpoint)
            chosen = next((row for row in reversed(versions)
                           if version is None or row["data"]["policyVersion"] == version), None)
            if chosen is None:
                if policy_id is not None:
                    raise ServiceError(404, "policy_not_found", "The policy or its version is not registered")
                continue
            if environment is not None and not applies(chosen["data"], environment):
                continue
            items.append({"document": chosen["data"], "registration": registration(chosen),
                          "versions": [row["data"]["policyVersion"] for row in versions]})
    return {"checkpoint": checkpoint, "items": items}


# Evaluating rules

def boundary_directions(cursor, report):
    """The direction of each boundary endpoint the report's rows name. A registration can't change, and a row's
    endpoint was registered by the report's checkpoint, since mappings and aliases need a registered endpoint and a
    registration can't take a provisional ID. So this reads what held at the checkpoint."""
    endpoints = sorted({row["edge"][side] for row in report["rows"] for side in ("providerId", "consumerId")})
    if not endpoints:
        return {}
    return {row["endpoint_id"]: row["direction"] for row in cursor.execute(
        """SELECT endpoint_id, data ->> 'direction' AS direction FROM registry_endpoint
            WHERE endpoint_id = ANY(%s) AND data ->> 'endpointType' = 'boundary'""",
        (endpoints,),
    )}


class _Context:
    def __init__(self, report, boundaries):
        self.report = report
        self.boundaries = boundaries
        labels = (report.get("classificationScale") or {}).get("labels", [])
        self.ranks = {label_key(label): rank for rank, label in enumerate(labels, 1)}

    def threshold(self, rule):
        """The rank a selected row's dataset needs, or a result that fails the rule for a label off the list."""
        label = rule.get("minimumClassification")
        if label is None:
            return None, None
        rank = self.ranks.get(label_key(label))
        if rank is None:
            reason = (f"The rule's minimum classification {label!r} is not on the report's classification list"
                      if self.ranks else "The rule names a minimum classification, and the report has no classification list")
            return None, _result(rule, "fail", "unknown_label", reason, [])
        return rank, None

    def selected(self, threshold, direction, consumer_only=False):
        """Rows whose dataset ranks at or above the threshold and, given a direction, whose consumer, or either end
        unless only the consumer counts, is a boundary endpoint of that direction. A label off the list ranks above
        every label on it, as reports rank it."""
        for row in self.report["rows"]:
            if threshold is not None and row.get("classification", {}).get("rank", 0) < threshold:
                continue
            if direction is not None:
                ends = ("consumerId",) if consumer_only else ("providerId", "consumerId")
                if not any(self.boundaries.get(row["edge"][end]) == direction for end in ends):
                    continue
            yield row


def _edge(row):
    return {key: row["edge"][key] for key in ("providerId", "consumerId", "dataset")}


def _row_item(row, **extra):
    coverage = row["coverage"]
    item = {"edge": _edge(row), "primary": row["primary"],
            "coverage": {key: coverage[key] for key in ("level", "reasonCode") if key in coverage}}
    if (label := row.get("classification", {}).get("label")) is not None:
        item["classification"] = label
    return {**item, **extra}


def _finding_ids(details, codes):
    return [detail["id"] for detail in details if detail["code"] in codes and "id" in detail]


def _result(rule, result, reason_code, reason, items, **extra):
    return {"ruleId": rule["ruleId"], "kind": rule["kind"], "rule": rule, "result": result, "reasonCode": reason_code,
            "reason": reason, "items": items[:MAX_ITEMS], "itemCount": len(items), **extra}


def _plural(count, one, many=None):
    return f"{count} {one if count == 1 else (many or one + 's')}"


def _uncovered(rule, rows, passed, none):
    """A rule no selected row fails is unknown when a selected row is neither instrumented nor harvested, since some
    of its movement may not have reached GLineage. With no selected row, it passes: a flow GLineage never observed is
    in no rule, which is what the edge coverage rule is for."""
    uncovered = [_row_item(row) for row in rows if row["coverage"]["level"] not in COVERED]
    if uncovered:
        lacks = "1 selected row lacks" if len(uncovered) == 1 else f"{len(uncovered)} selected rows lack"
        return _result(rule, "unknown", "incomplete_coverage",
                       f"{lacks} instrumented or harvested coverage, so the rule can't pass", uncovered,
                       selectedRows=len(rows))
    return _result(rule, "pass", passed[0], passed[1] if rows else none, [], selectedRows=len(rows))


def _no_findings(rule, context):
    threshold, refused = context.threshold(rule)
    if refused:
        return refused
    codes = set(rule["codes"])
    rows = list(context.selected(threshold, rule.get("boundary")))
    failing = [_row_item(row, codes=[code for code in row["findings"] if code in codes],
                         findingIds=_finding_ids(row["findingDetails"], codes))
               for row in rows if codes.intersection(row["findings"])]
    # Agreement-level findings name no dataset or boundary, so only a rule that selects no rows by either reads them.
    if threshold is None and "boundary" not in rule:
        failing += [{"agreement": item["agreement"], "codes": [code for code in item["findings"] if code in codes],
                     "findingIds": _finding_ids(item["findingDetails"], codes)}
                    for item in context.report.get("agreementFindings", []) if codes.intersection(item["findings"])]
    for item in failing:
        if not item["findingIds"]:
            del item["findingIds"]
    if failing:
        return _result(rule, "fail", "finding_present",
                       f"{_plural(len(failing), 'selected result')} with a listed finding", failing,
                       selectedRows=len(rows))
    none = "The selected row has no" if len(rows) == 1 else f"None of the {len(rows)} selected rows has a"
    return _uncovered(rule, rows, ("no_finding", f"{none} listed finding"), "No row matches the rule's selectors")


def _edge_coverage(rule, context):
    counts = context.report["coverage"]["edges"]
    # A report issued before M16 has no harvested count, which means none of its edges was harvested.
    coverage = {key: counts.get(key, 0) for key in ("total", *LEVELS)}
    levels = rule.get("levels", COVERED)
    total, covered = coverage["total"], sum(coverage[level] for level in levels)
    if not total:
        return _result(rule, "unknown", "no_edges", "The report has no edges, so coverage has no share", [],
                       coverage=coverage)
    coverage["share"] = covered / total
    words = " or ".join(level for level in COVERED if level in levels and coverage[level]) or levels[0]
    # The minimum compares as the decimal written in the policy, so 0.9 of ten edges needs nine.
    if covered < Decimal(repr(rule["minimum"])) * total:
        uncovered = [_row_item(row) for row in context.report["rows"] if row["coverage"]["level"] not in levels]
        return _result(rule, "fail", "coverage_below_minimum",
                       f"{covered} of {_plural(total, 'edge')} {words}, below the minimum of {rule['minimum']}",
                       uncovered, coverage=coverage)
    return _result(rule, "pass", "coverage_met",
                   f"{covered} of {_plural(total, 'edge')} {words}, meeting the minimum of {rule['minimum']}",
                   [], coverage=coverage)


def _current_pins(rule, context):
    """Pins and supersessions are registry records, which need no coverage, so this rule is never unknown."""
    end = Instant.parse(context.report["reportEnd"])
    limit = rule["maxDays"] * _DAY
    pins = {}
    subjects = [*context.report["rows"], *context.report.get("agreementFindings", [])]
    for subject in subjects:
        for detail in subject["findingDetails"]:
            if detail["code"] != "version_lag":
                continue
            agreement = detail["agreement"]
            for record in detail["supersededContracts"]:
                contract = {key: record[key] for key in ("providerId", "type", "id", "version")}
                key = (agreement["agreementId"], agreement["revisionId"], *contract.values())
                seconds = end.seconds_since(Instant.parse(record["effectiveAt"]))
                pins[key] = {"agreement": agreement, "contract": contract, "supersededAt": record["effectiveAt"],
                             "daysSuperseded": int(seconds // _DAY), "late": seconds > limit}
    late = [{key: value for key, value in pin.items() if key != "late"} for _, pin in sorted(pins.items())
            if pin["late"]]
    if late:
        return _result(rule, "fail", "superseded_pin",
                       f"{_plural(len(late), 'pin')} of a contract version superseded more than "
                       f"{_plural(rule['maxDays'], 'day')} before the report end", late, supersededPins=len(pins))
    return _result(rule, "pass", "pins_current",
                   f"No agreement pins a contract version superseded more than {_plural(rule['maxDays'], 'day')} "
                   "before the report end", [], supersededPins=len(pins))


def _outbound_authority(rule, context):
    threshold, refused = context.threshold(rule)
    if refused:
        return refused
    rows = list(context.selected(threshold, "outbound", consumer_only=True))
    failing = [_row_item(row) for row in rows if row["activeAgreement"] is None]
    if failing:
        return _result(rule, "fail", "outbound_without_agreement",
                       f"{_plural(len(failing), 'outbound flow')} with no active agreement at the report end", failing,
                       selectedRows=len(rows))
    each = "The outbound row has" if len(rows) == 1 else f"Each of the {len(rows)} outbound rows has"
    return _uncovered(rule, rows, ("outbound_authorized", f"{each} an active agreement"),
                      "No row's consumer is an outbound boundary endpoint")


_RULES = {"no_findings": _no_findings, "edge_coverage": _edge_coverage, "current_pins": _current_pins,
          "outbound_authority": _outbound_authority}


def evaluate(policy, report, boundaries):
    """Check a policy against a report. A policy fails when a rule fails, or when a rule is unknown and the policy
    counts unknown as a failure."""
    context = _Context(report, boundaries)
    results = [_RULES[rule["kind"]](rule, context) for rule in policy["rules"]]
    counts = {result: sum(item["result"] == result for item in results) for result in ("pass", "fail", "unknown")}
    failed = counts["fail"] or (policy["unknown"] == "fail" and counts["unknown"])
    return {"outcome": "fail" if failed else "pass", "counts": counts, "rules": results}


def report_summary(report, issued_by=None):
    summary = {key: report[key] for key in ("reportId", "issuedAt", "checkpoint", "reportEnd", "ruleVersion")
               if key in report}
    summary["environment"] = report["request"]["environment"]
    if issued_by is not None:
        summary["issuedBy"] = issued_by
    if report.get("provisional"):
        summary["provisional"] = True
    return summary


def policy_summary(policy, row=None):
    summary = {"policyId": policy["policyId"], "policyVersion": policy["policyVersion"], "title": policy["title"],
               "unknown": policy["unknown"]}
    summary["source"] = "inline" if row is None else "registered"
    if row is not None:
        summary["registration"] = registration(row)
    return summary


def check_policy(cursor, policy, report, row=None, issued_by=None):
    """A policy's result against a report, with the policy and the report it names."""
    environment = report["request"]["environment"]
    if not applies(policy, environment):
        raise ServiceError(422, "policy_not_applicable", "The policy does not apply to the report's environment",
                           environment=environment)
    return {"policy": policy_summary(policy, row), "report": report_summary(report, issued_by),
            **evaluate(policy, report, boundary_directions(cursor, report))}


def issued(cursor, report_id):
    row = cursor.execute("SELECT data, issued_by FROM issued_report WHERE id = %s", (report_id,)).fetchone()
    if row is None:
        raise ServiceError(404, "report_not_found", "Issued report was not found")
    return row["data"], row["issued_by"]


def run_check(store, request, default_environment, newest_scheduled=None):
    """Check a registered or inline policy against an issued report, a schedule's newest report or a preview."""
    if request.policy is not None:
        policy, row = validate_policy(request.policy, ("policy",)), None
    report, issued_by = None, None
    if request.preview is not None:
        # A preview evaluates on its own connections, and may be pending until the projection reaches it.
        report = preview(store, request.preview, default_environment, None)
    with store.connect() as connection, connection.cursor() as cursor:
        if request.policyId is not None:
            versions = registered(cursor, request.policyId, request.policyVersion)
            if not versions:
                raise ServiceError(404, "policy_not_found", "The policy or its version is not registered")
            row = versions[-1]
            policy = row["data"]
        if request.reportId is not None:
            report, issued_by = issued(cursor, request.reportId)
        elif request.scheduleId is not None:
            report, issued_by = newest_scheduled(cursor, request.scheduleId)
        return check_policy(cursor, policy, report, row, issued_by)


def report_policies(store, report_id):
    """An issued report's policy results. A scheduled report gives the results its run stored and sent. Any other
    report gives the results of every policy that applies to its environment, each at its newest version, now."""
    # The scheduler reads policies, so this module can't import it first.
    from .schedules import stored_results

    with store.connect() as connection, connection.cursor() as cursor:
        # Stored results first, as a scheduled report's window can make it large, and they need no report.
        stored = stored_results(cursor, report_id)
        if stored is not None:
            return {"source": "schedule", "scheduleId": stored["scheduleId"], "runAt": stored["runAt"],
                    "results": stored["policies"]}
        report, issued_by = issued(cursor, report_id)
        checkpoint = cursor.execute("SELECT position FROM ledger_head").fetchone()["position"]
        results = []
        for identity in policy_ids(cursor):
            row = registered(cursor, identity, checkpoint=checkpoint)[-1]
            if applies(row["data"], report["request"]["environment"]):
                results.append(check_policy(cursor, row["data"], report, row, issued_by))
    return {"source": "checked", "checkpoint": checkpoint, "results": results}
