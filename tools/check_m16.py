"""Verify M16's harvesters and application summaries end to end: AC-38, AC-39 and AC-33's harvested consumer.

The check covers what docs/m16-harvesters-plan.md describes for its last step:

1. AC-38 with the file harvester. `glineage harvest run --once` reads an access log of the last few hours, in which a
   dashboard reads two permitted columns of the customer table, then one that isn't. The dashboard appears as a
   consumer with its columns, its edge's coverage is harvested, and the attribute check finds the column out of
   scope. Reading the window again changes nothing. A preview as at a time after the stopped harvester's heartbeat
   lapses shows the edge silent, never dormant.
2. AC-38 with the Snowflake harvester, on the recorded rows of its access-history query in
   conformance/snowflake-access-history.json, moved to the hours before Snowflake's latency.
3. AC-39. An application reads a dataset 10,000 times through the SDK's ReadSummary and AsyncSender, over HTTP. The
   service holds one observation with the count, and one delivery.
4. AC-33's harvested consumer in the browser, the CLI and the export, on the registers' service, with M16's report and
   operations screens.
5. Every API exchange the interface made matches the OpenAPI contract.

Each of the first three scenes runs on a service of its own. The fourth runs on the services tools/interface_tests.py
starts. It runs against the installed package, or against an image when GLINEAGE_TEST_IMAGE names one, as CI does with
the quickstart image. The interface must be built into the package or the image.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx

from check_m1 import CONFORMANCE, build_auth_file, running_service, test_schema
from check_m4 import require
from glineage.harvest import Config, Harvester
from glineage.harvest.snowflake import QUERY, SnowflakePlatform
from glineage.sdk import AsyncSender, ReadSummary
from interface_tests import check_exchanges, playwright, prepared, require_built


DATASETS, JOBS = "snowflake://acme-analytics", "harvest://acme-analytics"
WAREHOUSE, DASHBOARD, PRICING = "store://warehouse", "report://finance-dashboard", "app://pricing-api"
CUSTOMER, ORDERS = "CRM.PUBLIC.CUSTOMER", "CRM.PUBLIC.ORDERS"
SOURCE, SCOPE = "warehouse-harvest", "warehouse-reads"
PRODUCER = "https://glineage.example/check-m16"
# Longer than the Snowflake harvester's minimum of 16,200 s, its latency, margin, period and poll together.
HEARTBEAT = 18000
# The warehouse's contract for its customer table, which the dashboard's agreement pins.
CONTRACT = """apiVersion: v3.2.0
kind: DataContract
id: warehouse-customer
version: 1.0.0
status: active
name: Warehouse customers
schema:
  - name: customers
    physicalName: CUSTOMER
    physicalType: table
    properties:
      - name: ID
        logicalType: integer
      - name: SEGMENT
        logicalType: string
      - name: EMAIL
        logicalType: string
"""
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["warehouse-team"]},
    "issuer": {"permissions": ["graph:read", "report:issue"]},
    "harvester": {"permissions": ["ingest:write", "coverage:write"], "sourceId": SOURCE},
    "pricing": {"permissions": ["ingest:write"], "sourceId": "pricing-app"},
}
SPECS = (["registers.spec.ts", "--grep", "harvested"], ["harvest.spec.ts"])


def stamp(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class Service:
    """A running service with its principals' headers, and the calls the scenes make."""

    def __init__(self, client, headers, auth_file):
        self.client, self.headers, self.auth_file = client, headers, auth_file
        self.commands = 0

    def post(self, path, principal, body):
        response = self.client.post(path, headers=self.headers[principal], json=body)
        require(response.status_code < 300, f"{path} returned {response.status_code}: {response.text[:300]}")
        return response.json()

    def get(self, path, principal="reader", **params):
        return self.client.get(path, headers=self.headers[principal], params=params).raise_for_status().json()

    def registry(self, kind, data, principal="operator"):
        self.commands += 1
        return self.post("/api/v1/registry/commands", principal,
                         {"version": 1, "kind": kind, "commandId": f"check-m16-{self.commands}", "data": data})

    def call(self, principal):
        """The `call` a harvester takes, over HTTP as the principal."""
        def call(method, path, raw=None):
            response = self.client.request(method, path, content=raw, headers={
                **self.headers[principal], "Content-Type": "application/json"})
            return response.status_code, response.json()
        return call

    def preview(self, at, lookback):
        """A preview through `at`, once projection has caught up with the ledger's head."""
        checkpoint = self.get("/api/v1/operator/status", "watcher")["ledgerCheckpoint"]
        deadline = time.monotonic() + 30
        while (body := self.post("/api/v1/reports/preview", "reader", {
                "reportEnd": stamp(at), "lookbackSeconds": lookback, "minCheckpoint": checkpoint})).get("status") == "pending":
            require(time.monotonic() < deadline, "projection did not catch up")
            time.sleep(0.2)
        return body

    def observations(self, consumer):
        items, cursor = [], None
        while True:
            page = self.get("/api/v1/observations", **({"cursor": cursor} if cursor else {}))
            items += [item for item in page["items"] if item["edge"]["consumerId"] == consumer]
            if not (cursor := page.get("nextCursor")):
                return items


