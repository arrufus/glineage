"""Evaluate agreement authority and findings at a report's event time and ledger checkpoint."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from .agreements import contract_key, load_revisions, origin_summary, permits_contract, project_revision
from .aliases import canonical, load_aliases
from .attribute_checks import attribute_check, evidence_receipts
from .classification import check_claim, label_key, load_classification_resolver
from .contract_join import load_catalog
from .coverage import EARLIEST, Interval, coverage_counts, covered_share, edge_completeness, edge_document, load_coverage
from .models import Instant, ServiceError, selector_matches
from .movement_checks import cadence_window, evaluate_checks
from .query import _OBSERVATIONS, _snapshot
from .schema_checks import SchemaChecks, load_columns_read, origin_dataset


# Names the rules a report applies. A report series is keyed by it, so a new version starts new series and leaves
# reports issued under earlier versions, and their finding histories, as they were. Bump it whenever a rule changes.
# M8 added schema and attribute checks and the out_of_scope_attributes finding. M9 added classification, ranks rows
# by it and checks classification claims.
RULE_VERSION = "phase2-draft-2"
FINDING_ORDER = (
    "claim_mismatch", "expired_but_flowing", "undeclared_flow", "out_of_scope_attributes", "drift", "version_lag",
    "dormant_agreement", "unverified_agreement", "governed_flow",
)
_DEFAULT_LOOKBACK = 604_800
# Keyed by whether movement checks and schema checks drifted.
_DRIFT_REASONS = {
    (True, False): "Measured cadence or volume exceeds the agreement tolerance",
    (False, True): "An observed schema drops or retypes a contract attribute",
    (True, True): "Measured cadence or volume exceeds the agreement tolerance, and an observed schema drops or retypes "
                  "a contract attribute",
}


@dataclass(frozen=True)
class ReportSlice:
    end: Instant
    environment: str
    lookback: int | None
    minimum: int | None
    settings: dict
    provisional: bool = False
    rule_version: str = RULE_VERSION

    @property
    def request(self):
        values = {"reportEnd": self.end.isoformat(), "environment": self.environment}
        if self.lookback is not None:
            values["lookbackSeconds"] = self.lookback
        return values


def report_slice(store, request, default_environment, *, issuing=False):
    now = Instant.parse(store.clock().isoformat())
    try:
        end = Instant.parse(request.reportEnd) if request.reportEnd is not None else now
        if request.lookbackSeconds is not None:
            if end.minus(request.lookbackSeconds) < EARLIEST:
                raise ValueError("Window starts before the earliest representable UTC date")
    except (ValueError, OverflowError, OSError) as error:
        raise ServiceError(422, "invalid_report_window", "The requested report window is outside the supported UTC date range") from error
    # Evidence for a time that has not happened yet can still arrive, so such a report is never immutable.
    if end > now and issuing:
        raise ServiceError(422, "future_report_end", "A report can be issued only for a report end at or before the request time",
                           path="/reportEnd")
    settings = {
        "defaultEnvironment": default_environment, "defaultLookbackSeconds": _DEFAULT_LOOKBACK,
        **store.report_settings,
    }
    return ReportSlice(end, request.environment or default_environment, request.lookbackSeconds, request.minCheckpoint, settings,
                       provisional=end > now, rule_version=RULE_VERSION)


def _authority(revisions, at):
    active = next((revision for revision in revisions if revision.active(at)), None)
    if active:
        return active, None
    lapses = [(end, revision) for revision in revisions if (end := revision.lapse(at)) is not None]
    previous = max(lapses, key=lambda item: (item[0], item[1].identity), default=None)
    return None, previous[1] if previous else None


_COLUMNS = """
    o.provider_id, o.consumer_id, o.dataset_namespace, o.dataset_name, o.data, o.event_second, o.event_fraction,
    o.strength, o.edge_key, o.run_key, o.delivery_key
