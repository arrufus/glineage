"""The end-to-end guide's walkthrough: docs/end-to-end-testing.md, part 2.

The scenario files in examples/e2e and the guide's commands run here as the guide runs them: the installed `glineage`
and the scripts, in a shell's working folder, against a service on loopback with its projector and the real clock.
The assertions are the outcomes the guide quotes, so a change that breaks the files, the scripts or the story fails
here first. Browser steps, the schedule's runs and the operations steps have checks of their own.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import csv
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
from threading import Thread
import time
from xml.etree import ElementTree

import pytest
import uvicorn

from conftest import ROOT
from glineage.api import create_app
from glineage.auth import AuthConfig, Authenticator


pytestmark = pytest.mark.integration
EXAMPLES = ROOT / "examples" / "e2e"
BINARIES = Path(sys.executable).parent
CUSTOMERS = "crm.public.customers"
VENDOR_EXPORT = ("boundary://insight-vendor", "exports/customers.csv")

# The guide's identities, as section 2.1 writes them.
PRINCIPALS = {
    "admin": {"permissions": ["registry:write", "diagnostics:read", "graph:read", "operator:read"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain", "operator:read"]},
    "crm-steward": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
    "billing-steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["billing-team"]},
    "governance": {"permissions": ["classification:write", "policy:write", "graph:read", "register:export"]},
    "issuer": {"permissions": ["report:issue"]},
    "reader": {"permissions": ["graph:read"]},
    "billing-airflow": {"permissions": ["ingest:write"], "sourceId": "billing-airflow"},
    "crm-monitor": {"permissions": ["coverage:write"], "sourceId": "crm-monitor"},
    "harvester": {"permissions": ["ingest:write", "coverage:write"], "sourceId": "warehouse-harvest"},
    "pricing-api": {"permissions": ["ingest:write"], "sourceId": "pricing-api"},
}


@contextmanager
def serving(app):
    """The app on a loopback port, with its lifespan, so its projector runs as a deployment's does."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        assert time.monotonic() < deadline and thread.is_alive(), "The test service didn't start"
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(15)
        listener.close()


class Deployment:
    """The guide's working folder: the auth file, a copy of examples/e2e as scenario/, and the service's address."""

    def __init__(self, folder, url):
        self.folder, self.url = folder, url
        self.environment = {**os.environ, "PATH": f"{BINARIES}{os.pathsep}{os.environ['PATH']}",
                            "GLINEAGE_URL": url, "HOME": str(folder)}

    def _run(self, command, expect):
        ran = subprocess.run(command, cwd=self.folder, env=self.environment, capture_output=True, text=True,
                             timeout=300)
        assert ran.returncode == expect, f"{' '.join(command)} exited {ran.returncode}\n{ran.stdout}\n{ran.stderr}"
        return ran.stdout + ran.stderr

    def glineage(self, principal, *arguments, expect=0):
        """`glineage_as PRINCIPAL ARGUMENTS`, the guide's shortcut, with stdout and stderr together."""
        return self._run([str(BINARIES / "glineage"), "--auth-file", "glineage-auth.json",
                          "--principal", principal, *arguments], expect)

    def json(self, principal, *arguments):
        ran = subprocess.run([str(BINARIES / "glineage"), "--auth-file", "glineage-auth.json", "--principal",
                              principal, "--json", *arguments], cwd=self.folder, env=self.environment,
                             capture_output=True, text=True, timeout=300)
        assert ran.returncode == 0, ran.stdout + ran.stderr
        return json.loads(ran.stdout)

    def script(self, name, *arguments, expect=0):
        return self._run([sys.executable, f"scenario/{name}", *arguments], expect)

    def send(self, principal, *arguments):
        """A write, then the ledger checkpoint it reached, which the next read waits for."""
        self.glineage(principal, *arguments)
        return self.json("admin", "operator", "status")["ledgerCheckpoint"]

    def preview(self, checkpoint):
        return rows(self.json("reader", "report", "preview", "--min-checkpoint", str(checkpoint)))

    def write(self, name, document):
        (self.folder / name).write_text(json.dumps(document), encoding="utf-8")
        return name


