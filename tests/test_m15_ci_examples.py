"""M15 step 2: the example CI jobs. Their commands run in a shell, with the installed `glineage`, against a service on
loopback, so the examples can't fall behind the CLI.

The service is the schedule tests' hourly schedule over the policy case. Its 11:00 report passes the example policy,
and its 12:00 report fails it.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from threading import Thread
import time
from xml.etree import ElementTree

import pytest
import uvicorn
import yaml

from conftest import ROOT
from test_m15_schedules import scheduled, until
from test_m1_service import token


pytestmark = pytest.mark.integration
EXAMPLES = ROOT / "examples" / "ci"
INSTALL = 'pip install "glineage>0.2.1"'


@contextmanager
def serving(app):
    """The app on a loopback port, beside the test client that holds its lifespan."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning"))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline and thread.is_alive(), "The test service didn't start"
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(10)
        listener.close()


@pytest.fixture
def service(empty_schema):
    with scheduled(empty_schema) as harness, serving(harness.app) as url:
        harness.url = url
        yield harness


def workspace(folder):
    """A repository that holds the example policies, as the examples expect."""
    shutil.copytree(EXAMPLES / "policies", folder / "policies")
    return folder


def shell(script, folder, service, **variables):
    """Run commands as the CI systems do: bash, stopping at the first failed command, with `glineage` installed."""
    binaries = Path(sys.executable).parent
    assert (binaries / "glineage").exists()
    environment = {"PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}", "HOME": str(folder),
                   "GLINEAGE_URL": service.url, "GLINEAGE_TOKEN": token("reader"), "GLINEAGE_SCHEDULE": "hourly",
                   **variables}
    return subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=folder, env=environment,
                          capture_output=True, text=True, timeout=120)


def github():
    workflow = yaml.safe_load((EXAMPLES / "github-actions.yml").read_text(encoding="utf-8"))
    return workflow, workflow["jobs"]["check"]


def gitlab():
    return yaml.safe_load((EXAMPLES / "gitlab-ci.yml").read_text(encoding="utf-8"))["glineage-policies"]


def results(folder):
    """Each kept policy's outcome, from its JSON and its JUnit file."""
    found = {}
    for path in sorted((folder / "policy-results").glob("*.json")):
        suite = ElementTree.parse(path.with_suffix(".xml")).getroot().find("testsuite")
        found[path.stem] = json.loads(path.read_text(encoding="utf-8"))["outcome"], suite.get("failures")
    return found


def test_the_github_workflow_passes_a_passing_report_and_fails_a_failing_one(service, tmp_path):
    workflow, job = github()
    assert set(workflow["permissions"].values()) == {"read"}
    uses = [step["uses"].split("@")[0] for step in job["steps"] if "uses" in step]
    assert uses == ["actions/checkout", "actions/setup-python", "actions/upload-artifact"]
    assert all(len(step["uses"].split("@")[1].split()[0]) == 40 for step in job["steps"] if "uses" in step)
    kept = job["steps"][-1]
    assert (kept["if"], kept["with"]["path"]) == ("always()", "policy-results/")
    commands = [step["run"] for step in job["steps"] if "run" in step]
    assert commands[0] == INSTALL
    assert job["env"] == {"GLINEAGE_URL": "${{ secrets.GLINEAGE_URL }}",
                          "GLINEAGE_TOKEN": "${{ secrets.GLINEAGE_TOKEN }}",
                          "GLINEAGE_SCHEDULE": "${{ vars.GLINEAGE_SCHEDULE }}"}

    for clock, code, outcome in (("11:05", 0, ("pass", "0")), ("12:05", 1, ("fail", "2"))):
        until(service, clock)
        folder = workspace(tmp_path / clock.replace(":", ""))
        summary = folder / "step-summary.md"
        for number, command in enumerate(commands[1:]):
            ran = shell(command, folder, service, GITHUB_STEP_SUMMARY=str(summary))
            assert ran.returncode == (code if number else 0), ran.stdout + ran.stderr
        assert results(folder) == {"personal-data-outbound": outcome}
        assert f"### Policy personal\\-data\\-outbound version 1\\: {outcome[0]}\n" in summary.read_text(encoding="utf-8")


def test_the_gitlab_job_keeps_its_junit_reports_when_a_check_fails(service, tmp_path):
    job = gitlab()
    assert job["image"].startswith("python:3.12")
    assert job["artifacts"] == {"when": "always", "paths": ["policy-results/"],
                                "reports": {"junit": "policy-results/*.xml"}}
    assert job["script"][0] == INSTALL
    script = "\n".join(job["script"][1:])

    until(service, "11:05")
    until(service, "12:05")
    folder = workspace(tmp_path)
    ran = shell(script, folder, service)
    assert ran.returncode == 1, ran.stdout + ran.stderr
    assert "FAIL     no-undeclared-personal-outbound" in ran.stdout
    assert results(folder) == {"personal-data-outbound": ("fail", "2")}
    assert sorted(path.name for path in folder.glob(job["artifacts"]["reports"]["junit"])) == [
        "personal-data-outbound.xml"]
    assert "**fail**" in (folder / "policy-results" / "summary.md").read_text(encoding="utf-8")


def test_an_error_fails_the_job_and_keeps_no_results(service, tmp_path):
    until(service, "11:05")
    folder = workspace(tmp_path)
    ran = shell("\n".join(gitlab()["script"][1:]), folder, service, GLINEAGE_SCHEDULE="absent")
    assert ran.returncode == 1 and "schedule_not_found" in ran.stderr + ran.stdout
    assert list((folder / "policy-results").iterdir()) == []


def test_an_invalid_policy_stops_the_job_before_any_check(service, tmp_path):
    folder = workspace(tmp_path)
    policy = json.loads((folder / "policies" / "personal-data-outbound.json").read_text(encoding="utf-8"))
    (folder / "policies" / "broken.json").write_text(json.dumps({**policy, "unknown": "maybe"}), encoding="utf-8")
    ran = shell("\n".join(gitlab()["script"][1:]), folder, service)
    assert ran.returncode == 1 and "broken.json" in ran.stdout + ran.stderr
    assert not (folder / "policy-results").exists()
