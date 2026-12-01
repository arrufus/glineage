"""Verify M8 schema and attribute checks through the installed CLI and HTTP API in a disposable PostgreSQL schema.

The check covers AC-17, AC-18, the rest of AC-21 and the findings part of AC-22, as docs/m8-schema-drift-attributes-plan.md
describes them. It first issues a report as M7 did, on an M7 schema, so that it can show the upgrade leaves that report
and its finding histories as issued.
"""

import argparse
from contextlib import ExitStack, contextmanager
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import mock

import psycopg

from check_m1 import CONFORMANCE, LINEAGE, build_auth_file, running_service, test_schema
from check_m2 import cli, command_file
from check_m4 import require
from check_m7 import REGISTRY, contract_command, digest, text_of
from glineage import db, reconciliation, transit
from glineage.contracts import OPENLINEAGE_SCHEMA
from glineage.projection import project_batch
from glineage.storage import Store


ODCS_DOCUMENT = CONFORMANCE / "contracts" / "odcs" / "customer-contract.odcs.yaml"
TEST_DOCUMENT = CONFORMANCE / "contracts" / "glineage-test" / "customer-contract.json"
CRM, BILLING, MARKETING = "store://crm", "app://billing", "app://marketing"
CRM_DB = "postgres://crm-db:5432"
# The ODCS contract's production server derives this identity, and the test-format contract derives the plural one.
CUSTOMER = {"namespace": CRM_DB, "name": "crm.public.customer"}
CUSTOMERS = {"namespace": CRM_DB, "name": "crm.public.customers"}
AUDIENCE = {"namespace": CRM_DB, "name": "marketing.public.audience"}
BILLING_JOB = {"namespace": "billing-airflow", "name": "billing.load_customers"}
MARKETING_JOB = {"namespace": "marketing-airflow", "name": "marketing.build_audience"}
REPORT_END = "2026-11-23T12:00:00Z"
PRODUCER = "https://github.com/arrufus/glineage/tools/check_m8.py"
RUN = f'{OPENLINEAGE_SCHEMA["$id"]}#/$defs/RunEvent'
SCHEMA = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json"
LINEAGE_FACET = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "issuer": {"permissions": ["report:issue"]},
    "maintainer": {"permissions": ["evidence:retain", "projection:rebuild"]},
}


def field(name, kind, *children):
    item = {"name": name, "type": kind}
    return {**item, "fields": list(children)} if children else item


NESTED = [field("address", "struct", field("city", "string"), field("postcode", "string")),
          field("tags", "array", field("_element", "string")),
          field("orders", "array", field("_element", "struct", field("order_id", "string"), field("total", "double")))]
# Against the ODCS contract: email is dropped, customer_id retyped and loyalty_tier added.
DRIFTED = [field("customer_id", "VARCHAR"), *NESTED, field("loyalty_tier", "string")]
RETYPED = [field("customer_id", "VARCHAR"), field("email", "text"), *NESTED]
CONFORMING = [field("customer_id", "bigint"), field("email", "text"), *NESTED]


def run_events(job, dataset, run_id, start, end, *, schema=None, lineage=None, output=None):
    """A batch run that reads the dataset, and optionally writes an output whose column lineage names what it read."""
    base = {"producer": PRODUCER, "schemaURL": RUN, "run": {"runId": run_id}, "job": job}
    read = {**dataset, "facets": {"schema": {"_producer": PRODUCER, "_schemaURL": SCHEMA, "fields": schema}}} if schema else dataset
    outputs = []
    if lineage:
        fields = {name: {"inputFields": [{**dataset, "field": source, "transformations": [{"type": "DIRECT"}]}]}
                  for name, source in lineage.items()}
        outputs = [{**output, "facets": {"columnLineage": {"_producer": PRODUCER, "_schemaURL": LINEAGE_FACET,
                                                          "fields": fields}}}]
    return [{**base, "eventType": "START", "eventTime": start, "inputs": [read], "outputs": []},
            {**base, "eventType": "COMPLETE", "eventTime": end, "inputs": [], "outputs": outputs}]


