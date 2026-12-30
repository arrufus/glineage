"""The records the browser tests read, seeded over the HTTP API so they work against an image too.

`replay` runs an M8 or M9 conformance case, each on a service of its own because every case starts from an empty
ledger. `seed_reference` sends the local reference workload, for timing the graph. `seed` seeds a scenario that follows
the M4 coverage check and adds what the screens need:

- CRM feeds billing three datasets under agreements, each with a different coverage outcome.
- An undeclared flow crosses into a staging environment, and a second hop from billing to a ledger gives the graph a
  neighbourhood to widen.
- A transit store hands one delivery on without a delivery ID, which leaves an inferred candidate.

The first report is issued, then a late delivery interrupts a checkpoint and an operator withdraws the staging run.
The browser test reissues the report, which withdraws two findings and keeps the first report as issued.

`seed_stewardship` seeds a service of its own for the M13 writes, so they change nothing the other tests read.
`seed_registers` seeds one for the M14 registers, whose boundary endpoints and contract would change the others'
reports. Its dataset also has M16's harvested consumer, a dashboard that a file harvester finds in an access log. `seed_policies` seeds one for M15's policies and schedules, in process and before the service starts, because
a schedule only runs after its registration.
"""

from base64 import b64decode, b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from check_m1 import CONFORMANCE, LINEAGE, ROOT
from glineage.api import create_app
from glineage.auth import AuthConfig, Authenticator
from glineage.contracts import RUN_SCHEMA_URL
from glineage.harvest import Config, Harvester
from glineage.harvest.file import FilePlatform
from glineage.projection import project_batch
from glineage.schedules import Runner
from glineage.sdk import share_facet
from glineage.storage import Store
from glineage.webhooks import Sender, load_targets, queue
from measure_m5 import fixture, handoffs, load_profile, updates


PRODUCER = "https://glineage.example/interface-tests"
SOURCE = "airflow-fixture"
WAREHOUSE, RELAY, JOBS = "warehouse://demo", "warehouse://relay", "demo-ui"
CRM, BILLING, ANALYTICS, LEDGER = "store://crm", "app://billing", "app://analytics", "app://ledger"
WRITER, HUB, READER = "app://relay-writer", "store://relay-hub", "app://relay-reader"
CUSTOMERS, INVOICES, SETTLEMENT = "crm.customers", "crm.invoices", "crm.settlement"
LOOKBACK = 14400

# Development principals besides check_m1's operator, reader and producer.
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "monitor": {"permissions": ["coverage:write"], "sourceId": SOURCE},
    "issuer": {"permissions": ["graph:read", "report:issue"]},
    "maintainer": {"permissions": ["evidence:correct"]},
    "watcher": {"permissions": ["operator:read", "diagnostics:read"]},
}
SETTINGS = {
    "GLINEAGE_DEFAULT_ENVIRONMENT": "production", "GLINEAGE_HEARTBEAT_SECONDS": "86400",
    "GLINEAGE_VOLUME_TOLERANCE": "0", "GLINEAGE_LOW_COVERAGE_THRESHOLD": "0.8", "GLINEAGE_TRANSIT_WINDOW_SECONDS": "86400",
}


# The M8 and M9 conformance cases the contract views show, and the principals their steps act as.
CASES = ("schema-drift", "out-of-scope-attributes", "classification", "contract-adoption")
CASE_PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
}
CASE_PATHS = {"registry": "/api/v1/registry/commands", "ingest": LINEAGE, "preview": "/api/v1/reports/preview"}

# The M13 stewards, one for each endpoint's party, who write in the browser, with a classifier and a registrar who
# accepts discovery's suggestions.
STEWARD_PRINCIPALS = {
    "crm-steward": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
    "billing-steward": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["billing-team"]},
    "finance-steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["finance-team"]},
    "classifier": {"permissions": ["classification:write", "graph:read"]},
    "registrar": {"permissions": ["registry:write", "graph:read", "diagnostics:read"]},
    "issuer": {"permissions": ["graph:read", "report:issue"]},
}
ERP = "erp://finance"
CONTRACT = ("ODCS", "crm-customer")

# The M14 registers' readers: one who may export them, and one who may only read them.
REGISTER_PRINCIPALS = {
    "reviewer": {"permissions": ["graph:read", "register:export", "policy:write", "report:issue"]},
    "crm-steward": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
    "marketing-steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["marketing-team"]},
    "issuer": {"permissions": ["graph:read", "report:issue"]},
    # M16: the harvester sends what it reads and attests its periods, under its own source. The watcher reads the
    # operations page's monitors.
    "harvester": {"permissions": ["ingest:write", "coverage:write"], "sourceId": "crm-harvest"},
    "watcher": {"permissions": ["operator:read", "graph:read"]},
}
CRM_DB, CUSTOMER_TABLE = "postgres://crm-db:5432", "crm.public.customer"
DASHBOARD, HARVEST_JOBS, HARVEST_SCOPE = "report://finance-dashboard", "harvest://crm-db", "crm-reads"

# M15: the policy case's actors, a governance principal who registers the policy and the schedules, an operator on call
# who reads schedules and deliveries, and a watcher who reads only deliveries. Readers read the reports' policies.
POLICY_PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["graph:read", "report:issue"]},
    "monitor": {"permissions": ["coverage:write"], "sourceId": "crm-monitor"},
    "governance": {"permissions": ["policy:write", "report:issue", "graph:read"]},
    "on-call": {"permissions": ["operator:read", "graph:read"]},
    "watcher": {"permissions": ["operator:read"]},
}
POLICY_CASE_PATHS = {"registry": "/api/v1/registry/commands", "ingest": LINEAGE, "coverage": "/api/v1/coverage/commands",
                     "issue": "/api/v1/reports"}
