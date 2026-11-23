"""Run the M4 coverage workflow over real HTTP and CLI in a disposable PostgreSQL schema."""

import argparse
from datetime import datetime, timedelta, timezone
from functools import partial
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from check_m1 import LINEAGE, build_auth_file, running_service, test_schema
from check_m2 import cli, command_file
from glineage.contracts import RUN_SCHEMA_URL


CRM = "store://crm"
BILLING = "app://billing"
WAREHOUSE = "warehouse://demo"
SOURCE = "airflow-fixture"
PRODUCER = "https://glineage.example/demo"
CUSTOMERS, INVOICES, SETTLEMENT = ("crm.customers", "crm.invoices", "crm.settlement")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def stamp(value):
    return value.isoformat().replace("+00:00", "Z")


def event(dataset, at, rows=None):
    item = {"namespace": WAREHOUSE, "name": dataset}
    if rows is not None:
        item["inputFacets"] = {"inputStatistics": {
            "_producer": PRODUCER,
            "_schemaURL": "https://openlineage.io/spec/facets/1-0-0/InputStatisticsInputDatasetFacet.json",
            "rowCount": rows,
        }}
    return {"schemaURL": RUN_SCHEMA_URL, "producer": PRODUCER, "eventType": "COMPLETE", "eventTime": stamp(at),
            "run": {"runId": str(uuid4())}, "job": {"namespace": "demo-m4", "name": "billing"}, "inputs": [item]}


def put_registry(client, headers, kind, command_id, data):
    return client.post("/api/v1/registry/commands", headers=headers["operator"], json={
        "version": 1, "kind": kind, "commandId": command_id, "data": data,
    }).raise_for_status().json()


def register(client, headers, run_cli, directory, start):
    for identity, kind, party in ((CRM, "data_store", "crm-team"), (BILLING, "application", "billing-team")):
        put_registry(client, headers, "register_endpoint", f"endpoint-{identity}",
                     {"endpointId": identity, "endpointType": kind, "environment": "production", "partyId": party})
    for kind, namespace, name, identity in (("dataset", WAREHOUSE, "crm.*", CRM), ("job", "demo-m4", "billing", BILLING)):
        put_registry(client, headers, "register_mapping", f"mapping-{kind}",
                     {"entityKind": kind, "namespace": namespace, "name": name, "endpointId": identity})
    put_registry(client, headers, "register_source", "demo-source",
                 {"sourceId": SOURCE, "environment": "production", "jobScopes": [{"namespace": "demo-m4", "name": "billing"}]})

    for dataset in (CUSTOMERS, INVOICES, SETTLEMENT):
        selection = {"namespace": WAREHOUSE, "name": dataset}
        data = {"agreementId": dataset, "revisionId": "v1", "providerId": CRM, "consumerId": BILLING,
                "purpose": "Reconcile CRM evidence for billing", "selectors": [selection], "validFrom": stamp(start),
                "cadenceSeconds": 14400, "cadenceTolerance": 0}
        if dataset == SETTLEMENT:
            data["volumeLimits"] = {"unit": "rows", "basis": "delivery", "min": 0, "max": 10}
        proposed = command_file(directory, "propose_agreement", data, f"propose-{dataset}")
        run_cli("provider", "agreement", "propose", proposed)
        active = command_file(directory, "activate_agreement",
                              {"agreementId": dataset, "revisionId": "v1", "effectiveAt": stamp(start)}, f"activate-{dataset}")
        run_cli("provider", "agreement", "activate", active)
        registered = command_file(directory, "register_scope", {
            "scopeId": dataset, "sourceId": SOURCE, "endpointId": CRM, "direction": "outbound", "dataset": selection,
            "counterpartyEndpointIds": [BILLING], "effectiveFrom": stamp(start),
        }, f"scope-{dataset}")
        run_cli("operator", "coverage", "register", registered)


def coverage(run_cli, directory, action, identifier, scope, **values):
    filename = directory / f"{identifier}.json"
    filename.write_text(json.dumps({"commandId": identifier, "kind": action, "scopeId": scope, **values}), encoding="utf-8")
    return run_cli("monitor", "coverage", action, str(filename))


def report(run_cli, at, receipt, *, issue=False):
    arguments = ("--at", at, "--lookback-seconds", "14400", "--min-checkpoint", str(receipt["checkpoint"]))
    if issue:
        issued = run_cli("issuer", "report", "issue", *arguments)
        return run_cli("reader", "report", "show", issued["reportId"])
    return run_cli("reader", "report", "preview", *arguments)


