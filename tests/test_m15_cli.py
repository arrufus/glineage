"""M15 step 2: `glineage policy` in CI. AC-36 checks one policy against three issued reports: a compliant one, one with
an undeclared outbound flow of personal data, and one whose coverage can't support a rule.

The policy case gives the reports, an hour apart. In the first, customers leave for a bank under an agreement, and a
monitor covers the export. In the second, they also leave for a partner under none. In the third, orders leave for
the bank under a new agreement that no monitor covers.
"""

from datetime import datetime
import json
import re
from urllib.error import URLError
from uuid import uuid4
from xml.etree import ElementTree

from fastapi.testclient import TestClient
import pytest

from conftest import CONFORMANCE, ROOT
from glineage import cli, cli_policies
from test_m1_service import LINEAGE, REGISTRY, Harness, authentication, token


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["report:issue"]},
    "monitor": {"permissions": ["coverage:write"], "sourceId": "crm-monitor"},
    "governance": {"permissions": ["policy:write", "graph:read"]},
}
CASE = CONFORMANCE / "policy-checks.case.json"
POLICY = ROOT / "examples" / "ci" / "policies" / "personal-data-outbound.json"
PATHS = {"registry": REGISTRY, "ingest": LINEAGE, "coverage": "/api/v1/coverage/commands", "issue": "/api/v1/reports"}


def replay(harness):
    """Run the policy case, and return its three reports' IDs in order."""
    reports = []
    for step in json.loads(CASE.read_text(encoding="utf-8"))["steps"]:
        harness.time = datetime.fromisoformat(step["at"])
        if step["op"] == "issue":
            harness.advance()
        response = harness.request("POST", PATHS[step["op"]], step["actor"], json=step["payload"])
        assert response.status_code == step["expect"]["status"], response.text
        if step["op"] == "issue":
            assert response.json()["checkpoint"] == step["expect"]["report"]["K"]
            reports.append(response.json()["reportId"])
    return reports


@pytest.fixture
def service(empty_schema, monkeypatch):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        harness.reports = replay(harness)

        def request(url, bearer, method, path, raw, wait, *, local_auth):
            response = client.request(method, path, content=raw, headers={
                "Authorization": f"Bearer {bearer}", "Content-Type": "application/json"})
            return response.status_code, response.json()

        monkeypatch.setattr(cli, "_call", request)
        monkeypatch.setenv("GLINEAGE_TOKEN", token("reader"))
        yield harness


def outputs(folder, name):
    return {"json": folder / f"{name}.json", "junit": folder / f"{name}.xml", "summary": folder / "summary.md"}


def check(folder, name, *arguments):
    files = outputs(folder, name)
    code = cli.main(["policy", "check", *arguments, "--json-output", str(files["json"]), "--junit", str(files["junit"]),
                     "--summary", str(files["summary"])])
    return code, files


def junit(path):
    """Each rule's test case: its failure type, skipped, or None for a pass."""
    suite = ElementTree.parse(path).getroot().find("testsuite")
    cases = {}
    for case in suite.findall("testcase"):
        failure, skipped = case.find("failure"), case.find("skipped")
        cases[case.get("name")] = failure.get("type") if failure is not None else "skipped" if skipped is not None else None
    return suite, cases