MARKETING, GATEWAY, LANDING = "app://marketing", "boundary://acme-sftp", "boundary://vendor-landing"
RELAYS, STORE, ARCHIVE = ("app://relay-a", "app://relay-b"), "store://analytics", "store://archive"
COLUMN_LINEAGE = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
SCHEMA_FACET = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json"


def require(condition, message):
    if not condition:
        raise RuntimeError(f"The browser test scenario is wrong: {message}")


def seed_reference(client, headers):
    """Send the local reference workload as tools/measure_m5.py does, one request at a time, and wait for projection.

    Returns the workload's two environments and the pilot profile's report budget, which the graph must open within.
    """
    workloads = CONFORMANCE / "reference-workload.json"
    profile, pilot = load_profile(workloads, "local-reference"), load_profile(workloads, "pilot")
    anchor = datetime.now(timezone.utc).replace(microsecond=0)
    start, sent_at = anchor - timedelta(hours=1), anchor - timedelta(minutes=15)
    environment, warehouse, jobs, transit = fixture(client, headers, uuid4().hex[:10], start)

    def post(path, role, body):
        return client.post(path, headers=headers[role], json=body, timeout=30).raise_for_status().json()

    for index in range(profile["runs"]):
        for event in updates(index, profile["datasets"], sent_at, warehouse, jobs):
            post(LINEAGE, "producer", event)
    post("/api/v1/coverage/commands", "monitor", {"commandId": f"{environment}:completed", "kind": "checkpoint",
                                                  "scopeId": environment,
                                                  "interval": {"start": start.isoformat(), "end": anchor.isoformat()}})
    last = None
    for event in handoffs(profile["transitHandoffs"], transit, sent_at):
        last = post(LINEAGE, "producer", event)
    deadline = time.monotonic() + 60
    while True:
        response = client.post("/api/v1/reports/preview", headers=headers["reader"], timeout=30,
                               json={"environment": transit["environment"], "minCheckpoint": last["checkpoint"]})
        if response.status_code != 202:
            break
        require(time.monotonic() < deadline, "the reference workload did not project")
        time.sleep(0.2)
    response = client.post("/api/v1/reports/preview", headers=headers["reader"], json={"environment": environment}, timeout=30)
    require(len(response.raise_for_status().json()["rows"]) == profile["datasets"], "the reference workload lost a dataset")
    return {"environments": [environment, transit["environment"]],
            "budgetMilliseconds": pilot["budgets"]["reportP95Milliseconds"]}


def replay(client, headers, name):
    """Run a conformance case's steps over HTTP and check what it expects, as the conformance tests do in process.

    The service keeps its real clock. A case's times are in its commands and events, so only receipt times differ.
    """
    case = json.loads(CONFORMANCE.joinpath(f"{name}.case.json").read_text(encoding="utf-8"))
    for step in case["steps"]:
        deadline = time.monotonic() + 30
        while True:
            response = client.post(CASE_PATHS[step["op"]], headers=headers[step["actor"]], json=step["payload"])
            # A preview waits for projection, which the in-process runner advances by hand.
            if not (step["op"] == "preview" and response.status_code == 202):
                break
            require(time.monotonic() < deadline, f"{name}: projection did not catch up")
            time.sleep(0.2)
        expected, body = step["expect"], response.json()
        require((response.status_code, body.get("checkpoint")) == (expected["status"], expected["checkpoint"]),
                f"{name}: {step['op']} at {step['at']} gave {response.status_code} {response.text[:300]}")
        if facts := expected.get("report"):
            rows = [{"edge": {key: row["edge"][key] for key in ("providerId", "consumerId", "dataset")},
                     "primary": row["primary"]} for row in body["rows"]]
            require((body["reportEnd"], body["checkpoint"], rows) == (facts["T"], facts["K"], facts["rows"]),
                    f"{name}: the preview at {facts['T']} differs from the case")


def stamp(value):
    return value.isoformat().replace("+00:00", "Z")


def dataset(namespace, name, *, rows=None, delivery=None, direction="input", fields=None):
    item = {"namespace": namespace, "name": name}
    if fields is not None:
        item["facets"] = {"schema": {"_producer": PRODUCER, "_schemaURL": SCHEMA_FACET,
                                     "fields": [{"name": field} for field in fields]}}
    if rows is not None:
        item["inputFacets"] = {"inputStatistics": {
            "_producer": PRODUCER,
            "_schemaURL": "https://openlineage.io/spec/facets/1-0-0/InputStatisticsInputDatasetFacet.json",
            "rowCount": rows,
        }}
    if delivery is not None:
        item[f"{direction}Facets"] = {"glineage_share": share_facet(PRODUCER, direction, delivery_id=delivery)}
    return item


def run(job, at, inputs=(), outputs=()):
    return {"schemaURL": RUN_SCHEMA_URL, "producer": PRODUCER, "eventType": "COMPLETE", "eventTime": stamp(at),
            "run": {"runId": str(uuid4())}, "job": {"namespace": JOBS, "name": job},
            "inputs": list(inputs), "outputs": list(outputs)}


