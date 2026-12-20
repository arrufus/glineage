"""Verify M12 discovery and agreement onboarding through the installed CLI and HTTP API in disposable schemas.

The check covers AC-29 to AC-31, as docs/m12-discovery-onboarding-plan.md describes them, and the milestone's exit: the
registry starts with only a source, and the operator and the steward reach a report in which every flow is governed or
awaits its provider, without writing a command file. With --marquez-url it also backfills the same period from Marquez
0.50.0 into a second deployment, registered from the commands the first one saved, and backfills it again.
"""

import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg

from check_m1 import CONFORMANCE, LINEAGE, build_auth_file, running_service, test_schema
from check_m2 import cli
from check_m4 import require
from check_m7 import REGISTRY, contract_command, digest, text_of
from check_m8 import without_ids
from check_marquez import wait_until_ready
from glineage.contracts import OPENLINEAGE_SCHEMA


ODCS_DOCUMENT = CONFORMANCE / "contracts" / "odcs" / "customer-contract.odcs.yaml"
CRM, BILLING = "store://crm", "app://billing"
CRM_DB, BILLING_DB = "postgres://crm-db:5432", "postgres://billing-db:5432"
CUSTOMER, ORDERS, INVOICE = "crm.public.customer", "crm.public.orders", "billing.public.invoice"
SOURCE, DAY, REPORT_END = "airflow-fixture", "2026-11-23", "2026-11-23T12:00:00Z"
PRODUCER = "https://github.com/arrufus/glineage/tools/check_m12.py"
RUN = f'{OPENLINEAGE_SCHEMA["$id"]}#/$defs/RunEvent'
STATISTICS = "https://openlineage.io/spec/facets/1-0-2/InputStatisticsInputDatasetFacet.json"
COLUMN_LINEAGE = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
PRINCIPALS = {
    "operator": {"permissions": ["registry:write", "diagnostics:read", "graph:read"]},
    "steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["billing-team"]},
    "provider": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
    "issuer": {"permissions": ["report:issue"]},
    "maintainer": {"permissions": ["evidence:retain", "projection:rebuild"]},
}
# Fields that differ between two deployments given the same events: receipts, ledger positions and receipt times.
_VOLATILE = {"receiptId", "receiptIds", "checkpoint", "receivedAt", "firstReceiptId", "lastReceiptId",
             "schemaReceiptId", "measurementReceipts", "evidenceReceipts", "receipts", "receipt", "registration"}


def workload(jobs):
    """The reference workload, with the billing jobs in namespace jobs: five hourly runs that read the customer table
    with row counts and write invoices whose column lineage names what they read, and one run that reads orders."""
    def dataset(namespace, name, **facets):
        return {"namespace": namespace, "name": name, **facets}

    def run(name, start, end, read, written=None):
        base = {"producer": PRODUCER, "schemaURL": RUN, "run": {"runId": str(uuid4())},
                "job": {"namespace": jobs, "name": name}}
        return [{**base, "eventType": "START", "eventTime": start, "inputs": [read], "outputs": []},
                {**base, "eventType": "COMPLETE", "eventTime": end, "inputs": [], "outputs": written or []}]

    events = []
    for hour, rows in zip(range(7, 12), (120, 118, 125, 121, 130)):
        statistics = {"_producer": PRODUCER, "_schemaURL": STATISTICS, "rowCount": rows}
        lineage = {"_producer": PRODUCER, "_schemaURL": COLUMN_LINEAGE, "dataset": [], "fields": {
            "customer_id": {"inputFields": [{"namespace": CRM_DB, "name": CUSTOMER, "field": "customer_id",
                                             "transformations": [{"type": "DIRECT"}]}]},
            "billing_email": {"inputFields": [{"namespace": CRM_DB, "name": CUSTOMER, "field": "email",
                                               "transformations": [{"type": "DIRECT"}]}]}}}
        events += run("billing.load_customers", f"{DAY}T{hour:02d}:00:00Z", f"{DAY}T{hour:02d}:05:00Z",
                      dataset(CRM_DB, CUSTOMER, inputFacets={"inputStatistics": statistics}),
                      [dataset(BILLING_DB, INVOICE, facets={"columnLineage": lineage})])
    events += run("billing.load_orders", f"{DAY}T11:30:00Z", f"{DAY}T11:35:00Z", dataset(CRM_DB, ORDERS))
    return events


