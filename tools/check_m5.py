"""Qualify a disposable Compose installation through its packaged service and CLI."""

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from check_m1 import _container_service, await_value
from check_m2 import cli, command_file
from check_marquez import event_key
from glineage.contract_adapters import contract_formats
from glineage.contracts import COMPATIBLE_FACET_SCHEMA_URL, FACET_VERSIONS, OPENLINEAGE_SCHEMA, validate_run_event
from glineage.quickstart import AIRFLOW_SOURCE, BILLING, CRM, JOB, SOURCE, WAREHOUSE
from glineage.sdk import AsyncSender, agreement_facet, endpoint_facet, run_event, share_facet


ROOT = Path(__file__).resolve().parents[1]
AUTH_PATH = "/var/lib/glineage/auth.json"
JOB_NS = "glineage-m0-airflow"
JOB_NAME = "glineage_m0.read_customers"
DATA_NS = "postgresql://warehouse"
CUSTOMER = "crm.public.customer"
EXPORT = "release.enriched.customer"
INPUT_ENDPOINT = "store://release-crm"
JOB_ENDPOINT = "app://release-billing"
OUTPUT_ENDPOINT = "store://release-export"
EMITTER = "https://glineage.example/qualification"
CONTRACT = ROOT / "conformance" / "contracts" / "odcs" / "customer-contract.odcs.yaml"
PARSED_CONTRACT = ROOT / "conformance" / "contracts" / "odcs" / "customer-contract.parsed.json"
LINEAGE = "/api/v1/lineage"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class Project:
    def __init__(self, name, port):
        self.name = name
        self.base = f"http://127.0.0.1:{port}"
        self.command = ["docker", "compose", "-f", str(ROOT / "compose.quickstart.yaml"), "-p", name]

    def compose(self, *args, input=None, check=True, timeout=45):
        try:
            return subprocess.run([*self.command, *args], input=input, capture_output=True, check=check, timeout=timeout)
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f"Compose {args[0]} failed: {error.stderr.decode(errors='replace').strip()}") from error

    def auth(self):
        return self.compose("exec", "-T", "glineage", "cat", AUTH_PATH).stdout


def headers_by_role(data):
    return {role: {"Authorization": f"Bearer {token}"} for token, role in json.loads(data)["tokens"].items()}


def prime_airflow(run_cli, directory):
    for name, identity, kind in (("crm", INPUT_ENDPOINT, "data_store"), ("billing", JOB_ENDPOINT, "application"),
                                 ("export", OUTPUT_ENDPOINT, "data_store")):
        file = command_file(directory, "register_endpoint", {
            "endpointId": identity, "endpointType": kind, "environment": "production", "partyId": "release-fixture",
        }, f"m5-endpoint-{name}")
        run_cli("operator", "endpoint", "register", file)
    for kind, namespace, name, endpoint in (
        ("job", JOB_NS, JOB_NAME, JOB_ENDPOINT), ("dataset", DATA_NS, CUSTOMER, INPUT_ENDPOINT),
        ("dataset", DATA_NS, EXPORT, OUTPUT_ENDPOINT),
    ):
        file = command_file(directory, "register_mapping", {
            "entityKind": kind, "namespace": namespace, "name": name, "endpointId": endpoint,
        }, f"m5-mapping-{kind}-{name}")
        run_cli("operator", "endpoint", "map", file)
    file = command_file(directory, "register_source", {"sourceId": AIRFLOW_SOURCE, "environment": "production",
                                                     "jobScopes": [{"namespace": JOB_NS, "name": "*"}]}, "m5-airflow-source")
    run_cli("operator", "source", "register", file)