def registry(client, headers, kind, identifier, data):
    response = client.post(REGISTRY, headers=headers, json={"version": 1, "commandId": identifier, "kind": kind,
                                                            "data": data})
    require(response.status_code in (200, 201), f"{kind} {identifier} was refused: {response.text}")
    return response.json()


def ingest(client, headers, events):
    receipts = []
    for event in events:
        response = client.post(LINEAGE, headers=headers, json=event)
        require(response.status_code == 201, f"An event was refused: {response.text}")
        receipts.append(response.json())
    return receipts


def agreement(identifier, consumer, dataset, **terms):
    return {"agreementId": identifier, "revisionId": "v1", "providerId": CRM, "consumerId": consumer,
            "purpose": "invoicing", "selectors": [dataset], "validFrom": "2026-11-23T10:00:00Z", **terms}


def declare(client, headers, identifier, consumer, dataset, **terms):
    registry(client, headers, "propose_agreement", f"propose-{identifier}", agreement(identifier, consumer, dataset, **terms))
    registry(client, headers, "activate_agreement", f"activate-{identifier}",
             {"agreementId": identifier, "revisionId": "v1", "effectiveAt": "2026-11-23T10:10:00Z"})


@contextmanager
def m7_service(dsn, auth_file):
    """The service as M7 shipped it, in this process: migrations to 0008, no column evidence, no schema or attribute
    checks, and rule version mvp-draft-4. Projection runs only when asked."""
    from fastapi.testclient import TestClient

    from glineage.api import create_app
    from glineage.auth import AuthConfig, Authenticator

    with TemporaryDirectory(prefix="glineage-m7-migrations-") as folder, ExitStack() as patches:
        for path in db._MIGRATIONS.iterdir():
            if path.name.endswith(".sql") and path.name < "0009":
                Path(folder, path.name).write_bytes(path.read_bytes())
        for target, name, value in (
            (db, "_MIGRATIONS", Path(folder)), (transit, "column_evidence", lambda movements: None),
            (reconciliation, "RULE_VERSION", "mvp-draft-4"), (reconciliation, "attribute_check", lambda *args: None),
            (reconciliation.SchemaChecks, "checks", lambda self, *args: []),
        ):
            patches.enter_context(mock.patch.object(target, name, value))
        auth = Authenticator(AuthConfig.model_validate_json(auth_file.read_bytes()))
        with TestClient(create_app(dsn, auth, run_projector=False)) as client:
            store = Store(dsn)

            def advance():
                while project_batch(store, 64):
                    pass

            yield client, advance


def issue_as_m7(dsn, auth_file, headers):
    """Register the parties, the ODCS contract and an agreement that cites it, observe a drifting schema, and issue the
    report at REPORT_END as M7 did."""
    with m7_service(dsn, auth_file) as (client, advance):
        operator = headers["operator"]
        for endpoint, kind, party in ((CRM, "data_store", "crm-team"), (BILLING, "application", "billing-team"),
                                      (MARKETING, "application", "marketing-team")):
            registry(client, operator, "register_endpoint", f"endpoint-{endpoint}", {
                "endpointId": endpoint, "endpointType": kind, "environment": "production", "partyId": party})
        for kind, scope, endpoint in (("dataset", {"namespace": CRM_DB, "name": "crm.public.*"}, CRM),
                                      ("dataset", {"namespace": CRM_DB, "name": "marketing.public.*"}, MARKETING),
                                      ("job", BILLING_JOB, BILLING), ("job", MARKETING_JOB, MARKETING)):
            registry(client, operator, "register_mapping", f"mapping-{scope['namespace']}-{scope['name']}",
                     {"entityKind": kind, **scope, "endpointId": endpoint})
        registry(client, operator, "register_source", "source-airflow-fixture", {
            "sourceId": "airflow-fixture", "environment": "production",
            "jobScopes": [{"namespace": job["namespace"], "name": "*"} for job in (BILLING_JOB, MARKETING_JOB)]})
        odcs = text_of(ODCS_DOCUMENT)
        registry(client, headers["provider"], "register_contract", "odcs-crm-customer-2.1.0", {
            "providerId": CRM, "type": "ODCS", "id": "crm-customer", "version": "2.1.0",
            "mediaType": "application/yaml", "document": odcs, "digest": digest(odcs)})
        declare(client, headers["provider"], "crm-billing", BILLING, CUSTOMER,
                contractRefs=[{"type": "ODCS", "id": "crm-customer", "version": "2.1.0"}])
        ingest(client, headers["producer"], run_events(BILLING_JOB, CUSTOMER, "6f1d1f0e-5a51-4c39-9d36-6a0c9a3e8b01",
                                                       "2026-11-23T11:00:00Z", "2026-11-23T11:05:00Z", schema=DRIFTED))
        advance()
        issued = client.post("/api/v1/reports", headers=headers["issuer"],
                             json={"reportEnd": REPORT_END, "environment": "production"})
        require(issued.status_code == 201, f"The M7 report was not issued: {issued.text}")
        return issued.json()