def seed(client, headers):
    """Seed the scenario and return the facts the browser tests compare with."""
    numbers = count(1)

    def post(path, principal, body):
        response = client.post(path, headers=headers[principal], json=body)
        require(response.status_code < 300, f"{path} returned {response.status_code}: {response.text}")
        return response.json()

    def registry(kind, data, principal="operator"):
        return post("/api/v1/registry/commands", principal,
                    {"version": 1, "kind": kind, "commandId": f"{kind}-{next(numbers)}", "data": data})

    def coverage(kind, scope, **values):
        return post("/api/v1/coverage/commands", "monitor",
                    {"commandId": f"{kind}-{next(numbers)}", "kind": kind, "scopeId": scope, **values})

    def until_ready(read):
        deadline = time.monotonic() + 30
        while (result := read()).get("status") == "pending":
            require(time.monotonic() < deadline, "projection did not catch up")
            time.sleep(0.2)
        return result

    def request(at, checkpoint):
        return {"reportEnd": at, "lookbackSeconds": LOOKBACK, "minCheckpoint": checkpoint}

    # Event times in the past let the service keep its real receipt clock, as the M4 check does.
    now = datetime.now(timezone.utc).replace(microsecond=0)
    through = now - timedelta(hours=1)
    start = through - timedelta(hours=4)

    for endpoint, kind, environment, party, transit in (
        (CRM, "data_store", "production", "crm-team", False), (BILLING, "application", "production", "billing-team", False),
        (LEDGER, "application", "production", "finance-team", False),
        (ANALYTICS, "application", "staging", "analytics-team", False),
        (WRITER, "application", "production", "billing-team", False), (HUB, "data_store", "production", "billing-team", True),
        (READER, "application", "production", "finance-team", False),
    ):
        registry("register_endpoint", {"endpointId": endpoint, "endpointType": kind, "environment": environment,
                                       "partyId": party, "transit": transit})
    for namespace, name, endpoint in ((WAREHOUSE, "crm.*", CRM), (WAREHOUSE, "billing.*", BILLING), (RELAY, "handoff.*", HUB)):
        registry("register_mapping", {"entityKind": "dataset", "namespace": namespace, "name": name, "endpointId": endpoint})
    jobs = {"billing": BILLING, "analytics": ANALYTICS, "ledger": LEDGER, "relay-writer": WRITER, "relay-reader": READER}
    for job, endpoint in jobs.items():
        registry("register_mapping", {"entityKind": "job", "namespace": JOBS, "name": job, "endpointId": endpoint})
    registry("register_source", {"sourceId": SOURCE, "environment": "production",
                                 "jobScopes": [{"namespace": JOBS, "name": job} for job in jobs]})

    agreements = {}
    for name in (CUSTOMERS, INVOICES, SETTLEMENT):
        agreement = name.replace(".", "-")
        agreements[name] = agreement
        selection = {"namespace": WAREHOUSE, "name": name}
        data = {"agreementId": agreement, "revisionId": "v1", "providerId": CRM, "consumerId": BILLING,
                "purpose": f"Bill from CRM {name.split('.')[1]}", "selectors": [selection], "validFrom": stamp(start),
                "cadenceSeconds": 14400, "cadenceTolerance": 0}
        if name == SETTLEMENT:
            data["volumeLimits"] = {"unit": "rows", "basis": "delivery", "min": 0, "max": 10}
        registry("propose_agreement", data, "provider")
        registry("activate_agreement", {"agreementId": agreement, "revisionId": "v1", "effectiveAt": stamp(start)}, "provider")
        registry("register_scope", {"scopeId": name, "sourceId": SOURCE, "endpointId": CRM, "direction": "outbound",
                                    "dataset": selection, "counterpartyEndpointIds": [BILLING], "effectiveFrom": stamp(start)})

    # Proposals that make the agreement list run past one page of 100.
    for number in range(98):
        registry("propose_agreement", {"agreementId": f"draft-{number:03}", "revisionId": "v1", "providerId": CRM,
                                       "consumerId": LEDGER, "purpose": "A draft for the ledger",
                                       "selectors": [{"namespace": WAREHOUSE, "name": f"crm.draft{number:03}"}],
                                       "validFrom": stamp(start)}, "provider")

    producer = lambda event: post(LINEAGE, "producer", event)  # noqa: E731
    producer(run("billing", through - timedelta(minutes=10), [dataset(WAREHOUSE, SETTLEMENT, rows=12)]))
    gap = {"start": stamp(start + timedelta(hours=1)), "end": stamp(start + timedelta(hours=2))}
    coverage("gap", INVOICES, interval=gap, reason="The controlled invoice source could not account for this hour")
    for name in (CUSTOMERS, INVOICES, SETTLEMENT):
        coverage("checkpoint", name, interval={"start": stamp(start), "end": stamp(through)})
        coverage("heartbeat", name)
    staging = producer(run("analytics", through + timedelta(minutes=10), [dataset(WAREHOUSE, "crm.contacts")]))
    producer(run("ledger", through + timedelta(minutes=15), [dataset(WAREHOUSE, "billing.invoices")]))
    # The reader names no delivery, so the hand-off through the transit store can only be inferred.
    producer(run("relay-writer", through + timedelta(minutes=20),
                 outputs=[dataset(RELAY, "handoff.daily", delivery="handoff-1", direction="output")]))
    last = producer(run("relay-reader", through + timedelta(minutes=25), [dataset(RELAY, "handoff.daily")]))

    at = stamp(datetime.now(timezone.utc).replace(microsecond=0))
    issued = until_ready(lambda: post("/api/v1/reports", "issuer", request(at, last["checkpoint"])))
    first = client.get(f"/api/v1/reports/{issued['reportId']}", headers=headers["reader"]).raise_for_status().json()
    primary = {row["edge"]["dataset"]["name"]: row["primary"] for row in first["rows"]}
    require(primary == {CUSTOMERS: "dormant_agreement", INVOICES: "unverified_agreement", SETTLEMENT: "drift",
                        "crm.contacts": "undeclared_flow", "billing.invoices": "undeclared_flow"}, f"first report {primary}")
    require(len(first["inferredCandidates"]) == 1, "expected one inferred candidate")

    # A late delivery contradicts the customers checkpoint, and the staging run turns out to be a mistake.
    late = producer(run("billing", start + timedelta(minutes=15), [dataset(WAREHOUSE, CUSTOMERS)]))
    withdrawn = post("/api/v1/operator/event-corrections", "maintainer", {
        "commandId": "withdraw-staging-run", "action": "withdraw", "supersedesReceiptId": staging["receiptId"],
        "reason": "The analytics run read a test copy, not CRM contacts"})
    # Waiting for projection here means the browser's reissue evaluates the correction.
    preview = until_ready(lambda: post("/api/v1/reports/preview", "reader", request(at, withdrawn["checkpoint"])))
    rows = {row["edge"]["dataset"]["name"]: row for row in preview["rows"]}
    require("crm.contacts" not in rows and rows[CUSTOMERS]["primary"] == "unverified_agreement"
            and rows[CUSTOMERS]["coverage"]["interruptions"][0]["receiptId"] == late["receiptId"],
            "a reissue should drop the withdrawn run and show the interruption")
    dormant = next(row for row in first["rows"] if row["edge"]["dataset"]["name"] == CUSTOMERS)["findingDetails"][0]["id"]

    rejected = client.post(LINEAGE, headers=headers["producer"], json={"eventType": "COMPLETE"})
    require(rejected.status_code >= 400 and rejected.json().get("receiptId"), "a rejected submission should have a receipt")
    return {
        "reportEnd": at, "lookbackSeconds": LOOKBACK, "first": first["reportId"],
        "dormantFinding": dormant, "lateReceipt": late["receiptId"], "withdrawnReceipt": staging["receiptId"],
        "rejectedReceipt": rejected.json()["receiptId"], "agreements": agreements,
    }