def configure(service, start):
    """The warehouse and its customer table's contract, the dashboard under an agreement for ID and SEGMENT hourly
    that pins the contract, and the harvester's source and scope."""
    for endpoint, kind, party in ((WAREHOUSE, "data_store", "warehouse-team"), (DASHBOARD, "report", "finance-team"),
                                  (PRICING, "application", "pricing-team")):
        service.registry("register_endpoint", {"endpointId": endpoint, "endpointType": kind, "environment": "production",
                                               "partyId": party})
    service.registry("register_mapping", {"entityKind": "dataset", "namespace": DATASETS, "name": "*",
                                          "endpointId": WAREHOUSE})
    service.registry("register_mapping", {"entityKind": "job", "namespace": JOBS, "name": "tag:finance-dashboard",
                                          "endpointId": DASHBOARD})
    service.registry("register_mapping", {"entityKind": "job", "namespace": "pricing", "name": "pricing-api",
                                          "endpointId": PRICING})
    service.registry("register_source", {"sourceId": SOURCE, "environment": "production",
                                         "jobScopes": [{"namespace": JOBS, "name": "*"}],
                                         "inputSchemaShowsColumnsRead": True})
    service.registry("register_source", {"sourceId": "pricing-app", "environment": "production",
                                         "jobScopes": [{"namespace": "pricing", "name": "*"}]})
    service.registry("register_scope", {"scopeId": SCOPE, "sourceId": SOURCE, "endpointId": WAREHOUSE,
                                        "direction": "outbound", "dataset": {"namespace": DATASETS, "name": "*"},
                                        "allCounterparties": True, "effectiveFrom": stamp(start),
                                        "heartbeatSeconds": HEARTBEAT, "coverageLevel": "harvested"})
    service.registry("register_contract", {"providerId": WAREHOUSE, "type": "ODCS", "id": "warehouse-customer",
                                           "version": "1.0.0", "mediaType": "application/yaml", "document": CONTRACT},
                     "provider")
    service.registry("propose_agreement", {
        "agreementId": "dashboard-reads", "revisionId": "v1", "providerId": WAREHOUSE, "consumerId": DASHBOARD,
        "purpose": "Finance reporting", "selectors": [{"namespace": DATASETS, "name": CUSTOMER}],
        "validFrom": stamp(start), "cadenceSeconds": 3600, "cadenceTolerance": 0,
        "permittedAttributes": ["ID", "SEGMENT"],
        "contractRefs": [{"type": "ODCS", "id": "warehouse-customer", "version": "1.0.0", "datasets": [
            {"contractDataset": "customers", "namespace": DATASETS, "name": CUSTOMER}]}]}, "provider")
    service.registry("activate_agreement", {"agreementId": "dashboard-reads", "revisionId": "v1",
                                            "effectiveAt": stamp(start)}, "provider")


def dashboard_rows(report):
    return {row["edge"]["dataset"]["name"]: row for row in report["rows"] if row["edge"]["consumerId"] == DASHBOARD}


def expect_dashboard(service, report, where):
    """AC-38's outcome: the dashboard's governed edge is harvested, with the columns it read, and EMAIL out of scope."""
    rows = dashboard_rows(report)
    require(CUSTOMER in rows and ORDERS in rows, f"{where}: the dashboard's edges are {sorted(rows)}")
    governed = rows[CUSTOMER]
    require(governed["coverage"]["level"] == "harvested" and governed["coverage"].get("scopeId") == SCOPE,
            f"{where}: the governed edge's coverage is {governed['coverage']}")
    require(governed["primary"] == "out_of_scope_attributes", f"{where}: the governed edge's finding is "
                                                              f"{governed['primary']}")
    require(rows[ORDERS]["primary"] == "undeclared_flow", f"{where}: orders gave {rows[ORDERS]['primary']}")
    columns = sorted({field["name"] for item in service.observations(DASHBOARD)
                      if item["edge"]["dataset"]["name"] == CUSTOMER
                      for form in item.get("deliveredForms", []) for field in form["schema"]["fields"]})
    require(columns == ["EMAIL", "ID", "SEGMENT"], f"{where}: the dashboard read {columns}")
    counts = [item.get("readCount") for item in governed["observations"]]
    print(f"   The dashboard reads {CUSTOMER} under its agreement, with coverage harvested by {SCOPE}. It read "
          f"{', '.join(columns)}, so EMAIL is out of scope. Its hours count {counts} reads, and {ORDERS} is an "
          "undeclared flow.", flush=True)


