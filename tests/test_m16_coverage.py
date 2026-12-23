"""M16 step 1: harvested coverage, from a scope a harvester attests, in reports, endpoints, policies and the contract.

A harvested scope's checkpoints meet CV-2 as an instrumented scope's do, so they support dormancy. CV-2 prefers the
latest qualifying horizon and, on a tie, instrumented coverage. CV-3 classifies an endpoint whose only live monitors
are harvesters as harvested.
"""

import json

from jsonschema import Draft202012Validator
import pytest

from conftest import CONFORMANCE
from glineage import cli
from glineage.coverage import covered_share
from glineage.models import MonitoringScope
from glineage.policies import Policy
from test_api_and_conformance import _component_validator
from test_m2_service import declare
from test_m3_service import CONSUMER, CUSTOMER, NAMESPACE, PROVIDER
from test_m4_service import START, SOURCE, agreement, one, prereqs, record, scope, service, view  # noqa: F401
from test_m15_rules import one as rule_result, report as rule_report, row as rule_row


pytestmark = pytest.mark.integration


def harvested(service, identifier="harvest", **overrides):
    return scope(service, identifier, coverageLevel="harvested", **overrides)


def test_a_harvested_checkpoint_gives_harvested_coverage_that_supports_dormancy(service, openapi_contract):
    prereqs(service)
    agreement(service)
    harvested(service, heartbeatSeconds=16200)
    checkpoint = record(service, "checkpoint", "harvest", ("07:00", "11:45"), at="11:50")
    # A harvester sends a heartbeat on each poll, which keeps its scope live.
    record(service, "heartbeat", "harvest")
    report = view(service)
    result, = report["rows"]
    assert result["primary"] == "dormant_agreement"
    assert result["coverage"]["level"] == "harvested"
    assert result["coverage"]["scopeId"] == "harvest"
    assert result["coverage"]["checkpointReceiptId"] == checkpoint["receiptId"]
    edges = report["coverage"]["edges"]
    assert {key: edges[key] for key in ("total", "instrumented", "harvested", "silent", "unobserved")} == {
        "total": 1, "instrumented": 0, "harvested": 1, "silent": 0, "unobserved": 0}
    assert edges["fractions"]["harvested"] == 1
    # Harvested edges count as covered, so a fully harvested report has no low coverage.
    assert report["coverage"]["lowEdgeCoverage"] is False
    _component_validator(openapi_contract, "CoverageCounts").validate(edges)
    _component_validator(openapi_contract, "EdgeCoverage").validate(result["coverage"])


def test_on_a_tie_instrumented_coverage_wins_and_a_later_harvested_horizon_wins_outright(service):
    prereqs(service)
    agreement(service)
    scope(service, "instrumented")
    # The scope ID alone would choose this scope on a tie.
    harvested(service, "zz-harvest")
    record(service, "checkpoint", "instrumented", ("07:00", "11:45"), at="11:50")
    record(service, "checkpoint", "zz-harvest", ("07:00", "11:45"))
    tie = one(service)["coverage"]
    assert (tie["level"], tie["scopeId"]) == ("instrumented", "instrumented")
    record(service, "checkpoint", "zz-harvest", ("11:45", "11:55"), at="11:58")
    later = one(service)["coverage"]
    assert (later["level"], later["scopeId"], later["through"]) == ("harvested", "zz-harvest", "2026-11-23T11:55:00Z")


def test_a_stopped_harvester_leaves_its_edge_silent_and_never_dormant(service):
    prereqs(service)
    agreement(service)
    harvested(service, heartbeatSeconds=3600)
    record(service, "checkpoint", "harvest", ("07:00", "09:00"), at="09:05")
    report = view(service)
    result, = report["rows"]
    assert result["primary"] != "dormant_agreement"
    assert (result["coverage"]["level"], result["coverage"]["reasonCode"]) == ("silent", "scope_silent")
    assert report["coverage"]["edges"]["silent"] == 1
    assert report["coverage"]["endpoints"]["silent"] == 1


def test_a_gap_interrupts_harvested_coverage_until_its_repair(service):
    prereqs(service)
    agreement(service)
    harvested(service, heartbeatSeconds=16200)
    record(service, "checkpoint", "harvest", ("07:00", "11:45"), at="11:50")
    record(service, "heartbeat", "harvest")
    gap = record(service, "gap", "harvest", ("09:00", "10:00"), reason="history_unavailable")
    interrupted = one(service)
    assert interrupted["primary"] == "unverified_agreement"
    assert interrupted["coverage"]["level"] != "harvested"
    assert interrupted["coverage"]["evidenceReceipts"] == [gap["receiptId"]]
    record(service, "repair", "harvest", ("09:00", "10:00"), reason="Read again completely",
           supersedesReceiptId=gap["receiptId"])
    repaired = one(service)
    assert (repaired["primary"], repaired["coverage"]["level"]) == ("dormant_agreement", "harvested")