def rows(report):
    return {(row["edge"]["consumerId"], row["edge"]["dataset"]["name"]): row for row in report["rows"]}


def primary(found):
    return {edge: row["primary"] for edge, row in found.items()}


def stamp(moment):
    return moment.isoformat().replace("+00:00", "Z")


def impact(output):
    """Each consumer's state, from impact's lines: CONSUMER  NAMESPACE / NAME  STATE · ..."""
    return {line.split()[0]: line.split()[4] for line in output.splitlines() if line.startswith("app://")}


@pytest.fixture
def deployment(empty_schema, tmp_path):
    shutil.copytree(EXAMPLES, tmp_path / "scenario", ignore=shutil.ignore_patterns("__pycache__"))
    config = {"mode": "development", "principals": PRINCIPALS,
              "tokens": {secrets.token_urlsafe(32): name for name in PRINCIPALS}}
    (tmp_path / "glineage-auth.json").write_text(json.dumps(config), encoding="utf-8")
    app = create_app(empty_schema, Authenticator(AuthConfig.model_validate(config)), run_scheduler=False)
    with serving(app) as url:
        yield Deployment(tmp_path, url)


def test_the_guides_walkthrough_plays_out_as_it_says(deployment):
    run = deployment

    # 2.2 · The registry's 16 files, then one again, which changes nothing.
    sent = run.glineage("admin", "registry", "send", "scenario/registry")
    assert sent.count(" · receipt ") == 16 and "at checkpoint 16" in sent
    assert "(already sent)" in run.glineage("admin", "registry", "send", "scenario/registry/01-endpoint-crm-warehouse.json")

    # 2.3 · The contract, the classification list and the vendor export's classification, and three agreements.
    assert "revision 1.0.0" in run.glineage("crm-steward", "contract", "register", "scenario/contracts/register-1.0.0.json",
                                            "--document", "scenario/contracts/crm-customers-1.0.0.odcs.yaml")
    run.glineage("governance", "registry", "send", "scenario/governance")
    assert run.glineage("crm-steward", "registry", "send", "scenario/agreements").count(" · receipt ") == 6

    # 2.4 · A week of billing's runs. Sending a day again returns its receipts; changing its rows is refused.
    history = run.script("send_history.py", "--url", run.url)
    assert "Sent 21 events." in history
    latest_day = run.script("send_history.py", "--url", run.url, "--days", "1").splitlines()[:3]
    assert all(line in history.splitlines() for line in latest_day)
    assert "409 event_conflict" in run.script("send_history.py", "--url", run.url, "--days", "1", "--rows", "5", expect=1)

    # 2.5 · The first report: T-06's findings.
    issued = run.json("issuer", "report", "issue")
    first = run.json("reader", "report", "show", issued["reportId"])
    found = rows(first)
    assert primary(found) == {
        VENDOR_EXPORT: "undeclared_flow",
        ("app://billing", CUSTOMERS): "out_of_scope_attributes",
        ("app://finance-dashboard", CUSTOMERS): "unverified_agreement",
        ("app://billing", "crm.public.invoices"): "unverified_agreement",
        ("app://billing", "crm.public.orders"): "undeclared_flow",
    }
    attributes = [detail for detail in found[("app://billing", CUSTOMERS)]["findingDetails"]
                  if detail["code"] == "out_of_scope_attributes"]
    assert attributes and "email" in json.dumps(attributes)
    assert {found[VENDOR_EXPORT]["classification"]["label"], found[("app://billing", CUSTOMERS)]["classification"]["label"]} == {"personal"}

    # 2.6 · The monitor's heartbeat and 8 days of checkpoints prove invoices dormant. A gap interrupts that; a repair
    # restores it.
    now = datetime.now(timezone.utc).replace(microsecond=0)
    run.glineage("crm-monitor", "coverage", "heartbeat", run.write("heartbeat.json", {
        "commandId": "crm-to-billing-heartbeat", "kind": "heartbeat", "scopeId": "crm-to-billing"}))
    checkpointed = run.send("crm-monitor", "coverage", "checkpoint", run.write("checkpoint.json", {
        "commandId": "crm-to-billing-through", "kind": "checkpoint", "scopeId": "crm-to-billing",
        "interval": {"start": stamp(now - timedelta(days=8)), "end": stamp(now)}}))
    invoices = ("app://billing", "crm.public.invoices")
    assert run.preview(checkpointed)[invoices]["primary"] == "dormant_agreement"

    hour = now.replace(minute=0, second=0) - timedelta(days=2)
    gap = run.json("crm-monitor", "coverage", "gap", run.write("gap.json", {
        "commandId": "crm-to-billing-gap", "kind": "gap", "scopeId": "crm-to-billing",
        "interval": {"start": stamp(hour), "end": stamp(hour + timedelta(hours=1))},
        "reason": "The monitor was down for an hour"}))
    assert run.preview(gap["checkpoint"])[invoices]["primary"] == "unverified_agreement"
    repaired = run.send("crm-monitor", "coverage", "repair", run.write("repair.json", {
        "commandId": "crm-to-billing-repair-1", "kind": "repair", "scopeId": "crm-to-billing",
        "supersedesReceiptId": gap["receiptId"], "reason": "The monitor replayed the hour and found no runs"}))
    assert run.preview(repaired)[invoices]["primary"] == "dormant_agreement"

    # 2.7 · The dashboard's access log, checked, harvested, and harvested again without its state.
    run.script("harvest_log.py")
    configuration = json.loads((run.folder / "harvest" / "harvester.json").read_text(encoding="utf-8"))
    checked = run.glineage("harvester", "harvest", "check", "--config", "harvest/harvester.json",
                           "--period", configuration["start"])
    assert "1 events for" in checked and '"readCount":2' in checked.replace(" ", "")
    assert "SELECT" not in checked.upper()
    harvested = run.glineage("harvester", "harvest", "run", "--config", "harvest/harvester.json", "--once")
    assert "0 open gaps" in harvested
    after_harvest = run.preview(run.json("admin", "operator", "status")["ledgerCheckpoint"])
    assert after_harvest[("app://finance-dashboard", CUSTOMERS)]["primary"] == "governed_flow"
    (run.folder / "harvest" / "harvester-state.json").unlink()
    again = run.glineage("harvester", "harvest", "run", "--config", "harvest/harvester.json", "--once")
    assert "0 new" in again and " 1 new" not in again

    # 2.8 · The pricing API's 1,000 reads, as one summary.
    assert "Sent one summary of 1000 reads of crm.public.customers" in run.script("read_summary.py", "--url", run.url)
    pricing = run.preview(run.json("admin", "operator", "status")["ledgerCheckpoint"])[("app://pricing-api", CUSTOMERS)]
    assert pricing["findings"] == ["undeclared_flow"]
    assert [observation["readCount"] for observation in pricing["observations"]] == [1000]

    # 2.9 · Contract 2.0.0, and who it would affect.
    run.glineage("crm-steward", "contract", "register", "scenario/contracts/register-2.0.0.json",
                 "--document", "scenario/contracts/crm-customers-2.0.0.odcs.yaml")
    change = run.glineage("reader", "impact", "--provider", "store://crm-warehouse", "--type", "ODCS",
                          "--id", "crm-customers", "--from", "1.0.0", "--to", "2.0.0")
    assert "2 affected, 1 unknown, 0 unaffected" in change and "drops email; retypes segment" in change
    assert impact(change) == {"app://billing": "affected", "app://finance-dashboard": "affected",
                              "app://pricing-api": "unknown"}
    email = run.glineage("reader", "impact", "--provider", "store://crm-warehouse", "--namespace",
                         "postgresql://crm-db:5432", "--name", CUSTOMERS, "--attribute", "email")
    assert impact(email) == {"app://billing": "affected", "app://finance-dashboard": "unaffected",
                             "app://pricing-api": "unknown"}

    # 2.10 · The registers, and an export, which needs its own grant.
    dataset = ("--namespace", "postgresql://crm-db:5432", "--name", CUSTOMERS)
    readers = run.glineage("reader", "consumers", *dataset)
    assert all(text in readers for text in ("agreement crm-billing-customers active",
                                            "agreement crm-finance-dashboard active", "no agreement", "harvested"))
    transfers = run.glineage("reader", "transfers")
    assert "outbound to Insight Analytics (vendor) via boundary://insight-vendor" in transfers
    assert "personal · no agreement" in transfers
    assert "forbidden" in run.glineage("reader", "consumers", *dataset, "--export", "csv", "--output", "consumers.csv",
                                       expect=1)
    run.glineage("governance", "consumers", *dataset, "--export", "csv", "--output", "consumers.csv")
    exported = (run.folder / "consumers.csv").read_text(encoding="utf-8")
    assert all(consumer in exported for consumer in ("app://billing", "app://finance-dashboard", "app://pricing-api"))
    assert len(list(csv.DictReader(exported.splitlines()))) == 3

    # 2.11 · The policy fails on the vendor export, in its output and its JUnit file.
    assert "valid" in run.glineage("reader", "policy", "validate", "scenario/policy-personal-data-outbound.json")
    run.glineage("governance", "policy", "register", "scenario/policy-personal-data-outbound.json")
    report = run.json("issuer", "report", "issue")
    checked = run.glineage("reader", "policy", "check", "personal-data-outbound", "--report", report["reportId"],
                           "--junit", "policy.xml", expect=1)
    assert "Policy personal-data-outbound version 1: fail" in checked
    for line in ("FAIL     no-undeclared-personal-outbound", "FAIL     outbound-authority", "pass     edge-coverage"):
        assert line in checked
    assert checked.count("app://billing -> boundary://insight-vendor") == 2
    junit = ElementTree.parse(run.folder / "policy.xml").getroot()
    assert len(junit.findall(".//testcase")) == 3 and len(junit.findall(".//failure")) == 2

    # 2.12 · The browser's draft for orders: what billing's steward proposes in T-25.
    drafts = run.glineage("billing-steward", "discover", "agreements", "--report", report["reportId"])
    orders = drafts[drafts.index("crm.public.orders"):]
    for term in ("7 observations", "cadence 86400 s", "volume 5000 to 5060 rows", "attributes order_id, total",
                 "purpose left out"):
        assert term in orders.split("Propose with:")[0], orders

    # 2.15 · The schedule registers. Its runs are the M15 checks'.
    run.glineage("issuer", "registry", "send", "scenario/schedule-every-5-minutes.json")
    assert "every 5 minutes" in run.glineage("reader", "schedule", "show", "every-5-minutes")

    # T-43 · The first report is as it was issued.
    assert run.json("reader", "report", "show", issued["reportId"]) == first


def test_a_policy_with_a_repeated_rule_id_fails_validation(tmp_path):
    """T-23, which needs no service: the guide's broken policy."""
    policy = json.loads((EXAMPLES / "policy-personal-data-outbound.json").read_text(encoding="utf-8"))
    policy["rules"][1]["ruleId"] = "edge-coverage"
    (tmp_path / "broken-policy.json").write_text(json.dumps(policy), encoding="utf-8")
    ran = subprocess.run([str(BINARIES / "glineage"), "policy", "validate", "broken-policy.json"], cwd=tmp_path,
                         capture_output=True, text=True, timeout=60)
    assert ran.returncode == 1
    assert "Rule ID 'edge-coverage' appears more than once" in ran.stdout + ran.stderr


def test_every_command_file_is_one_command_with_a_unique_id():
    """The guide sends these files with `registry send` and `contract register`, which identify each by its commandId."""
    files = [path for path in EXAMPLES.rglob("*.json") if path.name != "policy-personal-data-outbound.json"]
    commands = [json.loads(path.read_text(encoding="utf-8")) for path in files]
    assert len(commands) == 27
    assert all(command["version"] == 1 and command["commandId"].startswith("e2e-") for command in commands)
    assert len({command["commandId"] for command in commands}) == len(commands)
