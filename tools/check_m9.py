"""Verify M9 classification and contract adoption through the installed CLI and HTTP API in a disposable schema.

The check covers AC-19, AC-20 and the classification part of AC-21, as docs/m9-classification-adoption-plan.md
describes them. It first issues a report as M8 did, on an M8 schema, so that it can show the upgrade leaves that report
as issued and doesn't rebuild the projection.
"""

import argparse
from contextlib import ExitStack, contextmanager
from functools import partial
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import psycopg

from check_m1 import CONFORMANCE, build_auth_file, running_service, test_schema
from check_m2 import cli, command_file
from check_m4 import require
from check_m7 import contract_command, digest, document_file, text_of
from check_m8 import cli_lines, histories, ingest, registry, without_ids
from glineage import db, evidence, reconciliation
from glineage.contracts import OPENLINEAGE_SCHEMA
from glineage.projection import project_batch
from glineage.storage import Store


ODCS_DOCUMENT = CONFORMANCE / "contracts" / "odcs" / "customer-contract.odcs.yaml"
CRM, BILLING, MARKETING, FINANCE = "store://crm", "app://billing", "app://marketing", "app://finance"
CRM_DB = "postgres://crm-db:5432"
JOB = {"namespace": "billing-airflow", "name": "billing.load_customers"}
REPORT_END = "2026-11-23T12:00:00Z"
PRODUCER = "https://github.com/arrufus/glineage/tools/check_m9.py"
RUN = f'{OPENLINEAGE_SCHEMA["$id"]}#/$defs/RunEvent'
TAGS = "https://openlineage.io/spec/facets/1-0-0/TagsDatasetFacet.json"
SCALE = ["public", "internal", "confidential", "restricted"]
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["report:issue"]},
    "maintainer": {"permissions": ["evidence:retain", "projection:rebuild"]},
}


def dataset(name):
    return {"namespace": CRM_DB, "name": name}


def read_run(run_id, start, end, names, claimed=None):
    """A batch run of the billing job that reads datasets. The first can carry a classification tag."""
    base = {"producer": PRODUCER, "schemaURL": RUN, "run": {"runId": run_id}, "job": JOB}
    reads = [dataset(name) for name in names]
    if claimed:
        reads[0]["facets"] = {"tags": {"_producer": PRODUCER, "_schemaURL": TAGS,
                                       "tags": [{"key": "classification", "value": claimed, "source": "INTEGRATION"}]}}
    return [{**base, "eventType": "START", "eventTime": start, "inputs": reads, "outputs": []},
            {**base, "eventType": "COMPLETE", "eventTime": end, "inputs": [], "outputs": []}]


@contextmanager
def m8_service(dsn, auth_file):
    """The service as M8 shipped it, in this process: migrations to 0010, normalized evidence without the tags facet,
    and rule version phase2-draft-1. Projection runs only when asked."""
    from fastapi.testclient import TestClient

    from glineage.api import create_app
    from glineage.auth import AuthConfig, Authenticator

    with TemporaryDirectory(prefix="glineage-m8-migrations-") as folder, ExitStack() as patches:
        for path in db._MIGRATIONS.iterdir():
            if path.name.endswith(".sql") and path.name < "0011":
                Path(folder, path.name).write_bytes(path.read_bytes())
        for target, name, value in (
            (db, "_MIGRATIONS", Path(folder)), (reconciliation, "RULE_VERSION", "phase2-draft-1"),
            (evidence, "_DATASET_FACETS", tuple(item for item in evidence._DATASET_FACETS if item != "tags")),
        ):
            patches.enter_context(mock.patch.object(target, name, value))
        auth = Authenticator(AuthConfig.model_validate_json(auth_file.read_bytes()))
        with TestClient(create_app(dsn, auth, run_projector=False)) as client:
            store = Store(dsn)

            def advance():
                while project_batch(store, 64):
                    pass

            yield client, advance