"""


def _horizon(scope, revisions, monitors):
    """Return the earliest event time a movement, inactivity or coverage rule reads at this report end."""
    windows = [cadence_window(None, scope.settings), *(cadence_window(revision, scope.settings) for revision in revisions)]
    if scope.lookback is not None:
        windows.append(Decimal(scope.lookback))
    # A qualifying checkpoint can end up to one heartbeat interval before T.
    heartbeat = max((monitor.heartbeat for monitor in monitors.values()), default=0)
    return max(EARLIEST, scope.end.minus(max(windows) + heartbeat))


def _observations(cursor, scope, lower):
    rows = cursor.execute(
        "SELECT " + _COLUMNS + _OBSERVATIONS + """
           AND (o.event_second, o.event_fraction) >= (%s, %s) AND (o.event_second, o.event_fraction) < (%s, %s)
         ORDER BY o.event_second, o.event_fraction, o.run_key, o.edge_key, o.delivery_key
        """,
        (scope.environment, scope.environment, lower.second, lower.fraction, scope.end.second, scope.end.fraction),
    ).fetchall()
    # A cadence check compares a delivery with its predecessor in the same revision, which can precede the
    # horizon. Revisions never overlap on an edge, so the latest earlier confirmed delivery is that predecessor.
    edges = sorted({row["edge_key"] for row in rows if row["strength"] == "confirmed"})
    earlier = cursor.execute(
        "SELECT " + _COLUMNS + """
          FROM unnest(%s::text[]) AS edge (key)
          CROSS JOIN LATERAL (
              SELECT * FROM graph_observation candidate
               WHERE candidate.edge_key = edge.key AND candidate.strength = 'confirmed'
                 AND (candidate.event_second, candidate.event_fraction) < (%s, %s)
               ORDER BY candidate.event_second DESC, candidate.event_fraction DESC,
                        candidate.run_key, candidate.edge_key, candidate.delivery_key
               LIMIT 1
          ) o
         ORDER BY o.event_second, o.event_fraction, o.run_key, o.edge_key, o.delivery_key
        """,
        (edges, lower.second, lower.fraction),
    ).fetchall() if edges else []
    return [*earlier, *rows]


def _declared_edges(cursor, active, end, environments, environment):
    applicable = [revision for revision in active if environment in tuple(environments.get(item) for item in revision.endpoints)]
    providers = list({revision.endpoints[0] for revision in applicable
                      if any(selector["name"].endswith("*") for selector in revision.data["selectors"])})
    known = defaultdict(list)
    if providers:
        for row in cursor.execute(
            """
            SELECT DISTINCT provider_id, dataset_namespace, dataset_name FROM graph_observation
             WHERE strength = 'confirmed' AND provider_id = ANY(%s) AND (event_second, event_fraction) < (%s, %s)
             ORDER BY provider_id, dataset_namespace, dataset_name
            """,
            (providers, end.second, end.fraction),
        ).fetchall():
            known[row["provider_id"]].append((row["dataset_namespace"], row["dataset_name"]))
    edges = set()
    unmatched = []
    for revision in applicable:
        provider, consumer = revision.endpoints
        for selector in revision.data["selectors"]:
            namespace, name = selector["namespace"], selector["name"]
            if name.endswith("*"):
                matches = [(ns, value) for ns, value in known[provider] if ns == namespace and selector_matches(name, value)]
                if not matches:
                    unmatched.append({**revision.reference(), "providerId": provider, "consumerId": consumer, "selector": selector})
            else:
                matches = [(namespace, name)]
            edges.update((provider, consumer, ns, value) for ns, value in matches)
    return edges, unmatched


def _authority_changes(periods, revisions):
    changes = []
    effective = [revision for revision in revisions
                 if revision.interval[0] is not None and (revision.interval[1] is None or revision.interval[0] < revision.interval[1])]
    for period in periods:
        start, end = Instant.parse(period["start"]), Instant.parse(period["end"])
        boundaries = sorted({bound for revision in effective for bound in revision.interval
                              if bound is not None and start < bound < end})
        for at in boundaries:
            previous = next((revision for revision in effective
                             if revision.interval[0] < at and (revision.interval[1] is None or at <= revision.interval[1])), None)
            current, _ = _authority(effective, at)
            if previous != current:
                changes.append({"at": at.isoformat(), "period": period,
                                "previous": previous.reference() if previous else None,
                                "next": current.reference() if current else None})
    return changes


def _assessed_observation(row, revisions):
    data = row["data"]
    instant = Instant(row["event_second"], row["event_fraction"])
    covering, previous = _authority(revisions, instant)
    claims = data.get("claims", [])
    purposes = data.get("reportedPurposes", [])
    result = {
        "eventTime": data["eventTime"], "receivedAt": data["receivedAt"], "runId": data["runId"],
        "sourceId": data["sourceId"], "evidenceReceipts": data["receipts"],
        "authority": "covered" if covering else "lapsed" if previous else "undeclared",
        "claimStatus": "absent",
    }
    if covering or previous:
        result["agreement"] = (covering or previous).reference(lapsed=not covering)
        result["declaredPurpose"] = (covering or previous).data["purpose"]
    if purposes:
        result["reportedPurpose"] = purposes[0]
    if len(purposes) > 1:
        result["reportedPurposes"] = purposes
    if claims:
        mismatches = [claim for claim in claims if covering is None or claim["agreementId"] != covering.identity[0]
                      or ("contract" in claim and not permits_contract(covering, claim["contract"]))]
        result["claim"] = (mismatches or claims)[0]
        result["claimStatus"] = "mismatch" if mismatches else "matched"
        if len(claims) > 1:
            result["claims"] = claims
    if "rowCount" in data:
        result["rowCount"] = data["rowCount"]
    if "readCount" in data:
        result["readCount"] = data["readCount"]
    if periods := data.get("reportedPeriods"):
        result["reportedPeriods"] = periods
        if changes := _authority_changes(periods, revisions):
            result["periodAuthorityChanges"] = changes
    return result


def _receipts(observations):
    return list(dict.fromkeys(receipt for item in observations for receipt in item["evidenceReceipts"]))


def _finding(code, reason, observations=(), **context):
    return {"code": code, "reason": reason, "observations": list(observations),
            "evidenceReceipts": _receipts(observations), **context}


def _inactive_finding(current, coverage, possible, end):
    interval = Interval(max(EARLIEST, current.interval[0], coverage.window_start), end)
    status = coverage.status
    reasons = {
        "inferred_activity": "Inferred movement makes inactivity inconclusive",
        "recent_activation": "The current agreement has not been effective for a full inactivity interval",
        "scope_silent": "Matching monitoring scopes are overdue",
    }
    if possible:
        reason = "inferred_activity"
    elif current.interval[0] > coverage.window_start:
        reason = "recent_activation"
    elif coverage.scope is not None and not coverage.scope.overdue(end):
        return _finding("dormant_agreement", "Complete checkpoint coverage supports inactivity through the stated time",
                        agreement=current.reference(), coverageThrough=coverage.through.isoformat(),
                        inactivityWindow=interval.document, evidenceReceipts=status["evidenceReceipts"])
    elif coverage.scope is not None:
        reason = "scope_silent"
    else:
        reason = status["reasonCode"]
    receipts = list(dict.fromkeys([*status.get("evidenceReceipts", []),
                                   *(value for row in possible for value in row["receipts"])]))
    return _finding("unverified_agreement", reasons.get(reason, status["reason"]), agreement=current.reference(),
                    reasonCode=reason, inactivityWindow=interval.document, evidenceReceipts=receipts)


def _version_lag(current, provider, superseded):
    outdated = {}
    for reference in current.data.get("contractRefs", []):
        if "version" in reference:
            key = contract_key(provider, reference)
            if key in superseded:
                outdated[key] = superseded[key]
    if not outdated:
        return None
    records = [outdated[key] for key in sorted(outdated)]
    return _finding(
        "version_lag", "The current agreement pins a contract version marked superseded",
        agreement=current.reference(), supersededContracts=records,
        evidenceReceipts=[record["receiptId"] for record in records],
    )


def _agreement_findings(active, rows, environments, environment, superseded):
    """Report agreement-level results for active agreements that no edge row represents."""
    represented = {(row["activeAgreement"]["agreementId"], row["activeAgreement"]["revisionId"])
                   for row in rows if row["activeAgreement"]}
    results = []
    for revision in sorted(active, key=lambda item: item.identity):
        provider, consumer = revision.endpoints
        if revision.identity in represented or environment not in (environments.get(provider), environments.get(consumer)):
            continue
        if lag := _version_lag(revision, provider, superseded):
            results.append({
                "agreement": revision.reference(), "providerId": provider, "consumerId": consumer,
                "reason": "No edge in this report matches the agreement's selectors",
                "primary": "version_lag", "findings": ["version_lag"], "findingDetails": [lag],
            })
    return results


def _edge_at(edge, environments):
    return {**edge_document(edge), "providerEnvironment": environments[edge[0]], "consumerEnvironment": environments[edge[1]]}


def _pending(revision):
    """A proposal that awaits its provider's party, as the undeclared row it would cover lists it."""
    proposal = revision.data["proposal"]
    result = {"agreementId": revision.identity[0], "revisionId": revision.identity[1],
              "proposalReceiptId": proposal["receiptId"], "proposedAt": proposal["receivedAt"],
              "partyIds": proposal["partyIds"]}
    if "origin" in revision.data:
        result["origin"] = origin_summary(revision.data["origin"])
    return result


