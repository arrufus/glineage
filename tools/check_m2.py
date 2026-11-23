"""Verify M2 against a disposable PostgreSQL schema using the installed CLI and HTTP API."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from check_m1 import CASE, CONFORMANCE, LINEAGE, build_auth_file, running_service, test_schema


def cli(client, auth_file, principal, *args, succeeds=True):
    executable = Path(sys.executable).with_name("glineage")
    result = subprocess.run(
        [str(executable), "--url", str(client.base_url), "--auth-file", str(auth_file), "--principal", principal,
         "--json", *args],
        capture_output=True, text=True, timeout=30,
    )
    if succeeds != (result.returncode == 0):
        raise RuntimeError(f"Unexpected CLI result for {args[:2]}: {result.stderr}")
    return json.loads(result.stdout if succeeds else result.stderr)


def command_file(directory, kind, data, identifier):
    path = directory / f"{identifier}.json"
    path.write_text(json.dumps({"version": 1, "commandId": identifier, "kind": kind, "data": data}))
    return str(path)


def smoke(dsn):
    case = json.loads(CASE.read_text())
    report_at = case["steps"][-1]["payload"]["reportEnd"]
    provider, consumer, dataset = (case["steps"][-1]["expect"]["report"]["rows"][0]["edge"][name]
                                   for name in ("providerId", "consumerId", "dataset"))
    agreement_id = "crm/billing"
    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m2-") as temp:
        directory = Path(temp)
        auth_file = directory / "auth.json"
        log = directory / "uvicorn.log"
        headers = build_auth_file(auth_file, {
            "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
            "consumer": {"permissions": ["agreement:write"], "partyIds": ["billing-team"]},
            "issuer": {"permissions": ["report:issue"]},
        })
        with running_service(schema, auth_file, log) as (client, _):
            for step in case["steps"]:
                if step["op"] != "registry":
                    continue
                payload = step["payload"]
                if payload["kind"] == "register_endpoint":
                    filename = command_file(directory, payload["kind"], payload["data"], payload["commandId"])
                    cli(client, auth_file, "operator", "endpoint", "register", filename)
                else:
                    client.post("/api/v1/registry/commands", json=payload, headers=headers["operator"]).raise_for_status()

            for event in json.loads(CONFORMANCE.joinpath("airflow-run.json").read_text()):
                receipt = client.post(LINEAGE, headers=headers["producer"], json=event).raise_for_status().json()
            first = cli(client, auth_file, "issuer", "report", "issue", "--at", report_at,
                        "--min-checkpoint", str(receipt["checkpoint"]))
            saved = cli(client, auth_file, "reader", "report", "show", first["reportId"])
            if len(saved["rows"]) != 1 or saved["rows"][0]["primary"] != "undeclared_flow":
                raise RuntimeError("The first issued report must contain one undeclared finding")

            proposal = command_file(directory, "propose_agreement", {
                "agreementId": agreement_id, "revisionId": "v1", "providerId": provider,
                "consumerId": consumer, "purpose": "invoicing", "selectors": [dataset],
                "validFrom": "2026-11-23T10:00:00Z",
            }, "propose-crm-billing")
            activation = command_file(directory, "activate_agreement", {
                "agreementId": agreement_id, "revisionId": "v1", "effectiveAt": "2026-11-23T10:30:00Z",
            }, "activate-crm-billing")
            cli(client, auth_file, "consumer", "agreement", "propose", proposal)
            denied = cli(client, auth_file, "consumer", "agreement", "activate", activation, succeeds=False)
            if denied["code"] != "agreement_party_forbidden":
                raise RuntimeError("Only the provider should be able to activate the revision")
            applied = cli(client, auth_file, "provider", "agreement", "activate", activation)
            retried = cli(client, auth_file, "provider", "agreement", "activate", activation)
            if applied != retried or applied["revisionId"] != "v1":
                raise RuntimeError("Retry must return the original activation receipt and revision")
            read = cli(client, auth_file, "reader", "agreement", "show", agreement_id,
                       "--min-checkpoint", str(applied["checkpoint"]))
            if read["revisions"][0]["activation"]["receiptId"] != applied["receiptId"]:
                raise RuntimeError("Agreement history did not expose the activation receipt")
            second = cli(client, auth_file, "issuer", "report", "issue", "--at", report_at,
                         "--min-checkpoint", str(applied["checkpoint"]))

        with running_service(schema, auth_file, log) as (client, _):
            original = cli(client, auth_file, "reader", "report", "show", first["reportId"])
            updated = cli(client, auth_file, "reader", "report", "show", second["reportId"])
            if original != saved or updated["reportEnd"] != report_at or updated["checkpoint"] <= saved["checkpoint"]:
                raise RuntimeError("Reports must retain the same event-time cut and distinct ledger snapshots")
            if len(updated["rows"]) != 1 or updated["rows"][0]["primary"] != "governed_flow":
                raise RuntimeError("Backdated activation must produce one governed finding")
            finding_id = original["rows"][0]["findingDetails"][0]["id"]
            history = cli(client, auth_file, "reader", "finding", "show", finding_id)
            if [item["status"] for item in history] != ["issued", "withdrawn"] or history[-1]["supersedesId"] != finding_id:
                raise RuntimeError("The original finding and its withdrawal must both be retrievable")
    print("CLI registered and activated the agreement, reused its receipt on retry, and retrieved both immutable reports after restart.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("GLINEAGE_TEST_DSN must name a disposable PostgreSQL database")
    smoke(os.environ["GLINEAGE_TEST_DSN"])