def issue_as_m8(dsn, auth_file, headers):
    """Register the parties and the source, observe a run that claims a classification, and issue the report at
    REPORT_END as M8 did."""
    with m8_service(dsn, auth_file) as (client, advance):
        operator = headers["operator"]
        for endpoint, kind, party in ((CRM, "data_store", "crm-team"), (BILLING, "application", "billing-team"),
                                      (MARKETING, "application", "marketing-team"), (FINANCE, "application", "finance-team")):
            registry(client, operator, "register_endpoint", f"endpoint-{endpoint}", {
                "endpointId": endpoint, "endpointType": kind, "environment": "production", "partyId": party})
        registry(client, operator, "register_mapping", "mapping-crm",
                 {"entityKind": "dataset", "namespace": CRM_DB, "name": "crm.public.*", "endpointId": CRM})
        registry(client, operator, "register_mapping", "mapping-billing", {"entityKind": "job", **JOB, "endpointId": BILLING})
        registry(client, operator, "register_source", "source-airflow-fixture", {
            "sourceId": "airflow-fixture", "environment": "production", "jobScopes": [{"namespace": JOB["namespace"], "name": "*"}]})
        ingest(client, headers["producer"], read_run("6f1d1f0e-5a51-4c39-9d36-6a0c9a3e8c01", "2026-11-23T10:30:00Z",
                                                     "2026-11-23T10:35:00Z", ["crm.public.customer"], claimed="public"))
        advance()
        issued = client.post("/api/v1/reports", headers=headers["issuer"],
                             json={"reportEnd": REPORT_END, "environment": "production"})
        require(issued.status_code == 201, f"The M8 report was not issued: {issued.text}")
        return issued.json()