def _row(edge, observed, inferred, revisions, scope, environments, superseded, scopes, declared, schema_checks, classifier):
    provider, _, namespace, name = edge
    current, previous = _authority(revisions, scope.end)
    duration = cadence_window(current or previous, scope.settings)
    start = max(EARLIEST, scope.end.minus(scope.lookback or duration))
    in_window = [raw for raw in observed if Instant(raw["event_second"], raw["event_fraction"]) >= start]
    if not declared and not in_window:
        return None
    context = [monitor for monitor in scopes.values() if monitor.matches(edge)]
    coverage = edge_completeness(context, edge, scope.end, duration)
    inactive_since = max(coverage.window_start, current.interval[0]) if current else scope.end
    assessed = [_assessed_observation(raw, revisions) for raw in in_window]
    findings = {}
    for code, field, value, reason in (
        ("claim_mismatch", "claimStatus", "mismatch", "The emitter claim does not match effective agreement authority"),
        ("expired_but_flowing", "authority", "lapsed", "The share continued after the last matching agreement lapsed"),
        ("undeclared_flow", "authority", "undeclared", "The observation has no covering agreement or applicable lapse"),
    ):
        selected = [item for item in assessed if item[field] == value]
        if selected:
            findings[code] = _finding(code, reason, selected)

    assessments = {id(raw): assessment for raw, assessment in zip(in_window, assessed, strict=True)}
    qualified, recent_outside = [], []
    recent = False
    for raw in observed:
        at = Instant(raw["event_second"], raw["event_fraction"])
        revision, _ = _authority(revisions, at)
        if revision:
            qualified.append((at, raw["data"], revision, assessments.get(id(raw))))
            if current and revision.identity == current.identity and at >= inactive_since:
                recent = True
                if at < start:
                    recent_outside.append(_assessed_observation(raw, revisions))
    cadence, volume = evaluate_checks(qualified, start, current, edge, context, scope.settings)
    schema, attributes = [], []
    for raw, assessment in zip(in_window, assessed, strict=True):
        covering, _ = _authority(revisions, Instant(raw["event_second"], raw["event_fraction"]))
        if covering:
            schema.extend((check, assessment) for check in schema_checks.checks(covering, raw["data"], namespace, name))
            if check := attribute_check(covering, raw["data"], namespace, name, schema_checks.columns_read):
                attributes.append((check, assessment))
    out_of_scope = [(check, observation) for check, observation in attributes if check["status"] == "out_of_scope"]
    if out_of_scope:
        matched = []
        for _, observation in out_of_scope:
            if observation not in matched:
                matched.append(observation)
        supporting = [receipt for check, _ in out_of_scope for receipt in evidence_receipts(check)]
        findings["out_of_scope_attributes"] = _finding(
            "out_of_scope_attributes", "An observation shows attributes outside the agreement's permitted list", matched,
            attributeChecks=[check for check, _ in out_of_scope],
            evidenceReceipts=list(dict.fromkeys([*_receipts(matched), *supporting])))
    drifts = [(check, observation) for check, observation in cadence + volume if check["status"] == "drift"]
    schema_drifts = [(check, observation) for check, observation in schema if check["status"] == "drift"]
    if drifts or schema_drifts:
        supporting = []
        for check, observation in drifts:
            supporting.extend(check.get("previousEvidenceReceipts", []))
            supporting.extend(check.get("coverage", {}).get("evidenceReceipts", []))
            if "measurementReceiptId" in check:
                supporting.append(check["measurementReceiptId"])
        for check, _ in schema_drifts:
            supporting.extend((check["schemaReceiptId"], check["contract"]["receiptId"]))
        matched = []
        for _, observation in drifts + schema_drifts:
            if observation not in matched:
                matched.append(observation)
        details = {}
        if drifts:
            details["checks"] = [check for check, _ in drifts]
        if schema_drifts:
            details["schemaChecks"] = [check for check, _ in schema_drifts]
        findings["drift"] = _finding("drift", _DRIFT_REASONS[bool(drifts), bool(schema_drifts)], matched, **details,
                                    evidenceReceipts=list(dict.fromkeys([*_receipts(matched), *supporting])))

    inferred_inactivity = [row["data"] for row in inferred if Instant(row["event_second"], row["event_fraction"]) >= inactive_since]
    if current and not recent:
        result = _inactive_finding(current, coverage, inferred_inactivity, scope.end)
        findings[result["code"]] = result
    if current and (lag := _version_lag(current, provider, superseded)):
        findings["version_lag"] = lag
    if not findings and assessed:
        findings["governed_flow"] = _finding("governed_flow", "Each observation has effective agreement authority", assessed)

    codes = [code for code in FINDING_ORDER if code in findings]
    row = {
        "edge": _edge_at(edge, environments),
        "classification": classifier.resolve(provider, namespace, name),
        "window": Interval(start, scope.end).document,
        "primary": codes[0] if codes else None, "findings": codes,
        "findingDetails": [findings[code] for code in codes],
        "coverage": coverage.status,
        "activeRevisionId": current.identity[1] if current else None,
        "activeAgreement": current.reference() if current else None,
        "observations": assessed, "evidenceReceipts": _receipts([*assessed, *recent_outside]),
    }
    # Origins and proposals sit on the row, not in findings, so a proposal never revises a finding.
    if current and "origin" in current.data:
        row["activeAgreement"] = {**row["activeAgreement"], "origin": origin_summary(current.data["origin"])}
    if "undeclared_flow" in findings:
        pending = sorted((revision for revision in revisions if "activation" not in revision.data),
                         key=lambda revision: revision.data["proposal"]["checkpoint"])
        if pending:
            row["pendingProposals"] = [_pending(revision) for revision in pending]
    if cadence:
        row["cadenceChecks"] = [check for check, _ in cadence]
    if volume:
        row["volumeChecks"] = [check for check, _ in volume]
    if schema:
        row["schemaChecks"] = [check for check, _ in schema]
    if attributes:
        row["attributeChecks"] = [check for check, _ in attributes]
    # Classification, attribute classifications and claim checks sit on the row, not in the findings, so a change of
    # classification re-ranks rows without revising finding histories.
    if attributes:
        labels = classifier.attribute_labels(provider, namespace, name)
        named = dict.fromkeys(item["name"] for check, _ in attributes for item in check.get("attributes", []))
        if found := [{"name": item, "classification": labels[item]} for item in named if item in labels]:
            row["attributeClassifications"] = found
    claims = [(raw["data"], claim) for raw in in_window
              for claim in origin_dataset(raw["data"], namespace, name).get("classificationClaims", [])]
    if claims:
        row["classificationClaims"] = [check_claim(row["classification"], data, claim) for data, claim in claims]
    possible = [item["data"] for item in inferred if Instant(item["event_second"], item["event_fraction"]) >= min(start, inactive_since)]
    if possible:
        row["inferredObservations"] = possible
    if current:
        row["declaredPurpose"] = current.data["purpose"]
        row["inactivityWindow"] = Interval(max(EARLIEST, inactive_since), scope.end).document
    if recent_outside:
        row["activityOutsideWindow"] = recent_outside
        if not codes:
            row["reason"] = "Recent activity for the current revision falls outside the selected movement window"
    return row