def seed_stewardship(client, headers):
    """Seed an active agreement from CRM to billing, and an undeclared flow from billing to the ledger, then issue a report.

    The ledger reads billing's invoices hourly, with row counts and an input schema the source vouches for, so the
    flow's draft has a cadence, volume limits and permitted attributes a steward can keep or leave out. CRM registers two versions of a contract, and a classification list is set. After
    the report, billing reads two datasets no mapping covers, and a job outside the source's scopes is refused, for
    discovery to suggest. Returns the report and the records the stewardship tests write to.
    """
    numbers = count(1)

    def post(path, principal, body):
        response = client.post(path, headers=headers[principal], json=body)
        require(response.status_code < 300, f"{path} returned {response.status_code}: {response.text}")
        return response.json()

    def registry(kind, data, principal="operator"):
        return post("/api/v1/registry/commands", principal,
                    {"version": 1, "kind": kind, "commandId": f"{kind}-{next(numbers)}", "data": data})

    now = datetime.now(timezone.utc).replace(microsecond=0)
    start = now - timedelta(hours=8)
    for endpoint, kind, party in ((CRM, "data_store", "crm-team"), (BILLING, "application", "billing-team"),
                                  (LEDGER, "application", "finance-team")):
        registry("register_endpoint", {"endpointId": endpoint, "endpointType": kind, "environment": "production",
                                       "partyId": party})
    for name, endpoint in (("crm.*", CRM), ("billing.*", BILLING)):
        registry("register_mapping", {"entityKind": "dataset", "namespace": WAREHOUSE, "name": name, "endpointId": endpoint})
    for job, endpoint in (("billing", BILLING), ("ledger", LEDGER)):
        registry("register_mapping", {"entityKind": "job", "namespace": JOBS, "name": job, "endpointId": endpoint})
    registry("register_source", {"sourceId": SOURCE, "environment": "production",
                                 "jobScopes": [{"namespace": JOBS, "name": job} for job in ("billing", "ledger")],
                                 "inputSchemaShowsColumnsRead": True})
    agreement = CUSTOMERS.replace(".", "-")
    registry("propose_agreement", {"agreementId": agreement, "revisionId": "v1", "providerId": CRM, "consumerId": BILLING,
                                   "purpose": "Bill from CRM customers", "validFrom": stamp(start),
                                   "selectors": [{"namespace": WAREHOUSE, "name": CUSTOMERS}]}, "crm-steward")
    registry("activate_agreement", {"agreementId": agreement, "revisionId": "v1", "effectiveAt": stamp(start)}, "crm-steward")
    # The M9 adoption case's contract documents, registered by CRM's steward.
    case = json.loads((CONFORMANCE / "contract-adoption.case.json").read_text())
    for step in case["steps"]:
        if step["op"] == "registry" and step["payload"]["kind"] == "register_contract":
            registry("register_contract", {**step["payload"]["data"], "providerId": CRM}, "crm-steward")
    registry("set_classification_scale", {"labels": ["public", "internal", "confidential"],
                                          "reason": "The organization's data handling policy"}, "classifier")

    producer = lambda event: post(LINEAGE, "producer", event)  # noqa: E731
    producer(run("billing", now - timedelta(hours=1), [dataset(WAREHOUSE, CUSTOMERS)]))
    for hour in range(6):
        last = producer(run("ledger", start + timedelta(hours=1 + hour),
                            [dataset(WAREHOUSE, "billing.invoices", rows=100 + hour, fields=("invoice_id", "total"))]))
    deadline = time.monotonic() + 30
    body = {"reportEnd": stamp(now), "lookbackSeconds": 9 * 3600, "minCheckpoint": last["checkpoint"]}
    while (issued := post("/api/v1/reports", "issuer", body)).get("status") == "pending":
        require(time.monotonic() < deadline, "projection did not catch up")
        time.sleep(0.2)
    report = client.get(f"/api/v1/reports/{issued['reportId']}", headers=headers["reader"]).raise_for_status().json()
    primary = {row["edge"]["dataset"]["name"]: row["primary"] for row in report["rows"]}
    require(set(primary) == {CUSTOMERS, "billing.invoices"} and primary["billing.invoices"] == "undeclared_flow",
            f"stewardship report {primary}")

    producer(run("billing", now - timedelta(minutes=30), [dataset(ERP, "ap.invoices"), dataset(ERP, "ap.payments")]))
    refused = client.post(LINEAGE, headers=headers["producer"], json=run("unscoped", now - timedelta(minutes=20)))
    require(refused.status_code == 403 and refused.json()["code"] == "job_out_of_scope", f"refused run {refused.text}")
    return {"report": issued["reportId"], "reportEnd": stamp(now), "agreement": agreement,
            "flow": {"provider": BILLING, "consumer": LEDGER, "namespace": WAREHOUSE, "name": "billing.invoices"},
            "contract": {"providerId": CRM, "type": CONTRACT[0], "id": CONTRACT[1]},
            "dataset": {"providerId": CRM, "namespace": WAREHOUSE, "name": CUSTOMERS}, "sourceId": SOURCE, "discovered": ERP}


