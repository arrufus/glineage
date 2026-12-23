"""M15 step 1: the four kinds of rule and the policy outcome, against hand-built reports, and the published schema."""

import json

from jsonschema import Draft202012Validator
import pytest

from glineage import policies
from glineage.contracts import SCHEMAS
from glineage.policies import MAX_ITEMS, Policy, evaluate
from glineage.reconciliation import FINDING_ORDER


END = "2026-11-23T12:00:00Z"
SCALE = ["public", "internal", "Confidential", "restricted"]
OUT, IN = "boundary://out", "boundary://in"
BOUNDARIES = {OUT: "outbound", IN: "inbound"}
AGREEMENT = {"agreementId": "crm-billing", "revisionId": "v1", "activationReceiptId": "00000000-0000-4000-8000-000000000001"}
POLICY_SCHEMA = json.loads(SCHEMAS.joinpath("Policy-1.json").read_text(encoding="utf-8"))


def row(consumer="app://billing", provider="store://crm", name="crm.customer", *, findings=(), level="instrumented",
        label=None, agreement=None, details=None):
    classification = {"rank": 0, "source": "none"}
    if label is not None:
        on_list = label.casefold() in [item.casefold() for item in SCALE]
        rank = [item.casefold() for item in SCALE].index(label.casefold()) + 1 if on_list else len(SCALE) + 1
        classification = {"label": label, "rank": rank, "onList": on_list, "source": "override"}
    findings = list(findings)
    return {
        "edge": {"providerId": provider, "consumerId": consumer, "dataset": {"namespace": "postgres://crm", "name": name},
                 "providerEnvironment": "production", "consumerEnvironment": "production"},
        "primary": findings[0] if findings else None, "findings": findings,
        "findingDetails": details if details is not None else [{"code": code, "reason": "r"} for code in findings],
        "coverage": {"level": level, "reasonCode": "checkpoint_complete" if level == "instrumented" else "no_scope"},
        "classification": classification, "activeAgreement": agreement,
    }


def report(*rows, agreements=(), scale=SCALE, end=END):
    levels = [item["coverage"]["level"] for item in rows]
    counts = {level: levels.count(level) for level in ("instrumented", "silent", "unobserved")}
    document = {"reportEnd": end, "checkpoint": 9, "ruleVersion": "phase2-draft-2",
                "request": {"reportEnd": end, "environment": "production"},
                "coverage": {"edges": {"total": len(rows), **counts}}, "rows": list(rows),
                "agreementFindings": list(agreements)}
    if scale is not None:
        document["classificationScale"] = {"labels": scale}
    return document


def policy(*rules, unknown="fail"):
    return Policy.model_validate({"policyId": "p", "policyVersion": 1, "title": "Test policy", "unknown": unknown,
                                  "rules": [{"ruleId": f"r{index}", **rule} for index, rule in enumerate(rules)]},
                                 ).model_dump(exclude_none=True)


def one(rule, document, boundaries=BOUNDARIES):
    return evaluate(policy(rule), document, boundaries)["rules"][0]


def lag(*records, agreement=AGREEMENT):
    return {"code": "version_lag", "reason": "r", "agreement": agreement, "supersededContracts": [
        {"providerId": "store://crm", "type": "odcs", "id": "crm", "version": version, "effectiveAt": at,
         "receiptId": "00000000-0000-4000-8000-000000000002"} for version, at in records]}


# no_findings

UNDECLARED = {"kind": "no_findings", "codes": ["undeclared_flow"]}


def test_a_listed_finding_fails_whatever_the_coverage_and_names_the_row():
    result = one(UNDECLARED, report(row(findings=["undeclared_flow"], level="unobserved"), row(name="other")))
    assert (result["result"], result["reasonCode"], result["itemCount"], result["selectedRows"]) == (
        "fail", "finding_present", 1, 2)
    assert result["items"][0]["edge"]["dataset"]["name"] == "crm.customer"
    assert result["items"][0]["codes"] == ["undeclared_flow"] and result["items"][0]["coverage"]["level"] == "unobserved"