def test_an_endpoint_whose_only_live_monitor_is_a_harvester_is_harvested(service):
    prereqs(service)
    agreement(service)
    harvested(service, heartbeatSeconds=16200)
    record(service, "checkpoint", "harvest", ("07:00", "11:45"), at="11:50")
    record(service, "heartbeat", "harvest")
    endpoints = view(service)["coverage"]["endpoints"]
    # The provider has a live harvester. The consumer has no monitor.
    assert {key: endpoints[key] for key in ("total", "instrumented", "harvested", "silent", "unobserved")} == {
        "total": 2, "instrumented": 0, "harvested": 1, "silent": 0, "unobserved": 1}
    scope(service, "instrumented", heartbeatSeconds=16200)
    record(service, "heartbeat", "instrumented", at="11:55")
    endpoints = view(service)["coverage"]["endpoints"]
    assert (endpoints["instrumented"], endpoints["harvested"]) == (1, 0)


def test_low_coverage_counts_harvested_and_instrumented_edges(service):
    prereqs(service)
    agreement(service)
    declare(service, "orders", at=START, validFrom=START, selectors=[{"namespace": NAMESPACE, "name": "crm.orders"}],
            cadenceSeconds=14400, cadenceTolerance=0)
    harvested(service, heartbeatSeconds=16200)
    record(service, "checkpoint", "harvest", ("07:00", "11:45"), at="11:50")
    record(service, "heartbeat", "harvest")
    report = view(service)
    edges = report["coverage"]["edges"]
    assert (edges["total"], edges["harvested"], edges["unobserved"]) == (2, 1, 1)
    assert report["coverage"]["lowEdgeCoverage"] is True
    scope(service, "orders", dataset={"namespace": NAMESPACE, "name": "crm.orders"}, heartbeatSeconds=16200)
    record(service, "checkpoint", "orders", ("07:00", "11:45"))
    report = view(service)
    edges = report["coverage"]["edges"]
    # Instrumented alone is half the edges, below the threshold of 0.8. With harvested, all are covered.
    assert (edges["instrumented"], edges["harvested"]) == (1, 1)
    assert report["coverage"]["lowEdgeCoverage"] is False


def test_a_scope_s_level_is_instrumented_or_harvested_and_unchanged_once_registered(service, openapi_contract):
    prereqs(service)
    document = {"scopeId": "s", "sourceId": SOURCE, "endpointId": PROVIDER, "direction": "outbound",
                "dataset": {"namespace": NAMESPACE, "name": CUSTOMER}, "counterpartyEndpointIds": [CONSUMER],
                "effectiveFrom": START}
    validator = _component_validator(openapi_contract, "MonitoringScope")
    for level in ("instrumented", "harvested"):
        MonitoringScope.model_validate({**document, "coverageLevel": level})
        validator.validate({**document, "coverageLevel": level})
    with pytest.raises(ValueError):
        MonitoringScope.model_validate({**document, "coverageLevel": "inferred"})
    assert not validator.is_valid({**document, "coverageLevel": "inferred"})
    response = service.request("POST", "/api/v1/registry/commands", "operator", json={
        "version": 1, "commandId": "bad-level", "kind": "register_scope", "data": {**document, "coverageLevel": "x"}})
    assert response.status_code == 422, response.text
    harvested(service, "fixed")
    response = service.request("POST", "/api/v1/registry/commands", "operator", json={
        "version": 1, "commandId": "again", "kind": "register_scope", "data": {**document, "scopeId": "fixed"}})
    assert (response.status_code, response.json()["code"]) == (409, "scope_exists")


# Policies, against hand-built reports.

def test_row_rules_treat_harvested_rows_as_covered():
    rows = [rule_row(), rule_row(name="b", level="harvested")]
    result = rule_result({"kind": "no_findings", "codes": ["undeclared_flow"]}, rule_report(*rows))
    assert result["result"] == "pass"
    result = rule_result({"kind": "no_findings", "codes": ["undeclared_flow"]},
                         rule_report(*rows, rule_row(name="c", level="silent")))
    assert (result["result"], result["itemCount"]) == ("unknown", 1)
    assert "instrumented or harvested coverage" in result["reason"]


def harvest_report(*rows):
    document = rule_report(*rows)
    document["coverage"]["edges"]["harvested"] = sum(item["coverage"]["level"] == "harvested" for item in rows)
    return document