def send(client, headers, events):
    statuses = []
    for event in events:
        response = client.post(LINEAGE, headers=headers, json=event)
        statuses.append((response.status_code, response.json()))
    return statuses


def post_to_marquez(marquez_url, events):
    for event in events:
        request = Request(f"{marquez_url}/api/v1/lineage", data=json.dumps(event).encode("utf-8"), method="POST",
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=15) as response:
            require(200 <= response.status < 300, f"Marquez refused an event: HTTP {response.status}")


def head(dsn):
    with psycopg.connect(dsn) as connection:
        return connection.execute("SELECT position FROM ledger_head").fetchone()[0]


def stable(value, dropped=_VOLATILE):
    """A graph read without what differs between deployments, so two deployments' graphs compare."""
    if isinstance(value, dict):
        return {key: stable(item, dropped) for key, item in value.items() if key not in dropped and key != "cursor"}
    if isinstance(value, list):
        items = [stable(item, dropped) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
    return value


def graph(run_cli, checkpoint):
    """The registered endpoints, the edges and the observations, as one comparable value. Live runs resolved to
    unregistered endpoints until discovery aliased them, and their observations keep the original endpoint. Backfilled
    runs resolve through the mappings, so the comparison leaves the original endpoint out."""
    read = {}
    for collection in ("endpoints", "edges", "observations"):
        page = run_cli("reader", "graph", collection, "--environment", "production", "--min-checkpoint", str(checkpoint))
        require("cursor" not in page, f"The check's graph fits one page of {collection}")
        read[collection] = stable(page["items"], _VOLATILE | {"originalEndpointId"})
    read["endpoints"] = [item for item in read["endpoints"]
                         if not item["endpointId"].startswith("urn:glineage:unregistered:")]
    return read


def refusal(run_cli, principal, *args):
    """What the installed CLI prints when it refuses a command before sending it, which isn't JSON."""
    client, auth_file = run_cli.args
    executable = Path(sys.executable).with_name("glineage")
    result = subprocess.run([str(executable), "--url", str(client.base_url), "--auth-file", str(auth_file),
                             "--principal", principal, *args], capture_output=True, text=True, timeout=30)
    require(result.returncode == 1, f"The CLI must refuse {args[:2]}: {result.stdout}")
    return result.stderr


def same_graph(read, expected, label):
    """Require two graph reads to agree, naming the items that differ."""
    for collection, items in expected.items():
        found = [json.dumps(item, sort_keys=True) for item in read[collection]]
        wanted = [json.dumps(item, sort_keys=True) for item in items]
        require(found == wanted, f"{label}: the {collection} differ. Only live: {sorted(set(wanted) - set(found))}. "
                                 f"Only backfilled: {sorted(set(found) - set(wanted))}")


def preview(run_cli, principal, checkpoint):
    return run_cli(principal, "report", "preview", "--at", REPORT_END, "--environment", "production",
                   "--min-checkpoint", str(checkpoint))


def findings(report):
    return [(row["edge"]["dataset"]["name"], row["primary"], row["findings"]) for row in report["rows"]]


def accepted(results):
    """The last checkpoint a discover accept or a propose sent, after checking each command was received."""
    require(all(item["status"] in (200, 201) for item in results), f"A command was refused: {results}")
    return results[-1]["result"]["checkpoint"]


def onboard(directory, client, headers, run_cli, jobs, saved, marquez_url):
    """AC-29 from a source with no scopes. Returns the last checkpoint."""
    registered = run_cli("operator", "source", "register", "--source-id", SOURCE, "--environment", "production",
                         "--save", str(saved))
    events = workload(jobs)
    if marquez_url:
        post_to_marquez(marquez_url, events)
    refused = send(client, headers["producer"], events)
    require({(status, body["code"]) for status, body in refused} == {(403, "job_out_of_scope")},
            f"A source with no scopes must refuse every run: {refused}")
    print(f"   A source with no scopes refused all {len(refused)} events of the workload.")

    scopes = run_cli("operator", "discover", "scopes", "--source", SOURCE,
                     "--min-checkpoint", str(registered["checkpoint"] + len(events)))
    [suggestion] = scopes["suggestions"]
    require((suggestion["namespace"], suggestion["selector"]) == (jobs, "billing.*")
            and sorted(job["name"] for job in suggestion["jobs"]) == ["billing.load_customers", "billing.load_orders"],
            f"The scope suggestion must cover both refused jobs: {suggestion}")
    accepted(run_cli("operator", "discover", "accept", suggestion["groupId"], "--source", SOURCE, "--save", str(saved)))
    statuses = send(client, headers["producer"], events)
    require({status for status, _ in statuses} == {201}, f"The scoped source must accept every run: {statuses}")
    sent = statuses[-1][1]["checkpoint"]
    print(f"   Accepting suggestion {suggestion['groupId']} scoped the source to {jobs} / billing.*, and the runs sent "
          "again were received.")

    listing = run_cli("operator", "discover", "endpoints", "--min-checkpoint", str(sent))
    unregistered = {item["endpointId"] for item in run_cli("reader", "graph", "endpoints", "--environment", "production",
                                                           "--min-checkpoint", str(sent))["items"]
                    if item["endpointId"].startswith("urn:glineage:unregistered:")}
    grouped = {member["endpointId"] for group in listing["groups"] for member in group["members"]}
    require(unregistered and grouped == unregistered,
            f"Every unregistered endpoint must be in a group: {sorted(unregistered - grouped)}")
    require(all(group["status"] == "suggested" or group["status"] == "flagged" and group.get("reason")
                for group in listing["groups"]), "Each group must be suggested, or flagged with a reason")
    groups = {(group["entityKind"], group["namespace"]): group for group in listing["groups"]}
    require(set(groups) == {("dataset", CRM_DB), ("dataset", BILLING_DB), ("job", jobs)},
            f"The workload's endpoints must form three groups: {sorted(groups)}")
    for key, arguments in (
        (("dataset", CRM_DB), ("--party", "crm-team", "--endpoint-id", CRM)),
        (("job", jobs), ("--party", "billing-team", "--endpoint-id", BILLING)),
        # Billing's invoices are its own data, so their group maps to the billing application.
        (("dataset", BILLING_DB), ("--existing", "--endpoint-id", BILLING)),
    ):
        last = accepted(run_cli("operator", "discover", "accept", groups[key]["groupId"], *arguments, "--save", str(saved)))
    print(f"   Discovery put all {len(unregistered)} unregistered endpoints in {len(groups)} groups, and accepting them "
          f"registered {CRM} and {BILLING}.")

    require(run_cli("operator", "discover", "endpoints", "--min-checkpoint", str(last))["groups"] == [],
            "No endpoint may be left unregistered after the groups are accepted")
    report = preview(run_cli, "reader", last)
    edges = {(row["edge"]["providerId"], row["edge"]["consumerId"], row["edge"]["dataset"]["name"], row["primary"])
             for row in report["rows"]}
    require(edges == {(CRM, BILLING, CUSTOMER, "undeclared_flow"), (CRM, BILLING, ORDERS, "undeclared_flow")},
            f"The accepted endpoints must resolve the workload's flows: {edges}")
    rebuilt = run_cli("maintainer", "operator", "rebuild")
    require(rebuilt["matchesActive"], "A rebuild must reproduce the accepted endpoints")
    require(without_ids(preview(run_cli, "reader", last)) == without_ids(report), "The report changed after a rebuild")
    print("   The report shows two undeclared flows between them, and a rebuild reproduces it.")
    return last, events


def run_backfill(run_cli, jobs, marquez_url):
    return run_cli("producer", "backfill", "marquez", "--url", marquez_url, "--after", f"{DAY}T00:00:00Z",
                   "--before", "2026-11-24T00:00:00Z", "--namespace", jobs)


def backfill(dsn, directory, auth_file, saved, live, jobs, marquez_url):
    """The backfill part of AC-29, into a second deployment registered from the first one's saved commands, then into
    the first deployment, which received the same events live."""
    live_schema, live_cli, live_graph = live
    with test_schema(dsn) as second, running_service(second, auth_file, directory / "second.log") as (client, _):
        run_cli = partial(cli, client, auth_file)
        headers = {name: {"Authorization": f"Bearer {token}"} for token, name in
                   json.loads(auth_file.read_text())["tokens"].items()}
        # An alias needs its unregistered endpoint to be known, and this deployment has no evidence yet. Its backfilled
        # runs resolve through the mappings, so it needs none of them.
        files = [path for path in sorted(saved.iterdir()) if json.loads(path.read_bytes())["kind"] != "set_alias"]
        for path in files:
            response = client.post(REGISTRY, headers={**headers["operator"], "Content-Type": "application/json"},
                                   content=path.read_bytes())
            require(response.status_code == 201, f"The saved command {path.name} was refused: {response.text}")
        print(f"   A second deployment was registered from the {len(files)} commands the first one saved, without its "
              "aliases.")

        first = run_backfill(run_cli, jobs, marquez_url)
        require(first["accepted"] == first["read"] - first["otherNamespaces"] and not first["refusals"],
                f"The backfill must send every event of the period: {first}")
        checkpoint = head(second)
        same_graph(graph(run_cli, checkpoint), live_graph, "The backfill must give the graph that live ingest gave")
        again = run_backfill(run_cli, jobs, marquez_url)
        require(again["alreadyReceived"] == first["accepted"] and again["accepted"] == 0 and not again["refusals"],
                f"A second backfill must find every event already received: {again}")
        require(head(second) == checkpoint, "A second backfill must append nothing")
        same_graph(graph(run_cli, checkpoint), live_graph, "A second backfill must change nothing")
        requests = "request" if first["marquezRequests"] == 1 else "requests"
        print(f"   Backfilling {first['accepted']} events from Marquez gave the graph live ingest gave, in "
              f"{first['marquezRequests']} {requests}. A second backfill found them all already received.")

    # Marquez serves its own copy of each event. Without the nulls its model adds, the copy is what the producer sent.
    checkpoint = head(live_schema)
    overlap = run_backfill(live_cli, jobs, marquez_url)
    require(overlap["alreadyReceived"] == first["accepted"] and overlap["accepted"] == 0 and not overlap["refusals"]
            and head(live_schema) == checkpoint,
            f"A backfill of events received live must find them all already received: {overlap}")
    print("   Backfilling the first deployment, which received the same events live, found them all already received.")


def draft_and_activate(directory, run_cli, last):
    """AC-30. Returns the activated agreement and the last checkpoint."""
    registered = run_cli("provider", "contract", "register", contract_command(
        directory, "crm-customer-2.1.0", type="ODCS", digest=digest(text_of(ODCS_DOCUMENT))),
        "--document", str(ODCS_DOCUMENT))
    report = run_cli("issuer", "report", "issue", "--at", REPORT_END, "--environment", "production",
                     "--min-checkpoint", str(registered["checkpoint"]))
    drafted = run_cli("steward", "discover", "agreements", "--report", report["reportId"])
    drafts = {item["edge"]["dataset"]["name"]: item for item in drafted["drafts"]}
    require(set(drafts) == {CUSTOMER, ORDERS}, f"Each undeclared flow must have a draft: {sorted(drafts)}")

    customer, orders = drafts[CUSTOMER], drafts[ORDERS]
    terms = customer["terms"]
    require(all(terms[key]["status"] == "drafted" for key in
                ("cadenceSeconds", "volumeLimits", "permittedAttributes", "contractRefs")),
            f"The customer draft must carry every term: {terms}")
    proposal = customer["proposal"]
    require(proposal["cadenceSeconds"] == 3600 and proposal["volumeLimits"] == {
        "unit": "rows", "basis": "delivery", "min": 118, "max": 130}
            and proposal["permittedAttributes"] == ["customer_id", "email"]
            and proposal["contractRefs"] == [{"type": "ODCS", "id": "crm-customer", "version": "2.1.0"}]
            and proposal["selectors"] == [{"namespace": CRM_DB, "name": CUSTOMER}]
            and proposal["validFrom"] == f"{DAY}T07:05:00Z",
            f"The customer draft's terms must follow its evidence: {proposal}")
    require(terms["cadenceSeconds"]["basis"] == "median_gap" and terms["volumeLimits"]["basis"] == "delivery_measurements"
            and terms["permittedAttributes"]["bases"] == ["columnLineage"]
            and terms["contractRefs"]["basis"] == "describing_contracts",
            f"Each drafted term must name its basis: {terms}")
    left_out = {key: orders["terms"][key].get("reasonCode") for key in
                ("cadenceSeconds", "volumeLimits", "permittedAttributes", "contractRefs")}
    require(left_out == {"cadenceSeconds": "too_few_deliveries", "volumeLimits": "too_few_measurements",
                         "permittedAttributes": "no_column_evidence", "contractRefs": "no_describing_contract"}
            and not {"cadenceSeconds", "volumeLimits", "permittedAttributes", "contractRefs"} & set(orders["proposal"]),
            f"The orders draft must leave out what one observation can't support: {left_out}")
    print(f"   Report {report['reportId']} drafted cadence, volume, attributes and contract for the customer flow, and "
          "left them out for the orders flow, with a reason each.")

    unpurposed = refusal(run_cli, "steward", "agreement", "propose", "--report", report["reportId"], "--draft",
                         customer["draftId"])
    require("--purpose" in unpurposed, f"A proposal from a draft must need a purpose: {unpurposed}")

    before = preview(run_cli, "reader", registered["checkpoint"])
    sent = {name: accepted(run_cli("steward", "agreement", "propose", "--report", report["reportId"], "--draft",
                                   drafts[name]["draftId"], "--purpose", "Invoicing"))
            for name in (CUSTOMER, ORDERS)}
    after = preview(run_cli, "reader", max(sent.values()))
    require(findings(after) == findings(before), "A proposal must change no finding")
    pending = {row["edge"]["dataset"]["name"]: row["pendingProposals"] for row in after["rows"]}
    require(all(len(items) == 1 and items[0]["origin"] == {"kind": "evidence", "reportId": report["reportId"],
                                                            "draftId": drafts[name]["draftId"]}
                for name, items in pending.items()),
            f"Each flow must show its proposal awaiting the provider: {pending}")
    print("   The steward proposed both drafts with a purpose. The findings didn't change, and each flow shows its "
          "proposal awaiting the provider.")

    activated = run_cli("provider", "agreement", "activate", "--agreement-id", proposal["agreementId"], "--revision-id",
                        proposal["revisionId"], "--effective-at", proposal["validFrom"])
    rows = {row["edge"]["dataset"]["name"]: row for row in preview(run_cli, "reader", activated["checkpoint"])["rows"]}
    require(rows[CUSTOMER]["primary"] == "governed_flow" and rows[CUSTOMER]["activeAgreement"]["origin"] == {
        "kind": "evidence", "reportId": report["reportId"], "draftId": customer["draftId"]},
            f"The activation must govern the customer flow, and say it was drafted from evidence: {rows[CUSTOMER]}")
    agreement = run_cli("reader", "agreement", "show", proposal["agreementId"], "--min-checkpoint",
                        str(activated["checkpoint"]))
    [revision] = agreement["revisions"]
    origin = revision.get("origin", {})
    require(origin.get("kind") == "evidence" and origin.get("draftId") == customer["draftId"]
            and origin.get("draft", {}).get("proposal") == proposal,
            f"The agreement must keep the draft it was made from: {origin}")
    print(f"   The CRM team activated {proposal['agreementId']}, which governs the customer flow and keeps the draft it "
          "was made from.")
    return proposal, activated["checkpoint"]


def imports(directory, run_cli):
    """AC-31 through the CLI. Returns the last checkpoint."""
    usage = {"dataUsageAgreementSpecification": "0.0.1", "id": "billing-crm-customers",
             "info": {"purpose": "invoicing", "status": "approved", "startDate": "2026-11-01", "endDate": "2027-10-31"},
             "provider": {"teamId": "crm-team", "dataProductId": "crm", "outputPortId": "customers",
                          "dataContractId": "crm-customer"},
             "consumer": {"teamId": "billing-team", "dataProductId": "billing"}}
    usage_file = directory / "billing-crm-customers.duas.json"
    usage_file.write_text(json.dumps(usage, indent=2) + "\n", encoding="utf-8")
    product_file = directory / "billing.odps.yaml"
    product_file.write_text(
        "apiVersion: v1.1.0\nkind: DataProduct\nid: billing\nversion: 1.0.0\nstatus: active\n"
        "description:\n  purpose: Invoicing customers\ninputPorts:\n"
        "  - name: customers\n    version: 2.1.0\n    contractId: crm-customer\n"
        "  - name: rates\n    version: 1.0.0\n    contractId: fx-rates\n", encoding="utf-8")

    def run_import(path, kind):
        return run_cli("steward", "agreement", "import", str(path), "--format", kind, "--consumer", BILLING)

    usage_receipt, product_receipt = run_import(usage_file, "duas"), run_import(product_file, "odps")
    require([item["resourceId"] for item in usage_receipt["proposals"]] == ["duas:billing-crm-customers"]
            and [item["resourceId"] for item in product_receipt["proposals"]] == ["odps:billing:customers"]
            and [(item["item"], item["reasonCode"]) for item in product_receipt["notProposed"]] == [
                ({"inputPort": "rates"}, "contract_not_registered")],
            f"The usage agreement and the port with a contract must become proposals: {usage_receipt} {product_receipt}")
    for receipt, path in ((usage_receipt, usage_file), (product_receipt, product_file)):
        [proposed] = receipt["proposals"]
        agreement = run_cli("reader", "agreement", "show", proposed["resourceId"], "--min-checkpoint",
                            str(proposed["checkpoint"]))
        origin = agreement["revisions"][0]["origin"]
        expected = f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
        require(origin["kind"] == "import" and origin["digest"] == expected,
                f"Each proposal must carry its document's digest: {origin}")
    print("   The usage agreement and the product's customers port became proposals that carry their documents' "
          "digests. The rates port is listed: contract_not_registered.")

    require((run_import(usage_file, "duas"), run_import(product_file, "odps")) == (usage_receipt, product_receipt),
            "Importing both again must return the original receipts")
    changed = directory / "changed.duas.json"
    changed.write_text(json.dumps({**usage, "info": {**usage["info"], "purpose": "invoicing and dunning"}}),
                       encoding="utf-8")
    refused = run_cli("steward", "agreement", "import", str(changed), "--format", "duas", "--consumer", BILLING,
                      succeeds=False)
    require(refused["code"] == "import_conflict", f"A changed document must be refused: {refused}")
    print("   Importing both again returned the original receipts, and the changed usage agreement was refused: "
          "import_conflict.")
    return product_receipt["proposals"][-1]["checkpoint"]


def smoke(dsn, marquez_url=None, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    if marquez_url:
        marquez_url = marquez_url.rstrip("/")
        wait_until_ready(marquez_url, 180)
    # Marquez keeps every event it is sent, so each check's jobs get a namespace of their own.
    jobs = f"billing-airflow-{uuid4().hex[:8]}"
    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m12-") as temp:
        directory = Path(temp)
        auth_file = directory / "auth.json"
        headers = build_auth_file(auth_file, PRINCIPALS)
        saved = directory / "saved"
        server = partial(running_service, schema, auth_file, directory / "uvicorn.log")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            scene("1. From only a source to registered endpoints (AC-29)")
            last, events = onboard(directory, client, headers, run_cli, jobs, saved, marquez_url)
            live_graph = graph(run_cli, last)

            scene("2. Backfill the same period from Marquez into a second deployment (AC-29)")
            if marquez_url:
                backfill(dsn, directory, auth_file, saved, (schema, run_cli, live_graph), jobs, marquez_url)
            else:
                print("   Skipped: give --marquez-url to check the backfill against Marquez 0.50.0.")

            scene("3. Draft agreements for the undeclared flows, propose both and activate one (AC-30)")
            proposal, last = draft_and_activate(directory, run_cli, last)

            scene("4. Import a usage agreement and a data product (AC-31)")
            last = max(last, imports(directory, run_cli))

            scene("5. Every flow governed or awaiting its provider, after reduction, rebuild and restart")
            issued = run_cli("issuer", "report", "issue", "--at", REPORT_END, "--environment", "production",
                             "--min-checkpoint", str(last))
            final = run_cli("reader", "report", "show", issued["reportId"])
            require(all(row["primary"] == "governed_flow" or row.get("pendingProposals") for row in final["rows"]),
                    f"Every flow must be governed or await its provider: {findings(final)}")
            agreements = {name: run_cli("reader", "agreement", "show", name) for name in
                          (proposal["agreementId"], "duas:billing-crm-customers", "odps:billing:customers")}
            require(not any(path.suffix != ".json" for path in saved.iterdir()), "Only command files are saved")
            reduced = run_cli("maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
            require(reduced["removed"] >= len(events), f"Raw reduction removed only {reduced['removed']} bodies")
            require(run_cli("maintainer", "operator", "rebuild")["matchesActive"], "The rebuilt projection differs")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            require(run_cli("reader", "report", "show", issued["reportId"]) == final, "The issued report changed")
            require(without_ids(preview(run_cli, "reader", final["checkpoint"])) == without_ids(final),
                    "Evaluating the report again after reduction, rebuild and restart gave a different report")
            require({name: run_cli("reader", "agreement", "show", name) for name in agreements} == agreements,
                    "An agreement or its origin changed after reduction, rebuild and restart")
            for row in final["rows"]:
                awaiting = ", ".join(item["agreementId"] for item in row.get("pendingProposals", []))
                print(f"   {row['edge']['dataset']['name']}: {row['primary']}" + (f", awaiting {awaiting}" if awaiting
                                                                                  else ""))
            print(f"   Raw reduction, rebuild and restart left report {issued['reportId']}, the agreements and their "
                  "origins unchanged.")
    print("\nM12 onboarding check passed. The temporary services, credentials and schemas were removed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--marquez-url", help="A local Marquez 0.50.0, such as http://127.0.0.1:55000, for the backfill")
    parser.add_argument("--pause", action="store_true", help="Wait for Enter before each scene")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    try:
        smoke(os.environ["GLINEAGE_TEST_DSN"], args.marquez_url, args.pause)
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nCheck stopped.\n")