def test_no_listed_finding_passes_with_instrumented_rows_and_is_unknown_without():
    assert one(UNDECLARED, report(row(findings=["drift"]), row(name="other")))["result"] == "pass"
    result = one(UNDECLARED, report(row(findings=["drift"]), row(name="other", level="silent")))
    assert (result["result"], result["reasonCode"], result["itemCount"]) == ("unknown", "incomplete_coverage", 1)
    assert result["items"][0]["coverage"] == {"level": "silent", "reasonCode": "no_scope"}


def test_with_no_row_selected_the_rule_passes():
    result = one({**UNDECLARED, "boundary": "outbound"}, report(row(findings=["undeclared_flow"], level="unobserved")))
    assert (result["result"], result["selectedRows"], result["reason"]) == ("pass", 0, "No row matches the rule's selectors")


def test_minimum_classification_selects_rows_ranked_at_or_above_it_and_labels_off_the_list():
    rule = {**UNDECLARED, "minimumClassification": " confidential "}
    below = row(name="internal", findings=["undeclared_flow"], label="internal")
    unclassified = row(name="none", findings=["undeclared_flow"])
    assert one(rule, report(below, unclassified))["result"] == "pass"
    for label in ("CONFIDENTIAL", "restricted", "secret"):
        result = one(rule, report(below, row(name=label, findings=["undeclared_flow"], label=label)))
        assert result["result"] == "fail" and [item["classification"] for item in result["items"]] == [label]


def test_a_minimum_classification_off_the_list_or_without_a_list_fails_the_rule():
    rule = {**UNDECLARED, "minimumClassification": "personal"}
    result = one(rule, report(row()))
    assert (result["result"], result["reasonCode"]) == ("fail", "unknown_label") and "'personal'" in result["reason"]
    result = one(rule, report(row(), scale=None))
    assert (result["result"], result["reasonCode"]) == ("fail", "unknown_label") and "no classification list" in result["reason"]


def test_boundary_selects_rows_with_a_boundary_of_that_direction_at_either_end():
    outbound = row(consumer=OUT, findings=["undeclared_flow"])
    inbound = row(provider=IN, consumer="app://billing", name="vendor.daily", findings=["undeclared_flow"])
    internal = row(name="internal", findings=["undeclared_flow"])
    rule = {**UNDECLARED, "boundary": "outbound"}
    result = one(rule, report(outbound, inbound, internal))
    assert [item["edge"]["consumerId"] for item in result["items"]] == [OUT] and result["selectedRows"] == 1
    result = one({**UNDECLARED, "boundary": "inbound"}, report(outbound, inbound, internal))
    assert [item["edge"]["providerId"] for item in result["items"]] == [IN]
    # An outbound boundary that provides a dataset is still at one end of the row.
    assert one(rule, report(row(provider=OUT, findings=["undeclared_flow"])))["itemCount"] == 1


def test_agreement_level_findings_count_only_when_the_rule_selects_by_neither():
    agreement = {"agreement": AGREEMENT, "providerId": "store://crm", "consumerId": "app://billing", "reason": "r",
                 "primary": "version_lag", "findings": ["version_lag"],
                 "findingDetails": [{**lag(("1.0.0", END)), "id": "00000000-0000-4000-8000-00000000000a"}]}
    rule = {"kind": "no_findings", "codes": ["version_lag"]}
    result = one(rule, report(row(), agreements=[agreement]))
    assert result["result"] == "fail" and result["items"] == [
        {"agreement": AGREEMENT, "codes": ["version_lag"], "findingIds": ["00000000-0000-4000-8000-00000000000a"]}]
    assert one({**rule, "minimumClassification": "public"}, report(row(), agreements=[agreement]))["result"] == "pass"
    assert one({**rule, "boundary": "outbound"}, report(row(), agreements=[agreement]))["result"] == "pass"


