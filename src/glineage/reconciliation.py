"""Evaluate agreement authority and findings at a report's event time and ledger checkpoint."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from .agreements import contract_key, load_revisions, permits_contract, project_revision
from .aliases import canonical, load_aliases
from .coverage import EARLIEST, Interval, coverage_counts, edge_completeness, edge_document, load_coverage
from .models import Instant, ServiceError, selector_matches
from .movement_checks import cadence_window, evaluate_checks
from .query import _OBSERVATIONS, _snapshot


FINDING_ORDER = (
    "claim_mismatch", "expired_but_flowing", "undeclared_flow", "drift", "version_lag",
    "dormant_agreement", "unverified_agreement", "governed_flow",
)
_DEFAULT_LOOKBACK = 604_800
_UPDATE_ORDER = {"START": 0, "OTHER": 1, "RUNNING": 2, "COMPLETE": 3}


@dataclass(frozen=True)
class ReportSlice:
    end: Instant
    environment: str
    lookback: int | None
    minimum: int | None
    settings: dict
    rule_version: str = "mvp-draft-4"

    @property
    def request(self):
        values = {"reportEnd": self.end.isoformat(), "environment": self.environment}
        if self.lookback is not None:
            values["lookbackSeconds"] = self.lookback
        return values


def report_slice(store, request, default_environment):
    requested_end = request.reportEnd if request.reportEnd is not None else store.clock().isoformat()
    try:
        end = Instant.parse(requested_end)
        if request.lookbackSeconds is not None:
            if end.minus(request.lookbackSeconds) < EARLIEST:
                raise ValueError("Window starts before the earliest representable UTC date")
    except (ValueError, OverflowError, OSError) as error:
        raise ServiceError(422, "invalid_report_window", "The requested report window is outside the supported UTC date range") from error
    settings = {
        "defaultEnvironment": default_environment, "defaultLookbackSeconds": _DEFAULT_LOOKBACK,
        **store.report_settings,
    }
    return ReportSlice(end, request.environment or default_environment, request.lookbackSeconds, request.minCheckpoint, settings)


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


def _event_evidence(cursor, receipt_ids, checkpoint):
    if not receipt_ids:
        return {}
    documents = cursor.execute(
        """
        SELECT r.id, a.event_type, a.event_second, a.event_fraction, e.position, e.payload
          FROM receipt r JOIN accepted_event a USING (position) JOIN ledger_entry e USING (position)
         WHERE r.id = ANY(%s) AND e.position <= %s
        """,
        ([UUID(receipt_id) for receipt_id in receipt_ids], checkpoint),
    ).fetchall()
    return {str(item["id"]): item for item in documents}


def _reported_facets(observation, edge, evidence):
    provider, consumer, namespace, name = edge
    records = [evidence[key] for key in observation["receipts"] if key in evidence]
    records.sort(key=lambda record: (record["event_second"], record["event_fraction"],
                                     _UPDATE_ORDER.get(record["event_type"], 3), record["position"]))
    claim = None
    purpose = None
    for record in records:
        payload = record["payload"]
        direction = "inputs" if payload["admission"]["jobEndpoint"]["endpointId"] == consumer else "outputs"
        container = "inputFacets" if direction == "inputs" else "outputFacets"
        for dataset in payload["event"].get(direction, []):
            if (dataset["namespace"], dataset["name"]) != (namespace, name):
                continue
            facets = dataset.get(container) or {}
            if "glineage_agreement" in facets:
                declared = facets["glineage_agreement"]
                claim = {"agreementId": declared["agreementId"], "receiptId": str(record["id"])}
                if "contract" in declared:
                    claim["contract"] = declared["contract"]
            if "glineage_share" in facets:
                purpose = facets["glineage_share"].get("purpose")
    return claim, purpose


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


def _assessed_observation(row, edge, revisions, evidence):
    data = row["data"]
    instant = Instant(row["event_second"], row["event_fraction"])
    covering, previous = _authority(revisions, instant)
    if "deliveredForms" in data:
        claims = data.get("claims", [])
        purposes = data.get("reportedPurposes", [])
    else:
        claim, purpose = _reported_facets(data, edge, evidence)
        claims, purposes = [claim] if claim else [], [purpose] if purpose else []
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


def _row(edge, observed, inferred, revisions, scope, environments, evidence, superseded, scopes, declared):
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
    assessed = [_assessed_observation(raw, edge, revisions, evidence) for raw in in_window]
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
                    recent_outside.append(_assessed_observation(raw, edge, revisions, evidence))
    cadence, volume = evaluate_checks(qualified, start, current, edge, context, scope.settings)
    drifts = [(check, observation) for check, observation in cadence + volume if check["status"] == "drift"]
    if drifts:
        supporting = []
        for check, observation in drifts:
            supporting.extend(check.get("previousEvidenceReceipts", []))
            supporting.extend(check.get("coverage", {}).get("evidenceReceipts", []))
            if "measurementReceiptId" in check:
                supporting.append(check["measurementReceiptId"])
        matched = []
        for _, observation in drifts:
            if observation not in matched:
                matched.append(observation)
        findings["drift"] = _finding("drift", "Measured cadence or volume exceeds the agreement tolerance", matched,
                                    checks=[check for check, _ in drifts],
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
        "window": Interval(start, scope.end).document,
        "primary": codes[0] if codes else None, "findings": codes,
        "findingDetails": [findings[code] for code in codes],
        "coverage": coverage.status,
        "activeRevisionId": current.identity[1] if current else None,
        "activeAgreement": current.reference() if current else None,
        "observations": assessed, "evidenceReceipts": _receipts([*assessed, *recent_outside]),
    }
    if cadence:
        row["cadenceChecks"] = [check for check, _ in cadence]
    if volume:
        row["volumeChecks"] = [check for check, _ in volume]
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
        evidence = _event_evidence(cursor, {part for row in observations if "deliveredForms" not in row["data"]
                                           for part in row["data"]["receipts"]}, checkpoint)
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
        row = _row(edge, confirmed.get(edge, []), inferred.get(edge, []), matching, scope, environments, evidence,
                   superseded, scopes, edge in declared)
        if row:
            rows.append(row)
            used_endpoints.update(edge[:2])
        elif edge in inferred:
            current, previous = _authority(matching, scope.end)
            start = scope.end.minus(scope.lookback or cadence_window(current or previous, scope.settings))
            inferred_candidates.extend({**item["data"], "edge": _edge_at(edge, environments)}
                                       for item in inferred[edge] if Instant(item["event_second"], item["event_fraction"]) >= start)

    def endpoint_level(endpoint):
        monitors = [monitor for monitor in scopes.values() if monitor.endpoint == endpoint and monitor.effective(scope.end)]
        if any(monitor.active(scope.end) for monitor in monitors):
            return "instrumented"
        return "silent" if monitors else "unobserved"

    edge_counts = coverage_counts(row["coverage"]["level"] for row in rows)
    return {
        "reportEnd": scope.end.isoformat(), "checkpoint": checkpoint, "ruleVersion": scope.rule_version,
        "request": scope.request, "settings": {**scope.settings, "transitWindowSeconds": transit_window},
        "coverage": {
            "endpoints": coverage_counts(endpoint_level(key) for key, row in endpoints.items()
                                         if row["environment"] == scope.environment and (row["registered"] or key in used_endpoints)),
            "edges": edge_counts, "lowEdgeCoverage": (edge_counts["fractions"]["instrumented"] < scope.settings["lowCoverageThreshold"]
                                                     if edge_counts["total"] else None),
        },
        "rows": rows, "unmatchedSelectors": unmatched, "inferredCandidates": inferred_candidates,
        "agreementFindings": _agreement_findings(active, rows, environments, scope.environment, superseded),
    }


def filter_findings(report, finding):
    if finding is None:
        return report
    result = {**report, "rows": [row for row in report["rows"] if finding in row["findings"]]}
    if "agreementFindings" in report:
        result["agreementFindings"] = [item for item in report["agreementFindings"] if finding in item["findings"]]
    return result


def preview(store, request, default_environment, finding):
    return filter_findings(evaluate(store, report_slice(store, request, default_environment)), finding)
