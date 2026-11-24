"""Verify M3 and replay across a real service restart in a disposable PostgreSQL schema."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from psycopg.types.json import Jsonb

from check_m1 import CASE, CONFORMANCE, LINEAGE, build_auth_file, running_service, test_schema
from check_m2 import cli, command_file
from glineage.auth import Actor
from glineage.storage import Store, _append, _head


def smoke(dsn):
    case = json.loads(CASE.read_text())
    start, complete = json.loads(CONFORMANCE.joinpath("airflow-run.json").read_text())
    former_name = start["inputs"][0]["name"]
    report_at = case["steps"][-1]["payload"]["reportEnd"]
    canonical = "store://customer-ledger"

    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m3-") as temp:
        directory = Path(temp)
        auth_file, log = directory / "auth.json", directory / "uvicorn.log"
        headers = build_auth_file(auth_file, {
            "maintainer": {"permissions": ["evidence:correct", "evidence:retain", "projection:rebuild", "diagnostics:read"]},
            "issuer": {"permissions": ["report:issue"]},
        })
        store = Store(schema)
        with running_service(schema, auth_file, log) as (client, _):
            for step in case["steps"]:
                if step["op"] == "registry":
                    client.post("/api/v1/registry/commands", json=step["payload"], headers=headers["operator"]).raise_for_status()
            started = client.post(LINEAGE, headers=headers["producer"], json=start).raise_for_status().json()
            completed = client.post(LINEAGE, headers=headers["producer"], json=complete).raise_for_status().json()
            before = cli(client, auth_file, "issuer", "report", "issue", "--at", report_at,
                         "--min-checkpoint", str(completed["checkpoint"]))
            issued = cli(client, auth_file, "reader", "report", "show", before["reportId"])

            corrected = deepcopy(start)
            corrected["inputs"][0]["name"] = former_name + "_v2"
            conflict = client.post(LINEAGE, headers=headers["producer"], json=corrected)
            if conflict.status_code != 409:
                raise RuntimeError("Conflicting source evidence must require an operator correction")
            diagnostic = "/api/v1/operator/diagnostics/" + conflict.json()["receiptId"]
            correction = directory / "correct-start.json"
            correction.write_text(json.dumps({
                "commandId": "correct-start", "action": "replace", "reason": "Correct the dataset recorded by the run",
                "supersedesReceiptId": started["receiptId"], "replacement": corrected,
            }))
            replacement = cli(client, auth_file, "maintainer", "evidence", "correct", str(correction))
            if cli(client, auth_file, "maintainer", "evidence", "correct", str(correction)) != replacement:
                raise RuntimeError("Correction retry did not return the same receipt")
            original = cli(client, auth_file, "reader", "evidence", "show", started["receiptId"])
            updated = cli(client, auth_file, "reader", "evidence", "show", replacement["receiptId"])
            source = updated["admission"]["datasets"][0]["endpoint"]["endpointId"]
            endpoint = command_file(directory, "register_endpoint", {
                "endpointId": canonical, "endpointType": "data_store", "environment": "production", "partyId": "crm-team",
            }, "register-canonical")
            cli(client, auth_file, "operator", "endpoint", "register", endpoint)
            link = command_file(directory, "set_alias", {"fromEndpointId": source, "toEndpointId": canonical}, "alias-customer")
            cli(client, auth_file, "operator", "endpoint", "alias", link)

            gap = {"sourceId": "airflow-fixture", "scopeId": "fixture",
                   "interval": {"start": "2026-11-23T10:00:00Z", "end": "2026-11-23T11:00:00Z"},
                   "reason": "An upstream delivery was lost", "status": "unresolved"}
            with store.connect() as connection, connection.cursor() as cursor:
                _head(cursor)
                gap_receipt = _append(cursor, Actor("monitor-fixture", frozenset(), "airflow-fixture"),
                                      datetime.now(timezone.utc), "coverage_gap", Jsonb(gap))
            graph = cli(client, auth_file, "reader", "graph", "observations",
                        "--min-checkpoint", str(gap_receipt["checkpoint"]))
            item, = graph["items"]
            if item["edge"]["providerId"] != canonical or item["edge"]["dataset"]["name"] != former_name + "_v2":
                raise RuntimeError("Corrected, aliased graph did not contain the expected observation")

            raw = client.get(diagnostic, headers=headers["maintainer"]).raise_for_status().json()
            if "rawPayload" not in raw:
                raise RuntimeError("The rejected submission should retain raw bytes before reduction")
            reduced = cli(client, auth_file, "maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
            if reduced["removed"] != 4:
                raise RuntimeError("Raw reduction did not remove the three source submissions and the correction body")
            replayed = cli(client, auth_file, "maintainer", "operator", "rebuild")
            if not replayed["matchesActive"] or replayed["checkpoint"] != graph["checkpoint"]:
                raise RuntimeError("Replayed graph differed at the same committed checkpoint")

        with running_service(schema, auth_file, log) as (client, _):
            if cli(client, auth_file, "reader", "graph", "observations") != graph:
                raise RuntimeError("Restart changed the corrected graph")
            for receipt, expected in ((started, original), (replacement, updated)):
                # Reduction removes the submitted original and keeps the normalized evidence unchanged.
                retained = cli(client, auth_file, "reader", "evidence", "show", receipt["receiptId"])
                kept = {key: value for key, value in expected.items() if key != "original"}
                if "original" not in expected or "original" in retained or retained != kept:
                    raise RuntimeError("Raw reduction changed accepted or replacement evidence")
            after = client.get(diagnostic, headers=headers["maintainer"]).raise_for_status().json()
            if after["code"] != "event_conflict" or "rawPayload" in after:
                raise RuntimeError("The diagnostic reason or raw-retention state was incorrect after restart")
            if cli(client, auth_file, "reader", "report", "show", before["reportId"]) != issued:
                raise RuntimeError("The previously issued report was changed by replay")
            with store.connect() as connection:
                if connection.execute("SELECT data FROM projection_gap WHERE position = %s",
                                      (gap_receipt["checkpoint"],)).fetchone() != {"data": gap}:
                    raise RuntimeError("The unresolved coverage gap was lost")
    print("CLI corrected and aliased evidence, reduced raw payloads, and rebuilt and restarted with matching graph and gap evidence.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("GLINEAGE_TEST_DSN must name a disposable PostgreSQL database")
    smoke(os.environ["GLINEAGE_TEST_DSN"])