def cli(service, folder, *arguments):
    executable = Path(sys.executable).with_name("glineage")
    result = subprocess.run([str(executable), "--url", str(service.client.base_url).rstrip("/"), "--auth-file",
                             str(service.auth_file), "--principal", "harvester", *arguments],
                            capture_output=True, text=True, timeout=120, cwd=folder)
    require(result.returncode == 0, f"glineage {' '.join(arguments)} failed: {result.stdout}{result.stderr}")
    return result.stdout


def file_harvester(dsn, folder):
    """AC-38 with the file harvester, through the CLI."""
    with test_schema(dsn) as schema:
        auth = folder / "file-auth.json"
        headers = build_auth_file(auth, {**PRINCIPALS, "watcher": {"permissions": ["operator:read"]}})
        with running_service(schema, auth, folder / "file-service.log") as (client, _):
            service = Service(client, headers, auth)
            now = datetime.now(timezone.utc).replace(microsecond=0)
            final = now.replace(minute=0, second=0) - timedelta(hours=1)
            first = final - timedelta(hours=2)
            configure(service, first - timedelta(hours=1))
            # The conformance log's four reads, moved from 08:00 on its day to the first harvested hour.
            recorded = [json.loads(line) for line in (CONFORMANCE / "harvest-access.jsonl").read_text().splitlines()]
            shift = first - datetime(2026, 11, 23, 8, tzinfo=timezone.utc)
            lines = []
            for line in recorded:
                if "at" in line:
                    lines.append({**line, "at": stamp(datetime.fromisoformat(line["at"].replace("Z", "+00:00")) + shift)})
            lines.append({"finalThrough": stamp(final)})
            (folder / "access.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
            config = folder / "file-harvester.json"
            config.write_text(json.dumps({"kind": "file", "scopeId": SCOPE, "namespace": JOBS, "start": stamp(first),
                                          "state": "file-state.json", "marginSeconds": 0,
                                          "platform": {"path": "access.jsonl"}}))
            output = cli(service, folder, "harvest", "run", "--config", str(config), "--once")
            print(f"   glineage harvest run --once: {output.strip().splitlines()[-1].split('  ', 1)[-1]}", flush=True)
            report = service.preview(now, 4 * 3600)
            expect_dashboard(service, report, "the file harvester")
            before = (service.observations(DASHBOARD), dashboard_rows(report))

            # Reading the window again, without the state file, sends the same events and gets their first receipts.
            (folder / "file-state.json").unlink()
            cli(service, folder, "harvest", "run", "--config", str(config), "--once")
            again = service.preview(now, 4 * 3600)
            require((service.observations(DASHBOARD), dashboard_rows(again)) == before,
                    "reading the same window again changed the observations or the report")
            print("   Reading the same window again, with the state file gone, changed nothing.", flush=True)

            # The harvester has stopped. A provisional preview as at a time after its heartbeat lapses shows the edge
            # silent, and its agreement not dormant.
            later = now + timedelta(seconds=HEARTBEAT + 600)
            preview = service.preview(later, 8 * 3600)
            stopped = dashboard_rows(preview)[CUSTOMER]
            require(preview.get("provisional") and stopped["coverage"]["level"] == "silent"
                    and stopped["primary"] != "dormant_agreement",
                    f"a stopped harvester gave {stopped['coverage']['level']} and {stopped['primary']}")
            print(f"   As at {stamp(later)}, after the stopped harvester's heartbeat of {HEARTBEAT:,} s lapses, a "
                  f"provisional preview shows the edge silent, and its finding is "
                  f"{stopped['primary'].replace('_', ' ')}, not a dormant agreement.", flush=True)


class Recorded:
    """The Snowflake driver's connection, answering the harvester's query with the recorded rows, moved in time."""

    def __init__(self, rows):
        self.rows = rows

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        require(sql == QUERY, "the Snowflake harvester ran a query other than its access-history query")
        start, end = (datetime.fromisoformat(params[key]) for key in ("start", "end"))
        self.result = [row for row in self.rows if start <= row[1] < end]

    def fetchall(self):
        return self.result

    def close(self):
        pass


def snowflake_harvester(dsn, folder):
    """AC-38 with the Snowflake harvester, on recorded access history."""
    with test_schema(dsn) as schema:
        auth = folder / "snowflake-auth.json"
        headers = build_auth_file(auth, {**PRINCIPALS, "watcher": {"permissions": ["operator:read"]}})
        with running_service(schema, auth, folder / "snowflake-service.log") as (client, _):
            service = Service(client, headers, auth)
            now = datetime.now(timezone.utc).replace(microsecond=0)
            # Snowflake's access history is final three hours behind the present.
            final = (now - timedelta(hours=3)).replace(minute=0, second=0)
            first = final - timedelta(hours=2)
            configure(service, first - timedelta(hours=1))
            recorded = json.loads((CONFORMANCE / "snowflake-access-history.json").read_text())
            shift = first - datetime(2026, 11, 23, 8, tzinfo=timezone.utc)
            rows = [(row[0], datetime.fromisoformat(row[1]) + shift, *row[2:]) for row in recorded["rows"]]
            settings = {"account": "ACME-ANALYTICS", "user": "GLINEAGE_HARVESTER", "role": "GLINEAGE_HARVESTER",
                        "warehouse": "GLINEAGE_XS", "privateKeyFile": "unused.p8", "queryTagKey": "node"}
            config = Config.from_document({"kind": "snowflake", "scopeId": SCOPE, "namespace": JOBS,
                                           "start": stamp(first), "state": "snowflake-state.json", "marginSeconds": 0,
                                           "platform": settings}, base=folder)
            platform = SnowflakePlatform(settings, folder, connect=lambda: Recorded(rows))
            state = Harvester(config, platform, service.call("harvester")).poll()
            require(state.cursor == final and not state.gaps, f"the harvest stopped at {state.cursor}, {state.gaps}")
            print(f"   The harvester read {len(recorded['rows'])} recorded rows, two hours final {now - final} before "
                  f"the present, and checkpointed through {stamp(final)}.", flush=True)
            report = service.preview(now, 6 * 3600)
            expect_dashboard(service, report, "the Snowflake harvester")


def application_summary(dsn, folder):
    """AC-39: 10,000 reads in an hour through ReadSummary and AsyncSender, over HTTP."""
    with test_schema(dsn) as schema:
        auth = folder / "summary-auth.json"
        headers = build_auth_file(auth, {**PRINCIPALS, "watcher": {"permissions": ["operator:read"]}})
        with running_service(schema, auth, folder / "summary-service.log") as (client, _):
            service = Service(client, headers, auth)
            configure(service, datetime.now(timezone.utc) - timedelta(hours=2))
            token = headers["pricing"]["Authorization"].removeprefix("Bearer ")
            with AsyncSender(str(client.base_url).rstrip("/"), token, request_timeout=5) as sender:
                reads = ReadSummary(sender, producer=PRODUCER, job={"namespace": "pricing", "name": "pricing-api"},
                                    background=False)

                def work(_):
                    for index in range(1000):
                        reads.read(DATASETS, CUSTOMER, columns=("ID", "SEGMENT") if index % 2 else ("ID",), rows=1)
                began = time.perf_counter()
                with ThreadPoolExecutor(max_workers=10) as workers:
                    list(workers.map(work, range(10)))
                took = time.perf_counter() - began
                reads.close()
                require(sender.flush(timeout=30), "the summary wasn't delivered within 30 s")
            require((reads.sent, reads.delivered, reads.dropped) == (1, 1, 0),
                    f"sent {reads.sent}, delivered {reads.delivered}, dropped {reads.dropped}: {dict(reads.failures)}")
            deadline = time.monotonic() + 30
            while not (observations := service.observations(PRICING)):
                require(time.monotonic() < deadline, "projection did not show the summary")
                time.sleep(0.2)
            observation, = observations
            # A read's rows are its period's volume, measured over the summary's interval.
            volume = observation.get("volumeMeasurement", {})
            require(observation["readCount"] == 10_000 and volume.get("basis") == "interval"
                    and volume.get("quantities") == {"rows": 10_000},
                    f"the observation counts {observation.get('readCount')} reads and measures {volume}")
            register = service.get("/api/v1/consumers", namespace=DATASETS, name=CUSTOMER)
            row, = [item for item in register["items"] if item["edge"]["consumerId"] == PRICING]
            require(row["movement"]["observations"] == 1 and row["movement"]["cadence"]["deliveries"] == 1,
                    f"the register's movement is {row['movement']}")
            period = observation["reportedPeriods"][0]
            print(f"   Ten threads read {CUSTOMER} 10,000 times in {took * 1000:.0f} ms. The service holds one "
                  f"observation, 10,000 reads of 10,000 rows between {period['start']} and {period['end']}, and the "
                  "consumer register counts one delivery.", flush=True)


def harvested_consumer(env):
    """AC-33's harvested consumer: the CLI's register row and export equal the API's."""
    registers = json.loads(env["GLINEAGE_REGISTERS"])
    dataset, at = registers["dataset"], registers["reportEnd"]
    auth = json.loads(Path(env["GLINEAGE_REGISTERS_AUTH"]).read_text())
    token = next(token for token, name in auth["tokens"].items() if name == "reviewer")
    params = {"namespace": dataset["namespace"], "name": dataset["name"], "at": at}
    with httpx.Client(base_url=env["GLINEAGE_REGISTERS_UI"], headers={"Authorization": f"Bearer {token}"},
                      timeout=30) as api:
        register = api.get("/api/v1/consumers", params=params).raise_for_status().json()
        exported = api.get("/api/v1/exports/consumers", params={**params, "format": "csv"}).raise_for_status().content
    executable = str(Path(sys.executable).with_name("glineage"))
    base = [executable, "--url", env["GLINEAGE_REGISTERS_UI"], "--auth-file", env["GLINEAGE_REGISTERS_AUTH"],
            "--principal", "reviewer"]
    shown = subprocess.run([*base, "--json", "consumers", "--namespace", dataset["namespace"], "--name",
                            dataset["name"], "--at", at], capture_output=True, text=True, timeout=60)
    require(shown.returncode == 0, f"glineage consumers failed: {shown.stderr}")
    mine = [item for item in json.loads(shown.stdout)["items"] if item["edge"]["consumerId"] == registers["dashboard"]]
    theirs = [item for item in register["items"] if item["edge"]["consumerId"] == registers["dashboard"]]
    require(mine == theirs and theirs and theirs[0]["coverage"]["level"] == "harvested",
            "the CLI's row for the harvested dashboard differs from the API's, or isn't harvested")
    with TemporaryDirectory(prefix="glineage-m16-export-") as folder:
        target = Path(folder) / "consumers.csv"
        saved = subprocess.run([*base, "consumers", "--namespace", dataset["namespace"], "--name", dataset["name"],
                                "--at", at, "--export", "csv", "--output", str(target)],
                               capture_output=True, text=True, timeout=60)
        require(saved.returncode == 0 and target.read_bytes() == exported,
                f"the CLI's export differs from the API's: {saved.stderr}")
    row = theirs[0]
    print(f"   The CLI and the API give the same row for {registers['dashboard']}: harvested, reading "
          f"{', '.join(item['name'] for item in row['attributes']['read'])}, and the same CSV export.", flush=True)


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    require_built()
    failed = []
    with TemporaryDirectory(prefix="glineage-m16-") as folder:
        folder = Path(folder)
        scene("1. AC-38: the file harvester finds a dashboard in an access log, a re-read changes nothing, and a stop "
              "leaves the edge silent")
        file_harvester(dsn, folder)
        scene("2. AC-38: the Snowflake harvester, on recorded access history")
        snowflake_harvester(dsn, folder)
        scene("3. AC-39: an application's 10,000 reads in an hour, through the SDK")
        application_summary(dsn, folder)
        with prepared(dsn) as env:
            scene("4. AC-33: the harvested consumer in the browser, the CLI and the export, and M16's report and "
                  "operations screens")
            for arguments in SPECS:
                if playwright(env, arguments) != 0:
                    failed.append(f"4. {' '.join(arguments)}")
            harvested_consumer(env)
            scene("5. Every API exchange the interface made matches the OpenAPI contract")
            if not check_exchanges(env):
                failed.append("5. The API exchanges")
    require(not failed, "These scenes failed: " + "; ".join(failed))
    print("\nM16 harvesters check passed. The temporary services, identity provider, credentials and schemas were "
          "removed.", flush=True)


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