def test_an_issued_report_s_finding_ids_are_named_and_a_preview_s_are_absent():
    issued = row(findings=["undeclared_flow", "drift"], details=[
        {"code": "undeclared_flow", "id": "00000000-0000-4000-8000-00000000000b"},
        {"code": "drift", "id": "00000000-0000-4000-8000-00000000000c"}])
    item = one(UNDECLARED, report(issued))["items"][0]
    assert item["findingIds"] == ["00000000-0000-4000-8000-00000000000b"]
    assert "findingIds" not in one(UNDECLARED, report(row(findings=["undeclared_flow"])))["items"][0]


# edge_coverage

def test_edge_coverage_compares_the_instrumented_share_with_the_minimum_as_written():
    rows = [row(name=str(index), level="instrumented" if index < 9 else "unobserved") for index in range(10)]
    result = one({"kind": "edge_coverage", "minimum": 0.9}, report(*rows))
    assert (result["result"], result["coverage"]) == ("pass", {"total": 10, "instrumented": 9, "harvested": 0, "silent": 0,
                                                               "unobserved": 1, "share": 0.9})
    result = one({"kind": "edge_coverage", "minimum": 0.91}, report(*rows))
    assert (result["result"], result["reasonCode"], result["itemCount"]) == ("fail", "coverage_below_minimum", 1)
    assert result["items"][0]["edge"]["dataset"]["name"] == "9"
    assert one({"kind": "edge_coverage", "minimum": 0}, report(row(level="silent")))["result"] == "pass"
    assert one({"kind": "edge_coverage", "minimum": 1}, report(row(), row(name="b", level="silent")))["result"] == "fail"


def test_edge_coverage_is_unknown_when_the_report_has_no_edges():
    result = one({"kind": "edge_coverage", "minimum": 0.5}, report())
    assert (result["result"], result["reasonCode"], result["coverage"]["total"]) == ("unknown", "no_edges", 0)


# current_pins

def test_a_pin_superseded_more_than_max_days_before_the_report_end_fails():
    details = [lag(("1.0.0", "2026-10-01T12:00:00Z"), ("1.1.0", "2026-11-20T12:00:00Z"))]
    document = report(row(findings=["version_lag"], agreement=AGREEMENT, details=details))
    result = one({"kind": "current_pins", "maxDays": 30}, document)
    assert (result["result"], result["reasonCode"], result["supersededPins"]) == ("fail", "superseded_pin", 2)
    assert result["items"] == [{"agreement": AGREEMENT, "contract": {"providerId": "store://crm", "type": "odcs", "id": "crm",
                                                                    "version": "1.0.0"},
                                "supersededAt": "2026-10-01T12:00:00Z", "daysSuperseded": 53}]
    assert one({"kind": "current_pins", "maxDays": 60}, document)["result"] == "pass"
    # Exactly maxDays is not more than maxDays.
    assert one({"kind": "current_pins", "maxDays": 53}, document)["result"] == "pass"
    assert one({"kind": "current_pins", "maxDays": 52}, document)["result"] == "fail"


def test_current_pins_reads_agreement_level_results_counts_each_pin_once_and_is_never_unknown():
    details = [lag(("1.0.0", "2026-01-01T00:00:00Z"))]
    rows = [row(name=name, findings=["version_lag"], agreement=AGREEMENT, details=details, level="unobserved")
            for name in ("a", "b")]
    other = {**AGREEMENT, "agreementId": "crm-audit"}
    agreement = {"agreement": other, "providerId": "store://crm", "consumerId": "app://audit", "reason": "r",
                 "primary": "version_lag", "findings": ["version_lag"],
                 "findingDetails": [lag(("1.0.0", "2026-01-01T00:00:00Z"), agreement=other)]}
    result = one({"kind": "current_pins", "maxDays": 30}, report(*rows, agreements=[agreement]))
    assert result["result"] == "fail" and [item["agreement"]["agreementId"] for item in result["items"]] == [
        "crm-audit", "crm-billing"]
    assert one({"kind": "current_pins", "maxDays": 30}, report(row(level="unobserved")))["result"] == "pass"


# outbound_authority

AUTHORITY = {"kind": "outbound_authority"}