def lineage_output(name, fields, source=(CRM_DB, CUSTOMER_TABLE), *, delivery=None, dataset_level=False):
    """An output whose column lineage maps each of its fields to one field of a source, by default the customer
    table. Lineage at the dataset level alone names the source but pairs no fields."""
    inputs = [{"namespace": source[0], "name": source[1], "field": field, "transformations": [{"type": "DIRECT"}]}
              for field in fields]
    item = dataset(WAREHOUSE, name, delivery=delivery, direction="output")
    item["facets"] = {"columnLineage": {
        "_producer": PRODUCER, "_schemaURL": COLUMN_LINEAGE, "dataset": inputs if dataset_level else [],
        "fields": {} if dataset_level else {f"out_{entry['field'].replace('.', '_')}": {"inputFields": [entry]}
                                            for entry in inputs}}}
    return item


def seed_registers(client, headers):
    """Seed who reads the CRM customer table, and what crosses the boundary, then issue a report.

    Billing reads the table's email under an active agreement that pins the contract's 2.1.0, and marketing reads the
    address's city while its proposal awaits activation. An SFTP gateway to a bank takes the table with no agreement
    and no column evidence, and billing reads a vendor's feed from a landing zone. Two transit relays hand the table
    to an analytics store, with deliveries whose column lineage pairs their customer_id, and to an archive, whose
    lineage at the dataset level leaves it inferred. The CRM registers the contract's 2.1.0 and a 2.2.0 that drops
    email and retypes customer_id, so the change affects billing directly and the analytics store through transit.
    Returns the records the register tests open.
    """
    numbers = count(1)

    def post(path, principal, body):
        response = client.post(path, headers=headers[principal], json=body)
        require(response.status_code < 300, f"{path} returned {response.status_code}: {response.text}")
        return response.json()

    def registry(kind, data, principal="operator"):
        return post("/api/v1/registry/commands", principal,
                    {"version": 1, "kind": kind, "commandId": f"{kind}-{next(numbers)}", "data": data})

    now = datetime.now(timezone.utc).replace(microsecond=0)
    start = now - timedelta(hours=8)
    for endpoint, kind, party in ((CRM, "data_store", "crm-team"), (BILLING, "application", "billing-team"),
                                  (MARKETING, "application", "marketing-team"), (STORE, "data_store", "analytics-team"),
                                  (ARCHIVE, "data_store", "analytics-team")):
        registry("register_endpoint", {"endpointId": endpoint, "endpointType": kind, "environment": "production",
                                       "partyId": party})
    for relay in RELAYS:
        registry("register_endpoint", {"endpointId": relay, "endpointType": "application", "environment": "production",
                                       "partyId": "platform-team", "transit": True})
    for endpoint, direction, counterparty in ((GATEWAY, "outbound", {"name": "Acme Bank", "type": "bank"}),
                                              (LANDING, "inbound", {"name": "Vendor Ltd", "type": "vendor"})):
        registry("register_endpoint", {"endpointId": endpoint, "endpointType": "boundary", "environment": "production",
                                       "partyId": "platform-team", "direction": direction,
                                       "counterparty": counterparty})
    for namespace, name, endpoint in ((CRM_DB, "crm.public.*", CRM), (WAREHOUSE, "billing.*", BILLING),
                                      (WAREHOUSE, "marketing.*", MARKETING), (WAREHOUSE, "vendor.*", LANDING),
                                      (WAREHOUSE, "middle", RELAYS[0]), (WAREHOUSE, "loose", RELAYS[0]),
                                      (WAREHOUSE, "final.*", STORE), (WAREHOUSE, "archive.*", ARCHIVE)):
        registry("register_mapping", {"entityKind": "dataset", "namespace": namespace, "name": name,
                                      "endpointId": endpoint})
    jobs = {"billing": BILLING, "marketing": MARKETING, "export-acme": GATEWAY, "relay-a": RELAYS[0],
            "relay-b": RELAYS[1]}
    for job, endpoint in jobs.items():
        registry("register_mapping", {"entityKind": "job", "namespace": JOBS, "name": job, "endpointId": endpoint})
    registry("register_source", {"sourceId": SOURCE, "environment": "production",
                                 "jobScopes": [{"namespace": JOBS, "name": job} for job in jobs]})
    case = json.loads((CONFORMANCE / "contract-adoption.case.json").read_text())
    document = next(step["payload"]["data"] for step in case["steps"]
                    if step["op"] == "registry" and step["payload"]["kind"] == "register_contract")
    email = "      - name: email\n        logicalType: string\n        physicalType: text\n        required: true\n" \
            "        classification: restricted\n"
    retyped = "        physicalType: bigint\n"
    require(email in document["document"] and document["document"].count(retyped) == 1,
            "the adoption case's contract lists email and customer_id as expected")
    # Version 2.2.0 drops email and retypes customer_id, as AC-34 asks.
    later = document["document"].replace("version: 2.1.0", "version: 2.2.0").replace(email, "").replace(
        retyped, "        physicalType: text\n")
    for version, text in (("2.1.0", document["document"]), ("2.2.0", later)):
        registry("register_contract", {**document, "providerId": CRM, "version": version, "document": text}, "crm-steward")
    selectors = [{"namespace": CRM_DB, "name": CUSTOMER_TABLE}]
    registry("propose_agreement", {"agreementId": "crm-billing", "revisionId": "v1", "providerId": CRM,
                                   "consumerId": BILLING, "purpose": "Invoicing", "validFrom": stamp(start),
                                   "selectors": selectors, "permittedAttributes": ["customer_id", "email"],
                                   "contractRefs": [{"type": CONTRACT[0], "id": CONTRACT[1], "version": "2.1.0"}]},
             "crm-steward")
    registry("activate_agreement", {"agreementId": "crm-billing", "revisionId": "v1", "effectiveAt": stamp(start)},
             "crm-steward")
    registry("propose_agreement", {"agreementId": "crm-marketing", "revisionId": "v1", "providerId": CRM,
                                   "consumerId": MARKETING, "purpose": "Segmenting", "validFrom": stamp(start),
                                   "selectors": selectors}, "marketing-steward")

    producer = lambda event: post(LINEAGE, "producer", event)  # noqa: E731
    table = {"namespace": CRM_DB, "name": CUSTOMER_TABLE}
    producer(run("billing", now - timedelta(hours=2), [table], [lineage_output("billing.invoice", ["email"])]))
    producer(run("marketing", now - timedelta(minutes=90), [table], [lineage_output("marketing.segment", ["address.city"])]))
    producer(run("export-acme", now - timedelta(hours=1), [table]))
    # Correlated hand-offs through both relays confirm the analytics store. Lineage at the dataset level can't pair
    # the fields, so the archive is reached only by inference.
    producer(run("relay-a", now - timedelta(minutes=100), [table],
                 [lineage_output("middle", ["customer_id"], delivery="handoff")]))
    producer(run("relay-b", now - timedelta(minutes=95), [dataset(WAREHOUSE, "middle", delivery="handoff")],
                 [lineage_output("final.csv", ["out_customer_id"], (WAREHOUSE, "middle"), delivery="result")]))
    producer(run("relay-a", now - timedelta(minutes=80), [table],
                 [lineage_output("loose", ["customer_id"], delivery="spare", dataset_level=True)]))
    producer(run("relay-b", now - timedelta(minutes=75), [dataset(WAREHOUSE, "loose", delivery="spare")],
                 [lineage_output("archive.csv", ["out_customer_id"], (WAREHOUSE, "loose"), delivery="kept")]))
    harvested = harvest_dashboard(client, headers, registry, now, start)
    last = producer(run("billing", now - timedelta(minutes=30), [dataset(WAREHOUSE, "vendor.feed")]))
    deadline = time.monotonic() + 30
    body = {"reportEnd": stamp(now), "lookbackSeconds": 9 * 3600, "minCheckpoint": last["checkpoint"]}
    while (issued := post("/api/v1/reports", "issuer", body)).get("status") == "pending":
        require(time.monotonic() < deadline, "projection did not catch up")
        time.sleep(0.2)
    report = client.get(f"/api/v1/reports/{issued['reportId']}", headers=headers["reader"]).raise_for_status().json()
    primary = {(row["edge"]["consumerId"], row["edge"]["dataset"]["name"]): row["primary"] for row in report["rows"]}
    require(primary.get((GATEWAY, CUSTOMER_TABLE)) == "undeclared_flow", f"registers report {primary}")
    return {"report": issued["reportId"], "reportEnd": stamp(now),
            "dataset": {"providerId": CRM, "namespace": CRM_DB, "name": CUSTOMER_TABLE},
            "contract": {"providerId": CRM, "type": CONTRACT[0], "id": CONTRACT[1], "fromVersion": "2.1.0",
                         "toVersion": "2.2.0"},
            "agreement": "crm-billing", "billing": BILLING, "marketing": MARKETING, "gateway": GATEWAY,
            "relays": list(RELAYS), "analytics": STORE, "archive": ARCHIVE,
            "landing": LANDING, "feed": {"namespace": WAREHOUSE, "name": "vendor.feed"}, **harvested}