def generation(dsn):
    with psycopg.connect(dsn) as connection:
        return connection.execute("SELECT generation FROM projection_checkpoint").fetchone()[0]


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m9-") as temp:
        directory = Path(temp)
        auth_file = directory / "auth.json"
        headers = build_auth_file(auth_file, PRINCIPALS)
        server = partial(running_service, schema, auth_file, directory / "uvicorn.log")

        scene("1. A report issued before M9")
        m8_receipt = issue_as_m8(schema, auth_file, headers)
        projected = generation(schema)
        print(f"   Report {m8_receipt['reportId']} was issued under the M8 rules on an M8 schema.")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)

            def preview(checkpoint):
                return run_cli("reader", "report", "preview", "--at", REPORT_END, "--environment", "production",
                               "--min-checkpoint", str(checkpoint))

            def show_classification(name):
                return run_cli("reader", "classification", "show", "--provider", CRM, "--namespace", CRM_DB, "--name", name)

            m8_report = run_cli("reader", "report", "show", m8_receipt["reportId"])
            require(m8_report["ruleVersion"] == "phase2-draft-1", "The earlier report must be issued under phase2-draft-1")
            preview(m8_receipt["checkpoint"])
            with psycopg.connect(schema) as connection:
                applied = [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")]
            require("0011_classification.sql" in applied, f"The upgraded service must apply migration 0011: {applied}")
            require(generation(schema) == projected, "Migration 0011 must not rebuild the projection")
            print("   The upgraded service applied migration 0011 without rebuilding the projection.")

            scene("2. Classify datasets and rank undeclared flows (AC-19)")
            run_cli("provider", "contract", "register", contract_command(
                directory, "crm-customer-2.1.0", type="ODCS", digest=digest(text_of(ODCS_DOCUMENT))),
                "--document", str(ODCS_DOCUMENT))
            run_cli("classifier", "classification", "scale", "set", command_file(
                directory, "set_classification_scale", {"labels": SCALE, "reason": "Governance policy GP-7"}, "scale"))
            for name, label, reason in (("crm.public.customer", "confidential", "Emails are hashed"),
                                        ("crm.public.orders", "restricted", "Holds card numbers")):
                run_cli("classifier", "classification", "set", command_file(
                    directory, "set_dataset_classification", {**dataset(name), "classification": label, "reason": reason},
                    f"classify-{name}"))
            receipts = ingest(client, headers["producer"], read_run(
                "6f1d1f0e-5a51-4c39-9d36-6a0c9a3e8c02", "2026-11-23T11:00:00Z", "2026-11-23T11:05:00Z",
                ["crm.public.customer", "crm.public.invoices", "crm.public.notes", "crm.public.orders"], claimed="public"))
            report = preview(receipts[-1]["checkpoint"])
            ranked = [(row["edge"]["dataset"]["name"], row["classification"].get("label"), row["primary"])
                      for row in report["rows"]]
            require(ranked == [("crm.public.orders", "restricted", "undeclared_flow"),
                               ("crm.public.customer", "confidential", "undeclared_flow"),
                               ("crm.public.invoices", "internal", "undeclared_flow"),
                               ("crm.public.notes", None, "undeclared_flow")],
                    f"Undeclared flows must rank by classification: {ranked}")
            customer = show_classification("crm.public.customer")
            classification = customer["classification"]
            require(classification["source"] == "override" and classification["override"]["subject"] == "classifier"
                    and [item["label"] for item in classification["contracts"]] == ["restricted"],
                    f"The override must apply with its provenance over the contract's label: {classification}")
            claims = report["rows"][1]["classificationClaims"]
            # The run from before the upgrade claimed too, but M8 didn't keep the tags facet.
            require([(item["label"], item["status"], item["classification"]) for item in claims] == [
                ("public", "differs", "confidential")], f"Only the claim received after the upgrade is checked: {claims}")
            for line in cli_lines(client, auth_file, "report", "preview", "--at", REPORT_END, "--environment", "production",
                                  "--min-checkpoint", str(receipts[-1]["checkpoint"])):
                if line.startswith(("store://", "  Classification")):
                    print(f"   {line.strip()}")
            print("   The override applies with its provenance. The claim is checked and changes nothing.")

            scene("3. Who pins which contract version (AC-20)")
            following = text_of(ODCS_DOCUMENT).replace("\nversion: 2.1.0\n", "\nversion: 2.2.0\n")
            run_cli("provider", "contract", "register", contract_command(
                directory, "crm-customer-2.2.0", type="ODCS", version="2.2.0", digest=digest(following)),
                "--document", document_file(directory, "next.odcs.yaml", following))
            for agreement, consumer in (("crm-billing", BILLING), ("crm-marketing", MARKETING), ("crm-finance", FINANCE)):
                data = {"agreementId": agreement, "revisionId": "v1", "providerId": CRM, "consumerId": consumer,
                        "purpose": "invoicing", "selectors": [dataset("crm.public.customer")],
                        "validFrom": "2026-11-23T10:00:00Z",
                        "contractRefs": [{"type": "ODCS", "id": "crm-customer", "version": "2.1.0"}]}
                run_cli("provider", "agreement", "propose", command_file(directory, "propose_agreement", data,
                                                                          f"propose-{agreement}"))
                run_cli("provider", "agreement", "activate", command_file(directory, "activate_agreement", {
                    "agreementId": agreement, "revisionId": "v1", "effectiveAt": "2026-11-23T10:00:00Z"},
                    f"activate-{agreement}"))
            run_cli("provider", "agreement", "propose", command_file(directory, "propose_agreement", {
                "agreementId": "crm-marketing", "revisionId": "v2", "providerId": CRM, "consumerId": MARKETING,
                "purpose": "invoicing", "selectors": [dataset("crm.public.customer")], "validFrom": "2026-11-23T10:00:00Z",
                "contractRefs": [{"type": "ODCS", "id": "crm-customer", "version": "2.2.0"}]}, "propose-crm-marketing-v2"))
            run_cli("provider", "agreement", "amend", command_file(directory, "amend_agreement", {
                "agreementId": "crm-marketing", "revisionId": "v2", "effectiveAt": "2026-11-23T10:30:00Z",
                "expectedPredecessorRevisionId": "v1"}, "amend-crm-marketing"))
            last = run_cli("provider", "agreement", "supersede", command_file(directory, "supersede_contract_version", {
                "providerId": CRM, "type": "ODCS", "id": "crm-customer", "version": "2.1.0",
                "effectiveAt": "2026-11-23T11:00:00Z"}, "supersede-2.1.0"))
            adoption_args = ("contract", "adoption", "--provider", CRM, "--type", "ODCS", "--id", "crm-customer",
                             "--at", REPORT_END, "--since", "2026-11-23T09:00:00Z", "--min-checkpoint", str(last["checkpoint"]))
            view = run_cli("reader", *adoption_args)
            consumers = [(item["consumerId"], item["status"], item["versionLag"]) for item in view["consumers"]]
            require(consumers == [(BILLING, "superseded", True), (FINANCE, "superseded", True), (MARKETING, "current", False)],
                    f"Two consumers must remain on the superseded version: {consumers}")
            require([item["change"] for item in view["changes"]] == ["started", "started", "started", "amended", "superseded"],
                    f"The changes must show when each consumer adopted and moved: {view['changes']}")
            report = preview(last["checkpoint"])
            lagging = {row["activeAgreement"]["agreementId"] for row in report["rows"] if "version_lag" in row["findings"]}
            require(lagging == {"crm-billing", "crm-finance"}, f"The view must agree with version lag: {lagging}")
            for line in cli_lines(client, auth_file, *adoption_args)[2:]:
                print(f"   {line.strip()}")
            print("   The two consumers left on 2.1.0 have version lag in the report too.")

            scene("4. Earlier reports, a new series and replay (AC-21)")
            require(run_cli("reader", "report", "show", m8_receipt["reportId"]) == m8_report,
                    "The report issued before the upgrade changed")
            m8_histories = histories(run_cli, m8_report)
            reissued = run_cli("issuer", "report", "issue", "--at", REPORT_END, "--environment", "production",
                               "--min-checkpoint", str(last["checkpoint"]))
            current = run_cli("reader", "report", "show", reissued["reportId"])
            require(current["ruleVersion"] == reconciliation.RULE_VERSION == "phase2-draft-2",
                    "Reissuing must issue a report under phase2-draft-2")
            current_histories = histories(run_cli, current)
            require(all(len(items) == 1 and "supersedesId" not in items[0] for items in current_histories.values()),
                    "The reissued report's findings must start a new series")
            require(histories(run_cli, m8_report) == m8_histories, "The earlier series' findings must stay as issued")
            print(f"   The M8 report is unchanged. Report {reissued['reportId']} starts a phase2-draft-2 series.")

            classified = show_classification("crm.public.customer")
            reduced = run_cli("maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
            require(reduced["removed"] == 4, f"Raw reduction removed {reduced['removed']} bodies, not the 4 run events")
            rebuilt = run_cli("maintainer", "operator", "rebuild")
            require(rebuilt["matchesActive"] and rebuilt["checkpoint"] == current["checkpoint"],
                    "The rebuilt projection differs from the active one")

            def unchanged(label):
                require(run_cli("reader", "report", "show", reissued["reportId"]) == current,
                        f"The reissued report changed after {label}")
                require(histories(run_cli, current) == current_histories, f"A finding history changed after {label}")
                require(without_ids(preview(current["checkpoint"])) == without_ids(current),
                        f"Evaluating the report again after {label} found different classifications or claims")
                require(show_classification("crm.public.customer") == classified, f"A classification changed after {label}")
                require(run_cli("reader", *adoption_args) == view, f"The adoption view changed after {label}")

            unchanged("raw reduction and rebuild")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            unchanged("restart")
            print(f"   Raw reduction, rebuild and restart left the reports, classifications, claims and adoption unchanged "
                  f"at checkpoint {current['checkpoint']}.")
    print("\nM9 classification check passed. The temporary service, credentials and schema were removed.", flush=True)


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