def test_an_outbound_flow_without_an_active_agreement_fails_and_one_with_passes():
    result = one(AUTHORITY, report(row(consumer=OUT), row(consumer=OUT, name="orders", agreement=AGREEMENT)))
    assert (result["result"], result["reasonCode"], result["itemCount"], result["selectedRows"]) == (
        "fail", "outbound_without_agreement", 1, 2)
    result = one(AUTHORITY, report(row(consumer=OUT, agreement=AGREEMENT)))
    assert (result["result"], result["reason"]) == ("pass", "The outbound row has an active agreement")


def test_outbound_authority_reads_only_rows_whose_consumer_is_an_outbound_boundary():
    document = report(row(), row(provider=OUT, name="returned"), row(provider=IN, name="vendor"), row(consumer=IN, name="x"))
    result = one(AUTHORITY, document)
    assert (result["result"], result["selectedRows"]) == ("pass", 0)


def test_outbound_authority_selects_by_classification_and_is_unknown_without_coverage():
    document = report(row(consumer=OUT, label="internal"), row(consumer=OUT, name="b", label="restricted",
                                                                agreement=AGREEMENT, level="unobserved"))
    rule = {**AUTHORITY, "minimumClassification": "confidential"}
    result = one(rule, document)
    assert (result["result"], result["selectedRows"], result["items"][0]["edge"]["dataset"]["name"]) == ("unknown", 1, "b")
    assert one(AUTHORITY, document)["result"] == "fail"
    assert one({**AUTHORITY, "minimumClassification": "secret"}, document)["reasonCode"] == "unknown_label"


# The policy

def test_a_policy_fails_on_a_failed_rule_and_on_an_unknown_one_only_when_it_says_so():
    document = report(row(findings=["drift"], level="unobserved"))
    unknown_rule, failing_rule = {"kind": "no_findings", "codes": ["undeclared_flow"]}, {"kind": "edge_coverage", "minimum": 1}
    for unknown, outcome in (("fail", "fail"), ("pass", "pass")):
        result = evaluate(policy(unknown_rule, unknown=unknown), document, {})
        assert (result["outcome"], result["counts"]) == (outcome, {"pass": 0, "fail": 0, "unknown": 1})
    result = evaluate(policy(unknown_rule, failing_rule, unknown="pass"), document, {})
    assert (result["outcome"], result["counts"]) == ("fail", {"pass": 0, "fail": 1, "unknown": 1})
    assert [item["ruleId"] for item in result["rules"]] == ["r0", "r1"]
    assert result["rules"][1]["rule"] == {"ruleId": "r1", "kind": "edge_coverage", "minimum": 1.0}


def test_a_rule_lists_at_most_the_item_limit_and_counts_them_all():
    rows = [row(name=f"d{index:03}", findings=["undeclared_flow"]) for index in range(MAX_ITEMS + 5)]
    result = one(UNDECLARED, report(*rows))
    assert len(result["items"]) == MAX_ITEMS and result["itemCount"] == MAX_ITEMS + 5


def test_rows_from_reports_without_classification_select_as_unclassified():
    legacy = row(findings=["undeclared_flow"])
    del legacy["classification"]
    assert one({**UNDECLARED, "minimumClassification": "public"}, report(legacy))["result"] == "pass"
    assert one(UNDECLARED, report(legacy))["result"] == "fail"


# The model and the published schema