def rows_by_dataset(snapshot):
    return {row["edge"]["dataset"]["name"]: row for row in snapshot["rows"]}


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m4-") as temp:
        directory = Path(temp)
        auth_file = directory / "auth.json"
        headers = build_auth_file(auth_file, {
            "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
            "monitor": {"permissions": ["coverage:write"], "sourceId": SOURCE},
            "issuer": {"permissions": ["report:issue"]},
            "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
        })
        server = partial(running_service, schema, auth_file, directory / "uvicorn.log", settings={
            "GLINEAGE_DEFAULT_ENVIRONMENT": "production", "GLINEAGE_HEARTBEAT_SECONDS": "86400",
            "GLINEAGE_VOLUME_TOLERANCE": "0", "GLINEAGE_LOW_COVERAGE_THRESHOLD": "0.8",
            "GLINEAGE_TRANSIT_WINDOW_SECONDS": "86400",
        })
        # An event-time window in the past lets the live service use its real receipt clock.
        now = datetime.now(timezone.utc).replace(microsecond=0)
        through = now - timedelta(hours=1)
        start = through - timedelta(hours=4)
        interval = {"start": stamp(start), "end": stamp(through)}

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            register(client, headers, run_cli, directory, start)

            scene("1. Three feeds with different evidence")
            # The controlled source waits for a durable receipt for its eligible settlement delivery.
            delivered = client.post(LINEAGE, headers=headers["producer"],
                                    json=event(SETTLEMENT, through - timedelta(minutes=10), rows=12)).raise_for_status().json()
            require(delivered.get("receiptId") and delivered.get("checkpoint"), "No receipt for the settlement delivery")
            missing = {"start": stamp(start + timedelta(hours=1)), "end": stamp(start + timedelta(hours=2))}
            gap = coverage(run_cli, directory, "gap", "missing-invoices", INVOICES, interval=missing,
                           reason="The controlled invoice source could not account for this hour")
            registration = {}
            for name in (CUSTOMERS, INVOICES, SETTLEMENT):
                registration[name] = coverage(run_cli, directory, "checkpoint", f"complete-{name}", name, interval=interval)
                heartbeat = coverage(run_cli, directory, "heartbeat", f"live-{name}", name)
            require(registration[SETTLEMENT]["checkpoint"] > delivered["checkpoint"], "Checkpoint preceded its evidence receipt")
            at = stamp(datetime.now(timezone.utc))
            baseline = report(run_cli, at, heartbeat, issue=True)
            rows = rows_by_dataset(baseline)
            require(rows[CUSTOMERS]["primary"] == "dormant_agreement" and rows[CUSTOMERS]["coverage"]["through"] == stamp(through),
                    "Expected dormant customers through the checkpoint")
            require(rows[INVOICES]["primary"] == "unverified_agreement" and rows[INVOICES]["coverage"]["latestSignal"],
                    "Expected a live invoice monitor and unverified coverage")
            require(rows[SETTLEMENT]["primary"] == "drift" and rows[SETTLEMENT]["volumeChecks"][0]["measured"] == 12,
                    "Expected a measurable settlement volume violation")
            print(f"   Customers    Dormant through {rows[CUSTOMERS]['coverage']['through']}")
            print("   Invoices     Unverified because of a known gap, with a fresh heartbeat")
            print("   Settlement   Volume drift, 12 rows against a maximum of 10")

            scene("2. A late delivery changes what can be verified")
            late = client.post(LINEAGE, headers=headers["producer"],
                               json=event(CUSTOMERS, start + timedelta(minutes=15))).raise_for_status().json()
            updated = rows_by_dataset(report(run_cli, at, late))
            customer = updated[CUSTOMERS]
            require(customer["primary"] == "unverified_agreement" and customer["observations"] == []
                    and customer["coverage"]["interruptions"][0]["receiptId"] == late["receiptId"],
                    "Late customer delivery did not invalidate checkpoint coverage")
            finding = rows[CUSTOMERS]["findingDetails"][0]["id"]
            print("   Customers    Unverified after a late delivery contradicted the checkpoint")
            print(f"   Delivery evidence ID   {late['receiptId']}")

            scene("3. A repair restores the verified interval")
            repaired = coverage(run_cli, directory, "repair", "repair-invoice-gap", INVOICES,
                                supersedesReceiptId=gap["receiptId"], reason="Source archive reconciled the missing invoice hour")
            updated = report(run_cli, at, repaired, issue=True)
            rows = rows_by_dataset(updated)
            require(rows[INVOICES]["primary"] == "dormant_agreement" and repaired["receiptId"] in rows[INVOICES]["coverage"]["evidenceReceipts"],
                    "Repair did not restore invoice completeness")
            chain = run_cli("reader", "finding", "show", finding)
            require([item["status"] for item in chain] == ["issued", "withdrawn"], "Prior customer dormancy finding was not withdrawn")
            print("   Invoices     Dormant through the repaired checkpoint")
            print("   Customers    Previous dormancy finding withdrawn, with the issued report retained")

            scene("4. The coverage decision survives replay")
            preview = report(run_cli, at, repaired)
            raw = run_cli("maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
            rebuilt = run_cli("maintainer", "operator", "rebuild")
            require(raw["removed"] == 2 and rebuilt["matchesActive"] and rebuilt["checkpoint"] == updated["checkpoint"],
                    "Replay diverged after raw source body reduction")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            require(report(run_cli, at, repaired) == preview, "Coverage or movement changed after rebuild and restart")
            require(report(run_cli, at, repaired, issue=True) == updated, "Issued report changed after restart")
            require(run_cli("reader", "report", "show", baseline["reportId"]) == baseline, "Historical report changed")
            saved = run_cli("reader", "coverage", "show", gap["receiptId"])
            require(saved["normalized"]["interval"] == missing, "Original gap evidence was lost")
            print(f"   Same graph and coverage at checkpoint {rebuilt['checkpoint']} after rebuild and restart", flush=True)
    print("\nM4 coverage workflow passed. The temporary service, credentials and schema were removed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause", action="store_true", help="Wait for Enter before each scene")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    try:
        smoke(os.environ["GLINEAGE_TEST_DSN"], args.pause)
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nDemo stopped.\n")