def evaluate(store, scope):
    with _snapshot(store, scope.minimum) as (cursor, checkpoint):
        projection_settings = cursor.execute("SELECT transit_window_seconds FROM projection_checkpoint").fetchone()
        transit_window = projection_settings["transit_window_seconds"] or store.transit_window
        aliases = load_aliases(cursor, checkpoint)
        revisions = [project_revision(revision, aliases) for revision in load_revisions(cursor, checkpoint)]
        endpoints = {row["endpoint_id"]: row for row in cursor.execute(
            "SELECT endpoint_id, environment, data -> 'registered' AS registered FROM graph_endpoint"
        )}
        environments = {key: endpoint["environment"] for key, endpoint in endpoints.items()}
        active = [revision for revision in revisions if revision.active(scope.end)]
        declared, unmatched = _declared_edges(cursor, active, scope.end, environments, scope.environment)
        scopes = load_coverage(cursor, checkpoint, scope.end, aliases)
        observations = _observations(cursor, scope, _horizon(scope, revisions, scopes))
        columns_read = frozenset()
        if any(revision.data.get("contractRefs") or revision.data.get("permittedAttributes") for revision in revisions):
            columns_read = load_columns_read(cursor, checkpoint, [row for row in observations if row["strength"] == "confirmed"])
        schema_checks = SchemaChecks(load_catalog(cursor, aliases, revisions), columns_read)
        classifier = load_classification_resolver(cursor, checkpoint, aliases, revisions)
        superseded = {}
        for row in cursor.execute(
            "SELECT data FROM contract_supersession WHERE position <= %s ORDER BY position", (checkpoint,)
        ):
            data = row["data"]
            if Instant.parse(data["effectiveAt"]) <= scope.end:
                superseded[contract_key(canonical(data["providerId"], aliases), data)] = data

    confirmed, inferred = defaultdict(list), defaultdict(list)
    for row in observations:
        key = row["provider_id"], row["consumer_id"], row["dataset_namespace"], row["dataset_name"]
        (confirmed if row["strength"] == "confirmed" else inferred)[key].append(row)
    by_endpoints = defaultdict(list)
    for revision in revisions:
        by_endpoints[revision.endpoints].append(revision)
    rows, inferred_candidates, used_endpoints = [], [], set()
    for edge in sorted(declared | confirmed.keys() | inferred.keys()):
        matching = [revision for revision in by_endpoints[edge[:2]] if revision.matches(*edge[2:])]
        row = _row(edge, confirmed.get(edge, []), inferred.get(edge, []), matching, scope, environments,
                   superseded, scopes, edge in declared, schema_checks, classifier)
        if row:
            rows.append(row)
            used_endpoints.update(edge[:2])
        elif edge in inferred:
            current, previous = _authority(matching, scope.end)
            start = scope.end.minus(scope.lookback or cadence_window(current or previous, scope.settings))
            classification = classifier.resolve(edge[0], edge[2], edge[3])
            inferred_candidates.extend({**item["data"], "edge": _edge_at(edge, environments), "classification": classification}
                                       for item in inferred[edge] if Instant(item["event_second"], item["event_fraction"]) >= start)
    # The most sensitive first, so the first list a steward reads is short. The sort is stable, so ties keep edge order.
    rows.sort(key=lambda row: -row["classification"]["rank"])
    inferred_candidates.sort(key=lambda item: -item["classification"]["rank"])
    off_list = {}
    for item in (*rows, *inferred_candidates):
        if item["classification"].get("onList") is False:
            off_list.setdefault(label_key(item["classification"]["label"]), item["classification"]["label"])

    def endpoint_level(endpoint):
        monitors = [monitor for monitor in scopes.values() if monitor.endpoint == endpoint and monitor.effective(scope.end)]
        live = {monitor.level for monitor in monitors if monitor.active(scope.end)}
        if live:
            # CV-3: an endpoint whose only live monitors are harvesters is harvested.
            return "instrumented" if "instrumented" in live else "harvested"
        return "silent" if monitors else "unobserved"

    edge_counts = coverage_counts(row["coverage"]["level"] for row in rows)
    provisional = {"provisional": True} if scope.provisional else {}
    classification = {}
    if scale := classifier.scale():
        classification["classificationScale"] = scale
    if off_list:
        classification["offListLabels"] = [off_list[key] for key in sorted(off_list)]
    return {
        **provisional,
        "reportEnd": scope.end.isoformat(), "checkpoint": checkpoint, "ruleVersion": scope.rule_version, **classification,
        "request": scope.request, "settings": {**scope.settings, "transitWindowSeconds": transit_window},
        "coverage": {
            "endpoints": coverage_counts(endpoint_level(key) for key, row in endpoints.items()
                                         if row["environment"] == scope.environment and (row["registered"] or key in used_endpoints)),
            "edges": edge_counts, "lowEdgeCoverage": (covered_share(edge_counts) < scope.settings["lowCoverageThreshold"]
                                                     if edge_counts["total"] else None),
        },
        "rows": rows, "unmatchedSelectors": unmatched, "inferredCandidates": inferred_candidates,
        "agreementFindings": _agreement_findings(active, rows, environments, scope.environment, superseded),
    }


def finding_counts(report):
    """How many rows and agreement-level results list each finding code, and how many have it as their primary.

    Computed when a report is served, never stored, so reports issued before counts existed have them too. Counts
    describe the whole report, whatever finding filter a request applies.
    """
    results = [*report["rows"], *report.get("agreementFindings", [])]
    return {
        "rows": len(report["rows"]), "agreementResults": len(results) - len(report["rows"]),
        "withoutFinding": sum(item["primary"] is None for item in results),
        "byCode": {code: sum(code in item["findings"] for item in results) for code in FINDING_ORDER},
        "byPrimary": {code: sum(item["primary"] == code for item in results) for code in FINDING_ORDER},
    }


def filter_findings(report, finding):
    if finding is None:
        return report
    result = {**report, "rows": [row for row in report["rows"] if finding in row["findings"]]}
    if "agreementFindings" in report:
        result["agreementFindings"] = [item for item in report["agreementFindings"] if finding in item["findings"]]
    return result


def preview(store, request, default_environment, finding):
    report = evaluate(store, report_slice(store, request, default_environment))
    return {**filter_findings(report, finding), "findingCounts": finding_counts(report)}