VALID = [
    {"policyId": "p", "policyVersion": 1, "title": "T", "unknown": "pass", "rules": [{"ruleId": "a", "kind": "current_pins",
                                                                                    "maxDays": 0}]},
    {"policyId": "p", "policyVersion": 2147483647, "title": "T", "description": "D", "environments": ["production", "test"],
     "unknown": "fail", "rules": [
         {"ruleId": "a", "kind": "no_findings", "codes": list(FINDING_ORDER), "minimumClassification": "x", "boundary": "inbound"},
         {"ruleId": "b", "kind": "edge_coverage", "minimum": 1}, {"ruleId": "c", "kind": "edge_coverage", "minimum": 0.25},
         {"ruleId": "d", "kind": "outbound_authority"}, {"ruleId": "e", "kind": "outbound_authority",
                                                         "minimumClassification": "x"}]},
]
BASE = VALID[0]
INVALID = [
    {key: value for key, value in BASE.items() if key != "unknown"},
    {key: value for key, value in BASE.items() if key != "rules"},
    {**BASE, "rules": []},
    {**BASE, "extra": True},
    {**BASE, "policyVersion": 0},
    {**BASE, "policyVersion": "1"},
    {**BASE, "unknown": "skip"},
    {**BASE, "title": ""},
    {**BASE, "title": "x" * 201},
    {**BASE, "policyId": "a\u0000b"},
    {**BASE, "environments": []},
    {**BASE, "environments": ["production", "production"]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "no_findings", "codes": []}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "no_findings", "codes": ["drift", "drift"]}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "no_findings", "codes": ["unknown_code"]}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "no_findings", "codes": ["drift"], "boundary": "sideways"}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "no_findings", "codes": ["drift"], "minimumClassification": "   "}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "no_findings", "codes": ["drift"], "minimum": 1}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "edge_coverage", "minimum": 1.5}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "edge_coverage", "minimum": True}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "edge_coverage"}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "current_pins", "maxDays": -1}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "current_pins", "maxDays": 1.5}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "outbound_authority", "boundary": "outbound"}]},
    {**BASE, "rules": [{"ruleId": "a", "kind": "custom"}]},
    {**BASE, "rules": [{"kind": "current_pins", "maxDays": 1}]},
    {**BASE, "rules": [{"ruleId": f"r{index}", "kind": "current_pins", "maxDays": 1} for index in range(51)]},
]
# The model checks what JSON Schema can't express: rule IDs each appear once.
MODEL_ONLY = [{**BASE, "rules": [BASE["rules"][0], BASE["rules"][0]]}]


def test_the_published_schema_is_valid_and_published_under_the_canonical_site():
    Draft202012Validator.check_schema(POLICY_SCHEMA)
    assert POLICY_SCHEMA["$id"] == policies.SCHEMA_ID
    import importlib
    import sys
    from conftest import ROOT
    sys.path.insert(0, str(ROOT / "tools"))
    published = dict(importlib.import_module("publish_schemas").documents())
    assert published[policies.SCHEMA_ID] == SCHEMAS.joinpath("Policy-1.json").read_bytes()


@pytest.mark.parametrize("document", VALID)
def test_the_schema_accepts_what_the_model_accepts(document):
    Policy.model_validate(document)
    assert not list(Draft202012Validator(POLICY_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
                    .iter_errors(document))


@pytest.mark.parametrize("document", INVALID)
def test_the_schema_refuses_what_the_model_refuses(document):
    with pytest.raises(ValueError):
        Policy.model_validate(document)
    assert list(Draft202012Validator(POLICY_SCHEMA).iter_errors(document))


@pytest.mark.parametrize("document", MODEL_ONLY)
def test_the_model_also_refuses_repeated_rule_ids(document):
    with pytest.raises(ValueError, match="rule ID"):
        Policy.model_validate(document)


def test_the_interface_contract_holds_the_published_schema(openapi_contract):
    """OpenAPI's policy components are the published schema's, with its definitions named Policy..."""
    def convert(node):
        if isinstance(node, dict):
            return {key: "#/components/schemas/Policy" + value.removeprefix("#/$defs/") if key == "$ref" else convert(value)
                    for key, value in node.items()}
        return [convert(item) for item in node] if isinstance(node, list) else node

    schemas = openapi_contract["components"]["schemas"]
    top = {key: value for key, value in POLICY_SCHEMA.items() if key not in ("$schema", "$id", "$defs", "title")}
    assert schemas["PolicyDocument"] == convert(top)
    for name, definition in POLICY_SCHEMA["$defs"].items():
        assert schemas["Policy" + name] == convert(definition), name


def test_the_finding_codes_are_the_reports():
    assert POLICY_SCHEMA["$defs"]["FindingCode"]["enum"] == list(FINDING_ORDER)