def harvest_dashboard(client, headers, registry, now, start):
    """Register a harvested scope over the CRM database, and a finance dashboard under an agreement for two columns
    that pins the contract's 2.1.0, then run the file harvester once over the last two whole hours of an access log.
    The dashboard reads the permitted customer_id and address.city in the first hour, and email, which isn't
    permitted, in the second. Returns what the browser tests open."""
    registry("register_endpoint", {"endpointId": DASHBOARD, "endpointType": "report", "environment": "production",
                                   "partyId": "finance-team"})
    registry("register_mapping", {"entityKind": "job", "namespace": HARVEST_JOBS, "name": "tag:finance-dashboard",
                                  "endpointId": DASHBOARD})
    registry("register_source", {"sourceId": "crm-harvest", "environment": "production",
                                 "jobScopes": [{"namespace": HARVEST_JOBS, "name": "*"}],
                                 "inputSchemaShowsColumnsRead": True})
    registry("register_scope", {"scopeId": HARVEST_SCOPE, "sourceId": "crm-harvest", "endpointId": CRM,
                                "direction": "outbound", "dataset": {"namespace": CRM_DB, "name": "crm.public.*"},
                                "allCounterparties": True, "effectiveFrom": stamp(start), "heartbeatSeconds": 86400,
                                "coverageLevel": "harvested"})
    registry("propose_agreement", {"agreementId": "crm-dashboard", "revisionId": "v1", "providerId": CRM,
                                   "consumerId": DASHBOARD, "purpose": "Finance reporting", "validFrom": stamp(start),
                                   "selectors": [{"namespace": CRM_DB, "name": CUSTOMER_TABLE}],
                                   "permittedAttributes": ["customer_id", "address.city"], "cadenceSeconds": 3600,
                                   "cadenceTolerance": 0,
                                   "contractRefs": [{"type": CONTRACT[0], "id": CONTRACT[1], "version": "2.1.0"}]},
             "crm-steward")
    registry("activate_agreement", {"agreementId": "crm-dashboard", "revisionId": "v1", "effectiveAt": stamp(start)},
             "crm-steward")
    final = now.replace(minute=0, second=0) - timedelta(hours=1)
    first = final - timedelta(hours=2)
    reads = [(first + timedelta(minutes=5), ["customer_id", "address.city"]), (first + timedelta(minutes=35), ["customer_id"]),
             (first + timedelta(minutes=65), ["customer_id", "email"])]
    with TemporaryDirectory(prefix="glineage-harvest-") as folder:
        log = Path(folder) / "access.jsonl"
        lines = [{"queryId": f"q{index}", "at": stamp(at), "tag": "finance-dashboard", "user": "LOOKER_SVC",
                  "objects": [{"namespace": CRM_DB, "name": CUSTOMER_TABLE, "columns": columns}]}
                 for index, (at, columns) in enumerate(reads, 1)]
        log.write_text("".join(json.dumps(line) + "\n" for line in [*lines, {"finalThrough": stamp(final)}]))
        config = Config.from_document({"kind": "file", "scopeId": HARVEST_SCOPE, "namespace": HARVEST_JOBS,
                                       "start": stamp(first), "state": "state.json", "marginSeconds": 0,
                                       "platform": {"path": "access.jsonl"}}, base=Path(folder))

        def call(method, path, raw=None):
            response = client.request(method, path, content=raw,
                                      headers={**headers["harvester"], "Content-Type": "application/json"})
            return response.status_code, response.json()
        state = Harvester(config, FilePlatform(config.platform, config.base), call).poll()
    require(state.cursor == final and not state.gaps, f"the harvester stopped at {state.cursor} with {state.gaps}")
    return {"dashboard": DASHBOARD, "harvestScope": HARVEST_SCOPE, "harvestedThrough": stamp(final),
            "harvestedFrom": stamp(first)}