def test_edge_coverage_counts_harvested_edges_unless_its_levels_leave_them_out():
    rows = [rule_row(name="a"), rule_row(name="b", level="harvested"), rule_row(name="c", level="unobserved")]
    result = rule_result({"kind": "edge_coverage", "minimum": 0.6}, harvest_report(*rows))
    assert (result["result"], result["coverage"]) == ("pass", {
        "total": 3, "instrumented": 1, "harvested": 1, "silent": 0, "unobserved": 1, "share": 2 / 3})
    assert result["reason"] == "2 of 3 edges instrumented or harvested, meeting the minimum of 0.6"
    strict = rule_result({"kind": "edge_coverage", "minimum": 0.6, "levels": ["instrumented"]}, harvest_report(*rows))
    assert (strict["result"], strict["coverage"]["share"]) == ("fail", 1 / 3)
    assert strict["reason"] == "1 of 3 edges instrumented, below the minimum of 0.6"
    assert [item["edge"]["dataset"]["name"] for item in strict["items"]] == ["b", "c"]
    harvested_only = rule_result({"kind": "edge_coverage", "minimum": 0.3, "levels": ["harvested"]},
                                 harvest_report(*rows))
    assert harvested_only["reason"] == "1 of 3 edges harvested, meeting the minimum of 0.3"


def test_edge_coverage_reads_a_report_issued_before_m16_as_having_no_harvested_edges():
    old = rule_report(rule_row(), rule_row(name="b", level="unobserved"))
    assert "harvested" not in old["coverage"]["edges"]
    result = rule_result({"kind": "edge_coverage", "minimum": 0.5}, old)
    assert (result["result"], result["coverage"]["harvested"], result["reason"]) == (
        "pass", 0, "1 of 2 edges instrumented, meeting the minimum of 0.5")
    assert covered_share(old["coverage"]["edges"]) == 0.5


@pytest.mark.parametrize("levels", [[], ["instrumented", "instrumented"], ["silent"]])
def test_edge_coverage_levels_are_distinct_covered_levels(levels):
    document = {"policyId": "p", "policyVersion": 1, "title": "T",
                "rules": [{"ruleId": "r", "kind": "edge_coverage", "minimum": 0.5, "levels": levels}]}
    with pytest.raises(ValueError):
        Policy.model_validate(document)
    from test_m15_rules import POLICY_SCHEMA
    assert list(Draft202012Validator(POLICY_SCHEMA).iter_errors(document))


# The contract, the conformance formats and the CLI.

def test_reports_issued_before_m16_still_meet_the_contract(openapi_contract):
    counts = {"total": 2, "instrumented": 1, "silent": 0, "unobserved": 1,
              "fractions": {"instrumented": 0.5, "silent": 0.0, "unobserved": 0.5}}
    _component_validator(openapi_contract, "CoverageCounts").validate(counts)


def test_case_format_2_counts_harvested_coverage_and_format_1_does_not():
    schemas = {version: json.loads(CONFORMANCE.joinpath(f"case-v{version}.schema.json").read_text(encoding="utf-8"))
               for version in (1, 2)}
    assert schemas[2]["$id"] == "https://arrufus.github.io/glineage/spec/conformance/2/Case.json"
    counts = {"total": 1, "instrumented": 0, "harvested": 1, "silent": 0, "unobserved": 0}
    for version, valid in ((1, False), (2, True)):
        counts_schema = {"$schema": schemas[version]["$schema"], "$defs": schemas[version]["$defs"],
                         "$ref": "#/$defs/Counts"}
        assert Draft202012Validator(counts_schema).is_valid(counts) is valid
    # Apart from its identity, version and harvested counts, format 2 is format 1.
    second = json.loads(json.dumps(schemas[2]))
    del second["$defs"]["Counts"]["properties"]["harvested"]
    assert {**second, "$id": schemas[1]["$id"], "properties": {**second["properties"], "version": {"const": 1}}} == schemas[1]


def test_published_schemas_include_both_case_formats():
    import importlib
    import sys
    from conftest import ROOT
    sys.path.insert(0, str(ROOT / "tools"))
    published = dict(importlib.import_module("publish_schemas").documents())
    for version in (1, 2):
        assert published[f"https://arrufus.github.io/glineage/spec/conformance/{version}/Case.json"] == \
            CONFORMANCE.joinpath(f"case-v{version}.schema.json").read_bytes()


def test_the_cli_summary_shows_harvested_edges_only_when_a_report_counts_them(capsys):
    def summary(edges):
        cli._show({"reportEnd": "2026-11-23T12:00:00Z", "checkpoint": 3, "rows": [],
                   "coverage": {"endpoints": {"total": 0}, "edges": edges, "lowEdgeCoverage": False}})
        return capsys.readouterr().out.splitlines()[2]

    assert summary({"total": 3, "instrumented": 1, "harvested": 1, "silent": 0, "unobserved": 1}) == \
        "Edges  1/3 instrumented · 1 harvested · 0 silent · 1 unobserved"
    assert summary({"total": 2, "instrumented": 1, "silent": 0, "unobserved": 1}) == \
        "Edges  1/2 instrumented · 0 silent · 1 unobserved"