def test_ac36_one_policy_passes_the_compliant_report_and_fails_the_other_two_for_their_reasons(service, tmp_path,
                                                                                                capsys):
    compliant, undeclared, uncovered = service.reports
    results = {}
    for name, report_id in (("compliant", compliant), ("undeclared", undeclared), ("uncovered", uncovered)):
        code, files = check(tmp_path, name, "--file", str(POLICY), "--report", report_id)
        document = json.loads(files["json"].read_text(encoding="utf-8"))
        suite, cases = junit(files["junit"])
        results[name] = code, document["outcome"], document["counts"], cases
        # The JUnit file gives the outcome the JSON gives.
        assert (suite.get("failures") == "0") == (document["outcome"] == "pass") == (code == 0)
        assert {item.get("name"): item.get("value") for item in suite.find("properties")}["reportId"] == report_id
    assert results["compliant"] == (0, "pass", {"pass": 4, "fail": 0, "unknown": 0}, dict.fromkeys(
        ["no-undeclared-personal-outbound", "edge-coverage", "current-pins", "outbound-authority"]))
    assert results["undeclared"] == (1, "fail", {"pass": 2, "fail": 2, "unknown": 0}, {
        "no-undeclared-personal-outbound": "fail", "edge-coverage": None, "current-pins": None,
        "outbound-authority": "fail"})
    assert results["uncovered"] == (1, "fail", {"pass": 2, "fail": 0, "unknown": 2}, {
        "no-undeclared-personal-outbound": "unknown", "edge-coverage": None, "current-pins": None,
        "outbound-authority": "unknown"})

    printed = capsys.readouterr().out
    assert "  FAIL     no-undeclared-personal-outbound: 1 selected result with a listed finding" in printed
    assert ("store://crm -> boundary://partner-api, postgres://crm-db:5432 crm.public.customer: classified personal; "
            "undeclared_flow") in printed
    assert ("store://crm -> boundary://acme-sftp, postgres://crm-db:5432 crm.public.orders: classified personal; "
            "coverage unobserved (no_matching_scope)") in printed
    # Each check appended its summary.
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert summary.count("### Policy personal\\-data\\-outbound version 1") == 3
    assert "| no\\-undeclared\\-personal\\-outbound | no\\_findings | **fail** |" in summary
    assert "| edge\\-coverage | edge\\_coverage | pass |" in summary


def test_an_unknown_rule_is_skipped_when_the_policy_counts_unknown_as_a_pass(service, tmp_path):
    lenient = tmp_path / "lenient.json"
    lenient.write_text(json.dumps({**json.loads(POLICY.read_text(encoding="utf-8")), "unknown": "pass"}),
                       encoding="utf-8")
    code, files = check(tmp_path, "lenient", "--file", str(lenient), "--report", service.reports[2])
    suite, cases = junit(files["junit"])
    assert code == 0 and json.loads(files["json"].read_text(encoding="utf-8"))["outcome"] == "pass"
    assert (suite.get("failures"), suite.get("skipped")) == ("0", "2")
    assert cases["outbound-authority"] == "skipped"