class _Receiver:
    """A webhook target on loopback, which answers each delivery with the next scripted status."""

    def __init__(self, answers):
        self.answers, self.received = list(answers), []
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                receiver.received.append(({key.lower(): value for key, value in self.headers.items()}, body))
                self.send_response(receiver.answers.pop(0) if receiver.answers else 204)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *arguments):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/glineage"
        Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def signed(secret, headers, body):
    """Whether a webhook's signature verifies, as Standard Webhooks 1.0.0 specifies it: written here from the
    specification, not taken from the service's code."""
    key = b64decode(secret.removeprefix("whsec_"))
    content = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.{body.decode('utf-8')}".encode("utf-8")
    expected = b64encode(hmac.new(key, content, sha256).digest()).decode("ascii")
    return any(hmac.compare_digest(expected, item.split(",", 1)[1])
               for item in headers["webhook-signature"].split(" ") if item.startswith("v1,"))


def seed_policies(dsn, auth_file, headers):
    """Seed M15's policies and schedules into a schema, in process, before its service starts.

    A schedule runs only after its registration, so a service on the real clock would run a schedule seeded now an
    interval later. So the seed runs the service's app in process, on a clock it sets, as the Python tests do. It
    replays the policy case at the case's times, with the example policy and an hourly schedule:

    - The 11:00 run issues a report that passes, and its webhook is delivered.
    - The scheduler doesn't run at 12:05, so the 12:00 run is missed. An issuer issues that hour's report by hand, and it
      fails, for an undeclared outbound flow of personal data.
    - The 13:00 run is issued late, at 13:20. Its report fails, because no monitor covers the orders it reads. The
      receiver refuses the first attempt and accepts the second.
    - Each run also notifies a target the configuration lacks, which fails.

    The hourly schedule is then closed, and a weekly one starts long after any test, so the service's own scheduler and
    sender have nothing to do while the tests read.
    """
    case = json.loads((CONFORMANCE / "policy-checks.case.json").read_text(encoding="utf-8"))
    policy = json.loads((ROOT / "examples" / "ci" / "policies" / "personal-data-outbound.json").read_text(encoding="utf-8"))
    clock = [datetime(2026, 11, 23, 8, 55, tzinfo=timezone.utc)]

    def at(text):
        clock[0] = datetime.fromisoformat(f"2026-11-23T{text}:00+00:00")

    store = Store(dsn, clock=lambda: clock[0])
    auth = Authenticator(AuthConfig.model_validate_json(Path(auth_file).read_bytes()))
    receiver = _Receiver([204, 503, 204])
    with TemporaryDirectory(prefix="glineage-webhooks-") as folder:
        secret = Path(folder, "governance.secret")
        secret.write_text("whsec_" + b64encode(os.urandom(32)).decode("ascii"), encoding="ascii")
        targets_file = Path(folder, "webhooks.json")
        targets_file.write_text(json.dumps({"targets": [
            {"name": "governance", "url": receiver.url, "secretFile": str(secret)}]}), encoding="utf-8")
        targets = load_targets(targets_file)
        runner = Runner(store, "production", worker="interface-seed", queue=queue(targets, store.clock))
        sender = Sender(store, targets, timeout=5, jitter=lambda: 1)
        app = create_app(dsn, auth, run_projector=False, clock=lambda: clock[0])
        try:
            with TestClient(app) as client:
                def post(path, actor, body, expected=None):
                    response = client.post(path, headers=headers[actor], json=body)
                    require(expected is None or response.status_code == expected,
                            f"policies: {path} gave {response.status_code} {response.text[:300]}")
                    return response.json()

                def command(kind, data):
                    return post("/api/v1/registry/commands", "governance",
                                {"version": 1, "commandId": str(uuid4()), "kind": kind, "data": data}, 201)

                def advance():
                    while project_batch(store, 64):
                        pass

                steps = case["steps"]

                def replay(until, issue_at=None):
                    issued = None
                    while steps and steps[0]["at"] <= f"2026-11-23T{until}:00Z":
                        step = steps.pop(0)
                        clock[0] = datetime.fromisoformat(step["at"])
                        if step["op"] == "issue":
                            if step["at"][11:16] != issue_at:
                                continue
                            advance()
                        body = post(POLICY_CASE_PATHS[step["op"]], step["actor"], step["payload"], step["expect"]["status"])
                        issued = body.get("reportId", issued)
                    at(until)
                    advance()
                    return issued

                command("register_policy", policy)
                command("register_schedule", {
                    "scheduleId": "hourly", "revision": 1, "environment": "production", "lookbackSeconds": 3600,
                    "startsAt": "2026-11-23T11:00:00Z", "intervalSeconds": 3600, "settleSeconds": 300,
                    "policies": [policy["policyId"]], "notify": ["governance", "security"]})
                command("register_schedule", {
                    "scheduleId": "weekly", "revision": 1, "environment": "production", "lookbackSeconds": 604800,
                    "startsAt": "2099-01-05T06:00:00Z", "intervalSeconds": 604800, "settleSeconds": 900,
                    "policies": [policy["policyId"]], "notify": ["governance"]})
                replay("11:05")
                require(runner.run_due() == 1 and sender.deliver_due() == 1, "policies: the 11:00 run")
                by_hand = replay("12:05", issue_at="12:05")
                replay("13:20")
                require(runner.run_due() == 1 and sender.deliver_due() == 1, "policies: the 13:00 run")
                at("13:20")
                clock[0] += timedelta(seconds=5)
                require(sender.deliver_due() == 1, "policies: the retried delivery")
                at("13:30")
                command("close_schedule", {"scheduleId": "hourly", "reason": "Replaced by a daily schedule"})
                runs = client.get("/api/v1/schedules/hourly/runs", headers=headers["reader"]).raise_for_status().json()
        finally:
            receiver.close()
        key = secret.read_text(encoding="ascii")
    reports = {run["runAt"][11:16]: run.get("reportId") for run in runs["items"]}
    require(set(reports) == {"11:00", "12:00", "13:00"} and reports["12:00"] is None and len(receiver.received) == 3,
            f"policies: runs {reports}")
    received = [{"deliveryId": headers["webhook-id"], "runAt": json.loads(body)["data"]["runAt"],
                 "signed": signed(key, headers, body)} for headers, body in receiver.received]
    return {"policy": policy["policyId"], "schedule": "hourly", "later": "weekly", "passing": reports["11:00"],
            "scheduled": reports["13:00"], "byHand": by_hand, "received": received, "preview": {
                "reportEnd": "2026-11-23T12:00:00Z", "environment": "production", "lookbackSeconds": "3600"}}