def variants(plain):
    enhanced = deepcopy(plain)
    run_id = str(uuid4())
    for update in enhanced:
        update["run"]["runId"] = run_id
    first = enhanced[0]
    definitions = {}
    for placement, target, fields in (
        ("job", first["job"], {"endpoint_id": JOB_ENDPOINT, "endpoint_type": "application"}),
        ("dataset", first["inputs"][0], {"endpoint_id": INPUT_ENDPOINT, "endpoint_type": "data_store"}),
    ):
        item = endpoint_facet(EMITTER, placement, environment="production", **fields)
        target.setdefault("facets", {})["glineage_endpoint"] = item
        definitions[item["_schemaURL"].rsplit("/", 1)[1]] = (["job", "facets", "glineage_endpoint"] if placement == "job" else
                                                             ["inputs", 0, "facets", "glineage_endpoint"])
    first["outputs"] = [{"namespace": DATA_NS, "name": EXPORT}]
    for direction in ("input", "output"):
        container = direction + "Facets"
        dataset = first[direction + "s"][0]
        prefix = [direction + "s", 0, container]
        activity = dataset.setdefault(container, {})
        activity["glineage_agreement"] = agreement_facet(EMITTER, direction, agreement_id="compatibility-claim", contract={
            "type": "ODCS", "id": "customer", "version": "2.1.0",
        })
        activity["glineage_share"] = share_facet(EMITTER, direction, purpose="invoicing", mechanism="batch-extract",
                                                delivery_id="m5-compatibility")
        for key in ("glineage_agreement", "glineage_share"):
            definitions[activity[key]["_schemaURL"].rsplit("/", 1)[1]] = [*prefix, key]
    return enhanced, definitions


def facet_at(event, path):
    current = event
    for part in path:
        current = current[part]
    return current


