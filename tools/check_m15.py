"""Verify M15's policy checks, scheduled reports and notifications: check a policy with the CLI and the example CI job,
read a schedule's runs and its webhooks' deliveries, open the results in the browser by keyboard, and check every API
exchange the interface made against OpenAPI.

The check covers AC-36 and AC-37, as docs/m15-policy-checks-plan.md describes them. The policies and schedules run on a
service of their own, seeded by tools/interface_scenario.py in process before the service starts, on a clock the seed
sets, because a schedule only runs after its registration. The seed replays the policy case with the example policy and
an hourly schedule whose service stops through the 12:00 run, and whose 13:00 run fails while the webhook receiver
refuses its first attempt. It runs against the installed package, or against an image when GLINEAGE_TEST_IMAGE names
one, as CI does with the quickstart image. The interface must be built into the package or the image.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

import httpx
import yaml

from check_m1 import ROOT
from check_m4 import require
from interface_tests import check_exchanges, playwright, prepared, require_built


SPEC = "policies.spec.ts"
EXAMPLES = ROOT / "examples" / "ci"
POLICY = EXAMPLES / "policies" / "personal-data-outbound.json"
SCENES = (
    ("4. A reviewer sees a report's policy results: stored by its run, checked when it opens, or checked against a preview",
     [SPEC, "--grep-invert", "operator"]),
    ("5. An operator sees each schedule with its missed and late runs, its runs, and each webhook delivery",
     [SPEC, "--grep", "operator"]),
)


def _token(env, principal):
    auth = json.loads(Path(env["GLINEAGE_POLICIES_AUTH"]).read_text())
    return next(token for token, name in auth["tokens"].items() if name == principal)


def _api(env, principal):
    return httpx.Client(base_url=env["GLINEAGE_POLICIES_UI"], headers={"Authorization": f"Bearer {_token(env, principal)}"},
                        timeout=30)


def _junit(path):
    suite = ElementTree.parse(path).getroot().find("testsuite")
    return {case.get("name"): "failure" if case.find("failure") is not None else
            "skipped" if case.find("skipped") is not None else "pass" for case in suite.findall("testcase")}


def checked(env, folder):
    """AC-36: one policy, from its file, against the compliant report, the undeclared outbound flow and the report whose
    coverage can't support a rule. The CLI's JSON must equal the API's, and its JUnit must give the same outcome."""
    seeded = json.loads(env["GLINEAGE_POLICIES"])
    document = json.loads(POLICY.read_text(encoding="utf-8"))
    executable = Path(sys.executable).with_name("glineage")
    with _api(env, "reader") as reader:
        for name, report, code in (("compliant", seeded["passing"], 0), ("undeclared", seeded["byHand"], 1),
                                   ("uncovered", seeded["scheduled"], 1)):
            files = {kind: Path(folder) / f"{name}.{kind}" for kind in ("json", "xml", "md")}
            result = subprocess.run(
                [str(executable), "--url", env["GLINEAGE_POLICIES_UI"], "--auth-file", env["GLINEAGE_POLICIES_AUTH"],
                 "--principal", "reader", "policy", "check", "--file", str(POLICY), "--report", report,
                 "--json-output", str(files["json"]), "--junit", str(files["xml"]), "--summary", str(files["md"])],
                capture_output=True, text=True, timeout=60)
            require(result.returncode == code, f"The {name} report's check exited {result.returncode}: {result.stderr}")
            cli = json.loads(files["json"].read_text(encoding="utf-8"))
            api = reader.post("/api/v1/policy-checks", json={"policy": document, "reportId": report}).raise_for_status().json()
            require(cli == api, f"The CLI's result for the {name} report differs from the API's")
            cases = _junit(files["xml"])
            require(("failure" not in cases.values()) == (cli["outcome"] == "pass") == (code == 0),
                    f"The {name} report's JUnit gives another outcome")
            counts = cli["counts"]
            print(f"   The {name} report: {cli['outcome']}, exit {code}. {counts['pass']} rules pass, {counts['fail']} "
                  f"fail and {counts['unknown']} are unknown. The JSON equals the API's, and the JUnit agrees.", flush=True)
            for rule in cli["rules"]:
                if rule["result"] != "pass":
                    print(f"      {rule['ruleId']}: {rule['result']}, {rule['reason']}", flush=True)