def test_a_registered_policy_is_checked_by_id_against_an_issued_report_or_a_preview(service, tmp_path, capsys,
                                                                                    monkeypatch):
    monkeypatch.setenv("GLINEAGE_TOKEN", token("governance"))
    assert cli.main(["--json", "policy", "register", str(POLICY)]) == 0
    first = json.loads(capsys.readouterr().out)
    # The file's command ID makes sending it again a retry.
    assert cli.main(["--json", "policy", "register", str(POLICY)]) == 0
    assert json.loads(capsys.readouterr().out) == first
    assert cli.main(["policy", "show"]) == 0
    shown = capsys.readouterr().out
    assert "personal-data-outbound version 1 (versions 1): Personal data leaves only under an active agreement" in shown
    assert "  edge-coverage: edge_coverage (minimum 0.5)" in shown
    assert cli.main(["--json", "policy", "show", "personal-data-outbound", "--version", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["registration"]["receiptId"] == first["receiptId"]

    code, files = check(tmp_path, "registered", "personal-data-outbound", "--report", service.reports[1])
    assert code == 1 and json.loads(files["json"].read_text(encoding="utf-8"))["policy"]["source"] == "registered"
    code, files = check(tmp_path, "preview", "personal-data-outbound", "--version", "1", "--preview",
                        "--at", "2026-11-23T11:00:00Z", "--lookback-seconds", "3600")
    previewed = json.loads(files["json"].read_text(encoding="utf-8"))
    assert code == 0 and "reportId" not in previewed["report"] and previewed["report"]["reportEnd"] == "2026-11-23T11:00:00Z"


def test_an_error_exits_1_and_writes_no_result_file(service, tmp_path, capsys, monkeypatch):
    code, files = check(tmp_path, "missing", "--file", str(POLICY), "--report", str(uuid4()))
    assert code == 1 and not any(path.exists() for path in files.values())
    assert json.loads(capsys.readouterr().err)["code"] == "report_not_found"

    def unreachable(*arguments, **options):
        raise URLError("connection refused")

    monkeypatch.setattr(cli, "_call", unreachable)
    code, files = check(tmp_path, "unreachable", "--file", str(POLICY), "--report", service.reports[0])
    assert code == 1 and not any(path.exists() for path in files.values())
    assert "connection refused" in capsys.readouterr().err

    monkeypatch.setattr(cli, "_call", lambda *arguments, **options: (202, {"status": "pending", "checkpoint": 9,
                                                                           "minCheckpoint": 99}))
    code, files = check(tmp_path, "pending", "--file", str(POLICY), "--preview", "--min-checkpoint", "99")
    assert code == 2 and not any(path.exists() for path in files.values())


@pytest.mark.parametrize("arguments, message", [
    (["--report", "r"], "Name a registered policy"),
    (["policy-id", "--file", str(POLICY), "--report", "r"], "Name a registered policy"),
    (["--file", str(POLICY), "--version", "1", "--report", "r"], "--version needs a policy ID"),
    (["policy-id", "--report", "r", "--at", "2026-11-23T11:00:00Z"], "describe a --preview"),
])
def test_check_flags_name_one_policy_and_preview_settings_need_a_preview(service, capsys, arguments, message):
    assert cli.main(["policy", "check", *arguments]) == 1
    assert message in capsys.readouterr().err


# Validation without the service

def test_policy_files_are_validated_without_a_service_or_a_token(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GLINEAGE_TOKEN", raising=False)
    monkeypatch.setattr(cli, "_call", lambda *arguments, **options: pytest.fail("validation called the service"))
    document = json.loads(POLICY.read_text(encoding="utf-8"))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({**document, "unknown": "maybe",
                               "rules": [document["rules"][0], {**document["rules"][1], "minimum": 2}]}), encoding="utf-8")
    repeated = tmp_path / "repeated.json"
    repeated.write_text(json.dumps({**document, "rules": [document["rules"][0]] * 2}), encoding="utf-8")
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")

    assert cli.main(["policy", "validate", str(POLICY)]) == 0
    assert capsys.readouterr().out == f"{POLICY}: valid\n"
    assert cli.main(["policy", "validate", str(POLICY), str(bad), str(repeated), str(broken)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"{POLICY}: valid"
    assert f"{bad}: /rules/1/minimum: 2 is greater than the maximum of 1" in lines
    assert f"{bad}: /unknown: 'maybe' is not one of ['fail', 'pass']" in lines
    assert f"{repeated}: /rules/1/ruleId: Rule ID 'no-undeclared-personal-outbound' appears more than once" in lines
    assert any(line.startswith(f"{broken}: /: {broken} is not a JSON document") for line in lines)
    assert cli.main(["--json", "policy", "validate", str(bad)]) == 1
    assert [item["path"] for item in json.loads(capsys.readouterr().out)[0]["problems"]] == ["/rules/1/minimum", "/unknown"]


def test_the_markdown_summary_shows_data_as_written():
    result = {"policy": {"policyId": "p|q", "policyVersion": 1, "title": "<b>bold</b> *and* `code`", "unknown": "fail",
                         "source": "inline"},
              "report": {"checkpoint": 3, "reportEnd": "2026-11-23T11:00:00Z", "ruleVersion": "phase2-draft-2",
                         "environment": "prod"},
              "outcome": "fail", "counts": {"pass": 0, "fail": 1, "unknown": 0},
              "rules": [{"ruleId": "r|1", "kind": "no_findings", "rule": {}, "result": "fail", "reasonCode": "finding_present",
                         "reason": "1 selected result with a listed finding", "itemCount": 1, "items": [
                             {"edge": {"providerId": "a|b", "consumerId": "[x](javascript:alert(1))",
                                       "dataset": {"namespace": "n", "name": "<img src=x>"}}, "primary": "drift",
                              "coverage": {"level": "instrumented"}, "codes": ["drift"]}]}]}
    text = cli_policies.markdown(result)
    # Without its escapes, the summary holds no mark from the data that Markdown or HTML would act on.
    unescaped = re.sub(r"\\.", "", text)
    for raw in ("<b>", "`code`", "*and*", "[x](javascript", "<img", "p|q", "r|1", "a|b"):
        assert raw not in unescaped
    assert "\\<b\\>bold\\<\\/b\\> \\*and\\* \\`code\\`" in text and "A preview at 2026\\-11\\-23T11\\:00" in text
    assert "\\[x\\]\\(javascript\\:alert\\(1\\)\\)" in text
    root = ElementTree.fromstring(cli_policies.junit(result))
    assert root.find("testsuite/testcase/failure").text.splitlines()[1] == (
        "a|b -> [x](javascript:alert(1)), n <img src=x>: drift")