def compatibility(client, headers, marquee, plain):
    enriched, definitions = variants(plain)
    # The enriched events carry the facets the SDK writes, which need no field from a later schema.
    result = {"schema": {"openLineage": OPENLINEAGE_SCHEMA["$id"], "glineage": COMPATIBLE_FACET_SCHEMA_URL},
              "payloadSha256": {}, "httpStatus": {"glineage": {}, "marquez": {}}, "preserved": {}}
    glineage_copy = None
    for label, events in (("plain", plain), ("enriched", enriched)):
        bodies = []
        for event in events:
            validate_run_event(event)
            bodies.append(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        result["payloadSha256"][label] = [sha256(body).hexdigest() for body in bodies]
        statuses = result["httpStatus"]
        for key in statuses:
            statuses[key][label] = []
        for index, body in enumerate(bodies):
            reply = client.post(LINEAGE, content=body, headers={**headers["airflow"], "Content-Type": "application/json"})
            baseline = marquee.post(LINEAGE, content=body, headers={"Content-Type": "application/json"})
            require(reply.status_code == baseline.status_code == 201, "Both backends must accept each unchanged fixture")
            statuses["glineage"][label].append(reply.status_code)
            statuses["marquez"][label].append(baseline.status_code)
            if label == "enriched" and index == 0:
                glineage_copy = client.get(f"/api/v1/evidence/{reply.json()['receiptId']}",
                                           headers=headers["reader"]).raise_for_status().json()["normalized"]
    preserved = marquee.get("/api/v1/events/lineage", params={"limit": 100}).raise_for_status().json()["events"]
    by_event = {event_key(event): event for event in preserved}
    for event in [*plain, *enriched]:
        require(event_key(event) in by_event, "Marquez omitted an accepted fixture from the event history")
    marquee_copy = by_event[event_key(enriched[0])]
    for name, path in definitions.items():
        expected = facet_at(enriched[0], path)
        result["preserved"][name] = {"glineage": facet_at(glineage_copy, path) == expected,
                                     "marquez": facet_at(marquee_copy, path) == expected}
    require(len(result["preserved"]) == 6 and all(all(row.values()) for row in result["preserved"].values()),
            "Both backends must preserve all six supported facets")
    return result


def contracts(run_cli, directory):
    """Register the ODCS conformance contract through the packaged CLI and service, and record what parsed it."""
    text = CONTRACT.read_bytes().decode("utf-8")
    digest = "sha256:" + sha256(text.encode("utf-8")).hexdigest()
    command = directory / "contract-command.json"
    command.write_text(json.dumps({"version": 1, "commandId": "release-crm-customer-2.1.0", "kind": "register_contract",
                                   "data": {"providerId": CRM, "type": "ODCS", "id": "crm-customer", "version": "2.1.0",
                                            "digest": digest}}))
    registered = run_cli("steward", "contract", "register", str(command), "--document", str(CONTRACT))
    again = run_cli("steward", "contract", "register", str(command), "--document", str(CONTRACT))
    require(again == registered, "A repeated contract registration must return its original receipt")
    page = run_cli("reader", "contract", "show", "--type", "ODCS", "--min-checkpoint", str(registered["checkpoint"]))
    require(len(page["items"]) == 1, "The packaged service must list the registered contract")
    item = page["items"][0]
    require(item["parsed"] == json.loads(PARSED_CONTRACT.read_text(encoding="utf-8")),
            "The packaged ODCS adapter parsed the conformance contract differently")
    stored = run_cli("maintainer", "operator", "contract-document", "--provider", CRM, "--type", "ODCS",
                     "--id", "crm-customer", "--version", "2.1.0")
    require(stored["document"] == text and stored["digest"] == digest == item["digest"],
            "The packaged service must return the contract document exactly as registered")
    return {"formats": contract_formats(),
            "registered": {"type": "ODCS", "id": "crm-customer", "version": "2.1.0", "digest": digest,
                           "adapter": item["parsed"]["adapter"], "format": item["parsed"]["format"]}}


def _schema_bytes(client, path, relative_path):
    return client.get(path).raise_for_status().content == ROOT.joinpath(relative_path).read_bytes()


def downtime(project, token, run_cli, directory):
    now = datetime.now(timezone.utc)
    name = "crm.sdk-recovery"
    scope = f"sdk-outage-{uuid4().hex[:12]}"
    dataset = {"namespace": WAREHOUSE, "name": name}
    registered = command_file(directory, "register_scope", {
        "scopeId": scope, "sourceId": SOURCE, "endpointId": CRM, "direction": "outbound", "dataset": dataset,
        "counterpartyEndpointIds": [BILLING], "effectiveFrom": (now - timedelta(minutes=1)).isoformat(),
    }, f"m5-sender-{scope}")
    run_cli("operator", "coverage", "register", registered)
    event = run_event(EMITTER, event_type="COMPLETE", event_time=now.isoformat(), run_id=uuid4(), job=JOB,
                      inputs=[dataset])
    project.compose("stop", "glineage")
    try:
        with AsyncSender(project.base, token, max_attempts=2, retry_delay=0.05, request_timeout=0.3) as sender:
            failure = sender.submit(event).result(5)
        require(failure.failure_code == "transport_unavailable", "Sender did not expose the service outage")
    finally:
        project.compose("start", "glineage")
        with httpx.Client(base_url=project.base, trust_env=False, timeout=5) as probe:
            await_value(lambda: probe.get("/readyz").status_code == 200)
    with AsyncSender(project.base, token) as sender:
        first = sender.submit(event).result(8)
        retry = sender.submit(event).result(8)
    require(first.delivered and retry.receipt == first.receipt and retry.http_status == 200,
            "Sender recovery did not return a stable durable receipt")
    gap_file = directory / "sender-gap.json"
    gap_file.write_text(json.dumps({
        "commandId": f"m5-outage-gap-{scope}", "kind": "gap", "scopeId": scope,
        "interval": {"start": now.isoformat(), "end": datetime.now(timezone.utc).isoformat()},
        "reason": f"The controlled sender observed {failure.failure_code}",
    }), encoding="utf-8")
    gap = run_cli("monitor", "coverage", "gap", str(gap_file))
    recorded = run_cli("reader", "coverage", "show", gap["receiptId"])["normalized"]
    require(recorded["sourceId"] == SOURCE and "transport_unavailable" in recorded["reason"],
            "The monitor could not record the sender outage as evidence")
    return first.receipt, gap


def restore(project, image, auth_file, directory, run_cli, evidence_id, report):
    dump = project.compose("exec", "-T", "postgres", "pg_dump", "-U", "glineage", "-Fc", "--no-owner", "glineage").stdout
    require(dump.startswith(b"PGDMP"), "Expected a PostgreSQL custom format backup")
    database = f"glineage_restore_{uuid4().hex[:8]}"
    project.compose("exec", "-T", "postgres", "createdb", "-U", "glineage", database)
    try:
        project.compose("exec", "-T", "postgres", "pg_restore", "-U", "glineage", "--exit-on-error",
                        "--no-owner", "--dbname", database, input=dump)
        env = {"GLINEAGE_DSN": f"postgresql://glineage:glineage@postgres:5432/{database}",
               "GLINEAGE_AUTH_FILE": str(auth_file), "GLINEAGE_ENABLE_DEV_TOKENS": "1"}
        with _container_service(env, auth_file, directory / "restored.log", image, network=f"{project.name}_default") as (client, _):
            restored = partial(cli, client, auth_file)
            require(restored("reader", "report", "show", report["reportId"]) == report, "Restored issued report changed")
            original = run_cli("reader", "evidence", "show", evidence_id)
            require(restored("reader", "evidence", "show", evidence_id) == original, "Restored normalized evidence changed")
            original_page = run_cli("reader", "graph", "observations")
            require(restored("reader", "graph", "observations") == original_page, "Restored graph changed")
            require(restored("reader", "contract", "show") == run_cli("reader", "contract", "show"),
                    "Restored contracts changed")
            rebuilt = restored("maintainer", "operator", "rebuild")
            require(rebuilt["matchesActive"] and rebuilt["checkpoint"] == original_page["checkpoint"], "Restored replay changed the graph")
            require(client.get("/readyz").raise_for_status().json() == {"status": "ready"}, "Restored application did not start")
    finally:
        project.compose("exec", "-T", "postgres", "dropdb", "-U", "glineage", database)
    return {"format": "pg_dump custom", "backupBytes": len(dump), "restoredReport": report["reportId"], "matched": True}


def qualify(project, image, airflow, marquee_url, directory):
    require(httpx.URL(marquee_url).host in ("127.0.0.1", "localhost", "::1"), "Use a disposable local Marquez service")
    credentials = project.auth()
    auth_file = directory / "auth.json"
    auth_file.write_bytes(credentials)
    headers = headers_by_role(credentials)
    with httpx.Client(base_url=project.base, trust_env=False, timeout=15) as client, httpx.Client(
        base_url=marquee_url, trust_env=False, timeout=15,
    ) as marquee:
        run_cli = partial(cli, client, auth_file)
        require(client.get("/readyz").raise_for_status().json() == {"status": "ready"}, "Packaged readiness check failed")
        require(client.get("/api/v1/operator/status").status_code == 401, "Operational data requires a grant")
        require(client.get("/api/v1/operator/status", headers=headers["reader"]).status_code == 403, "Reader cannot see operational data")
        for version in FACET_VERSIONS:
            require(_schema_bytes(client, f"/spec/facets/{version}/GLineageFacets.json",
                                  f"src/glineage/schemas/GLineageFacets-{version}.json"), f"Served GLineage schema {version} differs")
        require(_schema_bytes(client, "/spec/2-0-2/OpenLineage.json",
                              "src/glineage/schemas/vendor/OpenLineage-2-0-2.json"), "Published OpenLineage schema differs")
        report_output = project.compose("exec", "-T", "glineage", "python", "-m", "glineage.quickstart", "demo").stdout.decode()
        identifier = re.search(r"Sample report ([0-9a-f-]+)", report_output).group(1)
        report = run_cli("reader", "report", "show", identifier)
        require({row["primary"] for row in report["rows"] if row["edge"]["dataset"]["namespace"] == WAREHOUSE}
                == {"governed_flow", "dormant_agreement", "unverified_agreement"}, "Quickstart sample findings changed")
        denied = project.compose("run", "--rm", "--no-deps", "--env", "GLINEAGE_ENABLE_DEV_TOKENS=0", "glineage",
                                 "python", "-c", "from glineage.api import from_env; from_env()", check=False)
        require(denied.returncode != 0 and b"Local development tokens require" in denied.stderr,
                "The runtime must explicitly enable development authentication")
        contract_evidence = contracts(run_cli, directory)
        print("Packaged ODCS adapter registered, parsed and returned the conformance contract.", flush=True)

        prime_airflow(run_cli, directory)
        script = str(ROOT / "tools/capture_airflow.py")
        env = {**os.environ, "GLINEAGE_LIVE_PRODUCER_TOKEN": headers["airflow"]["Authorization"].split(" ", 1)[1]}
        with (directory / "airflow-live.log").open("wb") as log:
            subprocess.run([airflow, script, "--emit-to", project.base], env=env, check=True, timeout=120,
                           stdout=log, stderr=subprocess.STDOUT)
        projected = run_cli("operator", "operator", "status")
        visible = run_cli("reader", "graph", "observations", "--min-checkpoint", str(projected["ledgerCheckpoint"]))["items"]
        require(any(row["edge"]["providerId"] == INPUT_ENDPOINT and row["edge"]["consumerId"] == JOB_ENDPOINT
                    and row["edge"]["dataset"]["name"] == CUSTOMER and len(row["receipts"]) == 2 for row in visible),
                "Live provider START and COMPLETE failed to produce the packaged graph")
        sample = directory / "airflow-run.json"
        with (directory / "airflow-capture.log").open("wb") as log:
            subprocess.run([airflow, script, str(sample)], check=True, timeout=120, stdout=log, stderr=subprocess.STDOUT)
        matrix = compatibility(client, headers, marquee, json.loads(sample.read_text()))
        version = projected["version"]
        print(f"Packaged GLineage {version} projected real Airflow events and matched all six Marquez facet placements.", flush=True)

        delivery, gap = downtime(project, headers["producer"]["Authorization"].split(" ", 1)[1], run_cli, directory)
        recovered = run_cli("reader", "graph", "observations", "--min-checkpoint", str(gap["checkpoint"]))["items"]
        require(any(delivery.receipt_id in row["receipts"] for row in recovered), "Recovered sender evidence did not project")
        require(run_cli("reader", "report", "show", identifier) == report, "Restart changed an issued report")
        reduction = run_cli("maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
        require(reduction["removed"] >= 1, "Raw reduction did not remove source bytes")
        archive = restore(project, image, auth_file, directory, run_cli, delivery.receipt_id, report)
        print("Sender surfaced the outage, recovered with receipt reuse, and replay matched after backup and restore.", flush=True)
        return {
            "glineage": version,
            "airflow": "2.11.2", "airflowProviderOpenLineage": "2.21.0", "openLineageClient": "1.55.0",
            "marquez": "0.50.0", "postgresql": "16.14",
            "compatibility": matrix, "backupRestore": archive, "senderDowntime": "passed", "rawBodiesRemoved": reduction["removed"],
            "contracts": contract_evidence,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="Name of a disposable Compose quickstart project")
    parser.add_argument("--port", type=int, default=int(os.environ.get("GLINEAGE_QUICKSTART_PORT", "8088")))
    parser.add_argument("--image", default="glineage:0.2.1")
    parser.add_argument("--airflow-python", required=True)
    parser.add_argument("--marquez-url", default="http://127.0.0.1:55040")
    parser.add_argument("--results", type=Path)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="glineage-m5-") as part:
        data = qualify(Project(options.project, options.port), options.image, options.airflow_python, options.marquez_url, Path(part))
    output = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if options.results:
        options.results.write_text(output)
    else:
        print(output, end="")