def ci_job(env, folder):
    """AC-36 in CI: the GitLab example's commands, in bash, against the schedule's newest report, which fails."""
    job = yaml.safe_load((EXAMPLES / "gitlab-ci.yml").read_text(encoding="utf-8"))["glineage-policies"]
    workspace = Path(folder) / "repository"
    shutil.copytree(EXAMPLES / "policies", workspace / "policies")
    binaries = Path(sys.executable).parent
    environment = {"PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}", "HOME": str(workspace),
                   "GLINEAGE_URL": env["GLINEAGE_POLICIES_UI"], "GLINEAGE_TOKEN": _token(env, "reader"),
                   "GLINEAGE_SCHEDULE": json.loads(env["GLINEAGE_POLICIES"])["schedule"]}
    # The job's first command installs glineage. The installed package stands in for it.
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", "\n".join(job["script"][1:])], cwd=workspace,
                            env=environment, capture_output=True, text=True, timeout=120)
    require(result.returncode == 1, f"The CI job exited {result.returncode}: {result.stdout}{result.stderr}")
    kept = sorted(path.name for path in workspace.glob(job["artifacts"]["reports"]["junit"]))
    require(kept == ["personal-data-outbound.xml"], f"The CI job kept {kept}")
    cases = _junit(workspace / "policy-results" / "personal-data-outbound.xml")
    print(f"   The job failed, as the schedule's newest report fails the policy, and kept {kept[0]} for GitLab's Tests tab: "
          + ", ".join(f"{name} {outcome}" for name, outcome in cases.items()), flush=True)


def notified(env):
    """AC-37: the schedule's runs and deliveries, and the receiver's verification of every signature."""
    seeded = json.loads(env["GLINEAGE_POLICIES"])
    with _api(env, "on-call") as operator:
        runs = operator.get(f"/api/v1/schedules/{seeded['schedule']}/runs").raise_for_status().json()["items"]
        deliveries = operator.get("/api/v1/operator/deliveries").raise_for_status().json()["items"]
    shown = [(run["runAt"][11:16], run["status"], bool(run.get("late"))) for run in runs]
    require(shown == [("13:00", "issued", True), ("12:00", "missed", False), ("11:00", "issued", False)],
            f"The runs were {shown}")
    for run in reversed(runs):
        outcome = ", ".join(f"{item['policyId']} {item.get('outcome', 'not checked')}" for item in run.get("policies", []))
        print(f"   The {run['runAt']} run: {run['status']}{', late' if run.get('late') else ''}"
              f"{f'. {outcome}' if outcome else ''}", flush=True)
    retried = next(item for item in deliveries if item["target"] == "governance" and item["runAt"].startswith("2026-11-23T13"))
    statuses = [attempt.get("status") for attempt in retried["attempts"]]
    require(retried["status"] == "delivered" and statuses == [503, 204], f"The 13:00 webhook's attempts were {statuses}")
    unconfigured = [item for item in deliveries if item["target"] == "security"]
    require(len(unconfigured) == 2 and all(item["status"] == "failed" for item in unconfigured),
            "The unconfigured target's deliveries didn't fail")
    require(all(item["signed"] for item in seeded["received"]) and len(seeded["received"]) == 3,
            "A webhook's signature didn't verify")
    print(f"   The 13:00 webhook was refused with 503, then accepted on its retry with the same webhook ID. The receiver "
          f"verified all {len(seeded['received'])} attempts' signatures with code of its own. Each run's delivery to a "
          "target the configuration lacks failed, and says so.", flush=True)


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    require_built()
    failed = []
    with TemporaryDirectory(prefix="glineage-m15-") as folder, prepared(dsn) as env:
        print("The policies and schedules run on a service of their own. Each browser test moves by keyboard alone, runs "
              "axe's WCAG 2.2 AA rules on every screen and state, and fails on a breach of the Content Security Policy.",
              flush=True)
        scene("1. AC-36: the CLI checks one policy against a compliant report, an undeclared outbound flow of personal "
              "data, and a report whose coverage can't support a rule")
        checked(env, folder)
        scene("2. AC-36: the example CI job fails on the schedule's newest report, and keeps its JUnit report")
        ci_job(env, folder)
        scene("3. AC-37: the service stopped through the 12:00 run, and the 13:00 run's policy failed while the receiver "
              "was unavailable")
        notified(env)
        for title, arguments in SCENES:
            scene(title)
            if playwright(env, arguments) != 0:
                failed.append(title)
        scene("6. Every API exchange the interface made matches the OpenAPI contract")
        if not check_exchanges(env):
            failed.append("6. The API exchanges")
    require(not failed, "These scenes failed: " + "; ".join(failed))
    print("\nM15 policy check passed. The temporary services, identity provider, credentials and schemas were removed.",
          flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pause", action="store_true", help="Wait for Enter before each scene")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    try:
        smoke(os.environ["GLINEAGE_TEST_DSN"], args.pause)
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nCheck stopped.\n")