def cli_lines(client, auth_file, *args):
    """The installed CLI's human-readable output."""
    executable = Path(sys.executable).with_name("glineage")
    result = subprocess.run([str(executable), "--url", str(client.base_url), "--auth-file", str(auth_file),
                             "--principal", "reader", *args], capture_output=True, text=True, timeout=30, check=True)
    return result.stdout.splitlines()


def row_for(report, consumer, dataset):
    [row] = [row for row in report["rows"]
             if row["edge"]["consumerId"] == consumer and row["edge"]["dataset"] == dataset]
    return row


def without_ids(report):
    """A report's rows without the finding IDs that issuance assigns."""
    return [{**row, "findingDetails": [{key: value for key, value in item.items() if key != "id"}
                                       for item in row["findingDetails"]]} for row in report["rows"]]


def histories(run_cli, report):
    return {item["id"]: run_cli("reader", "finding", "show", item["id"])
            for row in report["rows"] for item in row["findingDetails"]}


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m8-") as temp:
        directory = Path(temp)
        auth_file = directory / "auth.json"
        headers = build_auth_file(auth_file, PRINCIPALS)
        server = partial(running_service, schema, auth_file, directory / "uvicorn.log",
                         settings={"GLINEAGE_CONTRACT_ADAPTERS": "ODCS,GLINEAGE-TEST"})

        scene("1. A report issued before M8")
        m7_receipt = issue_as_m7(schema, auth_file, headers)
        print(f"   Report {m7_receipt['reportId']} was issued under the M7 rules on an M7 schema.")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            m7_report = run_cli("reader", "report", "show", m7_receipt["reportId"])
            require(m7_report["ruleVersion"] == "mvp-draft-4"
                    and [row["primary"] for row in m7_report["rows"]] == ["governed_flow"]
                    and "schemaChecks" not in m7_report["rows"][0],
                    "The M7 report must govern the flow under mvp-draft-4 without schema checks")
            with psycopg.connect(schema) as connection:
                applied = [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")]
            require({"0009_column_evidence.sql", "0010_source_registrations.sql"} <= set(applied),
                    f"The upgraded service must apply the M8 migrations: {applied}")
            print("   It shows the flow as governed under mvp-draft-4. The upgraded service applied migrations 0009 and 0010.")

            def preview(checkpoint):
                return run_cli("reader", "report", "preview", "--at", REPORT_END, "--environment", "production",
                               "--min-checkpoint", str(checkpoint))

            scene("2. Schema drift against the cited contract (AC-17)")
            receipts = ingest(client, headers["producer"], run_events(
                BILLING_JOB, CUSTOMER, "6f1d1f0e-5a51-4c39-9d36-6a0c9a3e8b02", "2026-11-23T11:30:00Z",
                "2026-11-23T11:35:00Z"))
            report = preview(receipts[-1]["checkpoint"])
            billing = row_for(report, BILLING, CUSTOMER)
            drifted, unevidenced = billing["schemaChecks"]
            require(billing["findings"] == ["drift"] and drifted["status"] == "drift", "The dropped and retyped attributes must drift")
            require({key: drifted["contract"][key] for key in ("type", "id", "version", "adapter")} == {
                "type": "ODCS", "id": "crm-customer", "version": "2.1.0", "adapter": {"name": "odcs", "version": "1.0.0"}},
                "The check must name the contract version and the adapter that parsed it")
            require((drifted["missing"], drifted["retyped"], drifted["added"]) == (
                [["email"]], [{"path": ["customer_id"], "expected": "bigint", "observed": "VARCHAR"}], [["loyalty_tier"]]),
                f"Unexpected schema comparison: {drifted}")
            require(drifted["schemaReceiptId"] in billing["findingDetails"][0]["evidenceReceipts"],
                    "The drift finding must cite the event that showed the schema")
            require((unevidenced["status"], unevidenced["reasonCode"]) == ("unknown", "no_schema_evidence"),
                    "A run without a schema must leave its check unknown")
            for line in cli_lines(client, auth_file, "report", "preview", "--at", REPORT_END, "--environment", "production",
                                  "--min-checkpoint", str(receipts[-1]["checkpoint"]), "--finding", "drift"):
                if line.startswith("  Schema"):
                    print(f"   {line.strip()}")
            print("   The added attribute is a warning in the check. The run with no schema is unknown, never conforming.")

            scene("3. Attributes outside the permitted list (AC-18)")
            declare(client, headers["provider"], "crm-marketing", MARKETING, CUSTOMER,
                    permittedAttributes=["customer_id", "address"],
                    contractRefs=[{"type": "ODCS", "id": "crm-customer", "version": "2.1.0"}])
            ingest(client, headers["producer"], run_events(
                MARKETING_JOB, CUSTOMER, "0b7c2e55-1c1e-4d8e-a6b3-2f0e8a9d4c01", "2026-11-23T11:10:00Z",
                "2026-11-23T11:15:00Z", schema=RETYPED, output=AUDIENCE,
                lineage={"customer": "customer_id", "city": "address.city", "contact": "email"}))
            receipts = ingest(client, headers["producer"], run_events(
                MARKETING_JOB, CUSTOMER, "0b7c2e55-1c1e-4d8e-a6b3-2f0e8a9d4c02", "2026-11-23T11:40:00Z",
                "2026-11-23T11:45:00Z", schema=CONFORMING))
            marketing = row_for(preview(receipts[-1]["checkpoint"]), MARKETING, CUSTOMER)
            outside, unknown = marketing["attributeChecks"]
            require(marketing["findings"] == ["out_of_scope_attributes", "drift"],
                    f"Out-of-scope attributes must rank above drift: {marketing['findings']}")
            require((outside["basis"], [item["name"] for item in outside["attributes"]], outside["outOfScope"]) == (
                "columnLineage", ["address.city", "customer_id", "email"], ["email"]),
                f"address must permit address.city, and only email is outside the list: {outside}")
            require((unknown["status"], unknown["reasonCode"]) == ("unknown", "no_column_evidence"),
                    "A run without column lineage must leave its attribute check unknown")
            for line in cli_lines(client, auth_file, "report", "preview", "--at", REPORT_END, "--environment", "production",
                                  "--min-checkpoint", str(receipts[-1]["checkpoint"]),
                                  "--finding", "out_of_scope_attributes"):
                if line.startswith("  Attributes"):
                    print(f"   {line.strip()}")
            print("   address permits address.city. The run without column lineage is unknown, never permitted.")

            scene("4. Findings from a test-format contract (AC-22)")
            text = text_of(TEST_DOCUMENT)
            run_cli("provider", "contract", "register", contract_command(
                directory, "crm-customer-2.1.0-test-format", type="GLINEAGE-TEST", digest=digest(text)),
                "--document", str(TEST_DOCUMENT))
            run_cli("provider", "agreement", "propose", command_file(directory, "propose_agreement", agreement(
                "crm-billing-customers", BILLING, CUSTOMERS,
                contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}]),
                "propose-crm-billing-customers"))
            run_cli("provider", "agreement", "activate", command_file(directory, "activate_agreement", {
                "agreementId": "crm-billing-customers", "revisionId": "v1", "effectiveAt": "2026-11-23T10:10:00Z",
            }, "activate-crm-billing-customers"))
            receipts = ingest(client, headers["producer"], run_events(
                BILLING_JOB, CUSTOMERS, "3c9a8e21-7d44-4f0b-9e2a-5b6c7d8e9f01", "2026-11-23T11:20:00Z",
                "2026-11-23T11:25:00Z", schema=[field("customer_id", "text"), field("email", "text"), NESTED[0]]))
            customers = row_for(preview(receipts[-1]["checkpoint"]), BILLING, CUSTOMERS)
            [check] = customers["schemaChecks"]
            require(customers["findings"] == ["drift"] and check["contract"]["adapter"] == {"name": "glineage-test", "version": "1.0.0"}
                    and check["retyped"] == [{"path": ["customer_id"], "expected": "bigint", "observed": "text"}],
                    f"The drift must name the test adapter and its version: {check}")
            print("   GLINEAGE-TEST crm-customer 2.1.0, parsed by glineage-test 1.0.0: customer_id bigint → text.")

            scene("5. Earlier reports, a new series and replay (AC-21)")
            require(run_cli("reader", "report", "show", m7_receipt["reportId"]) == m7_report,
                    "The report issued before the upgrade changed")
            m7_histories = histories(run_cli, m7_report)
            reissued = run_cli("issuer", "report", "issue", "--at", REPORT_END, "--environment", "production",
                               "--min-checkpoint", str(receipts[-1]["checkpoint"]))
            current = run_cli("reader", "report", "show", reissued["reportId"])
            require(reissued["reportId"] != m7_receipt["reportId"] and current["ruleVersion"] == reconciliation.RULE_VERSION,
                    f"Reissuing must issue a new report under {reconciliation.RULE_VERSION}")
            require([row["primary"] for row in current["rows"]] == ["drift", "drift", "out_of_scope_attributes"],
                    f"Unexpected findings in the reissued report: {[row['primary'] for row in current['rows']]}")
            current_histories = histories(run_cli, current)
            # The new series starts its own histories. In the M7 series, the governed finding would have been withdrawn.
            require(all(len(items) == 1 and "supersedesId" not in items[0] for items in current_histories.values()),
                    "The reissued report's findings must start a new series")
            require(histories(run_cli, m7_report) == m7_histories
                    and all(items[0]["status"] == "issued" for items in m7_histories.values()),
                    "The earlier series' findings must stay as issued")
            print(f"   The M7 report is unchanged. Report {reissued['reportId']} starts a {current['ruleVersion']} series.")

            reduced = run_cli("maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
            require(reduced["removed"] == 10, f"Raw reduction removed {reduced['removed']} bodies, not the 10 run events")
            rebuilt = run_cli("maintainer", "operator", "rebuild")
            require(rebuilt["matchesActive"] and rebuilt["checkpoint"] == current["checkpoint"],
                    "The rebuilt projection differs from the active one")

            def unchanged(label):
                require(run_cli("reader", "report", "show", m7_receipt["reportId"]) == m7_report,
                        f"The M7 report changed after {label}")
                require(run_cli("reader", "report", "show", reissued["reportId"]) == current,
                        f"The reissued report changed after {label}")
                require(histories(run_cli, m7_report) == m7_histories and histories(run_cli, current) == current_histories,
                        f"A finding history changed after {label}")
                require(without_ids(preview(current["checkpoint"])) == without_ids(current),
                        f"Evaluating the report again after {label} found different checks or findings")

            unchanged("raw reduction and rebuild")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            unchanged("restart")
            print(f"   Raw reduction, rebuild and restart left both reports, their findings and the checks unchanged at "
                  f"checkpoint {current['checkpoint']}.")
    print("\nM8 contract check passed. The temporary service, credentials and schema were removed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause", action="store_true", help="Wait for Enter before each scene")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    try:
        smoke(os.environ["GLINEAGE_TEST_DSN"], args.pause)
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nCheck stopped.\n")
