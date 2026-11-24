"""Present the M3 workflow using synthetic evidence and a temporary GLineage service."""

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from functools import partial
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from psycopg.types.json import Jsonb

from check_m1 import LINEAGE, build_auth_file, running_service, test_schema
from check_m2 import cli, command_file
from glineage.auth import Actor
from glineage.contracts import FACET_SCHEMA, RUN_SCHEMA_URL
from glineage.storage import Store, _append, _head


DAY = "2026-11-23"
WAREHOUSE = "warehouse://demo"
JOBS = "demo-m3"
CRM = "store://crm"
OLD_CRM = "store://old-crm"
BILLING = "app://billing"
ANALYTICS = "store://analytics"
RELAY = "app://relay-a"
FILTER = "store://filter-rules"
CUSTOMERS = "crm.customers"
INVOICES = "crm.invoice_events"
STAGED = "relay.customers"
FILTER_RULES = "filters.active_customers"
TYPO = "legacy.customer_exprots"
CORRECTED = "legacy.customer_exports"
PRODUCER = "https://glineage.example/demo"
REGISTRY = "/api/v1/registry/commands"


def utc(time):
    return f"{DAY}T{time}:00Z"


def require(condition, result):
    if not condition:
        raise RuntimeError(f"Unexpected demo result for {result}")


def facet(schema, **properties):
    return {"_producer": PRODUCER, "_schemaURL": schema, **properties}


def dataset(name, *, output=False, delivery_id=None, period=None, claim=None, column_lineage=None):
    item = {"namespace": WAREHOUSE, "name": name}
    if column_lineage is not None:
        direct, *indirect = column_lineage
        item["facets"] = {"columnLineage": facet(
            "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json",
            fields={"customer_id": {"inputFields": [column(direct, "DIRECT")]}},
            dataset=[column(dependency, "INDIRECT") for dependency in indirect],
        )}
    side = "Output" if output else "Input"
    activity = {}
    base = FACET_SCHEMA["$id"]
    if delivery_id or period:
        activity["glineage_share"] = facet(f"{base}#/$defs/GlineageShare{side}DatasetFacet", purpose="demo")
        if delivery_id:
            activity["glineage_share"]["deliveryId"] = delivery_id
        if period:
            activity["glineage_share"]["period"] = dict(zip(("start", "end"), period, strict=True))
    if claim:
        activity["glineage_agreement"] = facet(f"{base}#/$defs/GlineageAgreement{side}DatasetFacet", agreementId=claim)
    if activity:
        item[side.lower() + "Facets"] = activity
    return item


def column(name, kind):
    return {"namespace": WAREHOUSE, "name": name, "field": "customer_id", "transformations": [{"type": kind}]}


def event(time, kind, job, run=None, *, inputs=(), outputs=()):
    return {
        "schemaURL": RUN_SCHEMA_URL, "producer": PRODUCER, "eventType": kind, "eventTime": utc(time),
        "run": {"runId": run or str(uuid4())}, "job": {"namespace": JOBS, "name": job},
        "inputs": list(inputs), "outputs": list(outputs),
    }


class Demo:
    def __init__(self, client, headers, directory):
        self.client, self.headers, self.directory = client, headers, directory
        self.cli = partial(cli, client, directory / "auth.json")

    def post(self, path, actor, expected=201, **body):
        response = self.client.post(path, headers=self.headers[actor], **body)
        if response.status_code != expected:
            raise RuntimeError(f"{path} returned HTTP {response.status_code}, expected {expected}: {response.text}")
        return response.json()

    def ingest(self, update, expected=201):
        return self.post(LINEAGE, "producer", expected, json=update)

    def graph(self, collection, receipt):
        return self.cli("reader", "graph", collection, "--min-checkpoint", str(receipt["checkpoint"]))

    def evidence(self, receipt):
        return self.cli("reader", "evidence", "show", receipt["receiptId"])

    def register(self, kind, identifier, **data):
        return self.post(REGISTRY, "operator", json={"version": 1, "commandId": identifier, "kind": kind, "data": data})

    def agreement(self, action, data, identifier):
        filename = command_file(self.directory, f"{action}_agreement", data, identifier)
        return self.cli("crm-steward", "agreement", action, filename)

    def propose(self, name, revision, provider, consumer, selected):
        return self.agreement("propose", {
            "agreementId": name, "revisionId": revision, "providerId": provider, "consumerId": consumer,
            "purpose": "Review approved customer and billing data movement",
            "validFrom": utc("09:00"), "selectors": [{"namespace": WAREHOUSE, "name": selected}],
        }, f"propose-{name}-{revision}")

    def correct(self, target, identifier, reason, replacement=None):
        body = {"commandId": identifier, "supersedesReceiptId": target["receiptId"],
                "action": "replace" if replacement else "withdraw", "reason": reason}
        if replacement:
            body["replacement"] = replacement
        file = self.directory / f"{identifier}.json"
        file.write_text(json.dumps(body), encoding="utf-8")
        return self.cli("maintainer", "evidence", "correct", str(file)), file

    def preview(self, receipt):
        return self.cli("reader", "report", "preview", "--at", utc("12:00"),
                        "--min-checkpoint", str(receipt["checkpoint"]))

    def quarantine(self, receipt):
        path = f"/api/v1/operator/diagnostics/{receipt['receiptId']}"
        return self.client.get(path, headers=self.headers["maintainer"]).raise_for_status().json()


def configure(demo):
    for identity, kind, party, transit in (
        (CRM, "data_store", "crm-team", False), (OLD_CRM, "data_store", "crm-team", False),
        (BILLING, "application", "billing-team", False), (ANALYTICS, "data_store", "analytics-team", False),
        (FILTER, "data_store", "analytics-team", False), (RELAY, "application", "analytics-team", True),
        ("app://relay-b", "application", "analytics-team", True),
    ):
        demo.register("register_endpoint", f"endpoint-{identity}", endpointId=identity, endpointType=kind,
                      partyId=party, environment="production", transit=transit)
    for name, target in (("crm.*", CRM), (FILTER_RULES, FILTER), (STAGED, RELAY), ("analytics.*", ANALYTICS)):
        demo.register("register_mapping", f"dataset-{name}", entityKind="dataset", name=name,
                      namespace=WAREHOUSE, endpointId=target)
    for name, target in (("billing-batch", BILLING), ("billing-stream", BILLING),
                         ("relay-a", RELAY), ("relay-b", "app://relay-b")):
        policy = {"processingType": "streaming", "requireDeliveryMarker": True} if name == "billing-stream" else {}
        demo.register("register_mapping", f"job-{name}", entityKind="job", name=name,
                      namespace=JOBS, endpointId=target, **policy)
    demo.register("register_source", "demo-source", sourceId="airflow-fixture", environment="production",
                  jobScopes=[{"namespace": JOBS, "name": "*"}])


def batch(demo):
    run = str(uuid4())
    completed = demo.ingest(event("09:05", "COMPLETE", "billing-batch", run))
    before = demo.graph("observations", completed)["items"]
    start = event("09:00", "START", "billing-batch", run, inputs=[dataset(TYPO)])
    accepted = demo.ingest(start)
    after = demo.graph("observations", accepted)["items"]
    require(len(before) == 0 and len(after) == 1, "batch observation count after late details")
    observation, = after
    require(observation["eventTime"] == utc("09:05"), "batch movement time")
    require(observation["receipts"] == [completed["receiptId"], accepted["receiptId"]], "batch evidence")
    require(demo.ingest(start, 200) == accepted, "identical source retry")
    print(f"   Deliveries visible before and after late details    {len(before)} → {len(after)}")
    print(f"   Delivery time                                      {observation['eventTime'][11:16]} UTC")
    print(f"   Duplicate received the same evidence ID             {accepted['receiptId']}")
    return start, accepted


def streaming(demo):
    agreement = "crm-billing"
    demo.propose(agreement, "v1", CRM, BILLING, INVOICES)
    demo.agreement("activate", {"agreementId": agreement, "revisionId": "v1", "effectiveAt": utc("09:00")}, "activate-billing")
    demo.propose(agreement, "v2", CRM, BILLING, INVOICES)
    demo.agreement("amend", {
        "agreementId": agreement, "revisionId": "v2", "effectiveAt": utc("10:30"),
        "expectedPredecessorRevisionId": "v1",
    }, "amend-billing")

    run = str(uuid4())
    send = partial(event, job="billing-stream", run=run)
    for time in ("10:15", "10:16"):
        demo.ingest(send(time, "RUNNING", inputs=[dataset(INVOICES, delivery_id="invoice-pack")]))
    for time, period in (("10:40", (utc("10:20"), utc("10:40"))),
                         ("10:41", (f"{DAY}T11:20:00+01:00", utc("10:40")))):
        demo.ingest(send(time, "RUNNING", inputs=[dataset(INVOICES, period=period)]))
    metadata = demo.ingest(send("10:45", "COMPLETE"))
    first = [item for item in demo.graph("observations", metadata)["items"] if item["runId"] == run]
    require([item["eventTime"] for item in first] == [utc("10:15"), utc("10:40")]
            and all(len(item["receipts"]) == 2 for item in first), "stream retry, period and metadata-only completion")
    final = demo.ingest(event("10:50", "COMPLETE", "billing-stream", inputs=[dataset(INVOICES, delivery_id="final-pack")]))
    row = next(row for row in demo.preview(final)["rows"] if row["edge"]["dataset"]["name"] == INVOICES)
    observations = row["observations"]
    require([item["eventTime"] for item in observations] == [utc("10:15"), utc("10:40"), utc("10:50")],
            "new final delivery")
    measured = observations[1]
    boundary, = measured["periodAuthorityChanges"]
    require(boundary["at"] == utc("10:30") and boundary["previous"]["revisionId"] == "v1"
            and boundary["next"]["revisionId"] == measured["agreement"]["revisionId"] == "v2", "agreement change in period")
    print(f"   Four stream updates and a metadata-only completion  {len(first)} deliveries")
    print(f"   After a separately identified final delivery        {len(observations)} deliveries")
    print(f"   Period crossed an agreement revision at             {boundary['at'][11:16]} UTC")
    print(f"   Agreement used for the 10:40 delivery               {measured['agreement']['revisionId']}")


def transit(demo):
    agreement = "crm-analytics"
    demo.propose(agreement, "v1", CRM, ANALYTICS, CUSTOMERS)
    demo.agreement("activate", {"agreementId": agreement, "revisionId": "v1", "effectiveAt": utc("09:00")}, "activate-analytics")
    demo.ingest(event("11:05", "COMPLETE", "relay-a",
                      inputs=[dataset(CUSTOMERS, claim=agreement), dataset(FILTER_RULES)],
                      outputs=[dataset(STAGED, output=True, delivery_id="publish-1", claim="relay-internal",
                                       column_lineage=(CUSTOMERS, FILTER_RULES))]))

    def downstream(time, delivery_id, typed=True):
        return demo.ingest(event(time, "COMPLETE", "relay-b",
            inputs=[dataset(STAGED, delivery_id=delivery_id)],
            outputs=[dataset(f"analytics.customers.{form}", output=True, delivery_id=f"export-{time}",
                             claim=agreement, column_lineage=(STAGED,) if typed else None) for form in ("csv", "json")],
        ))

    missing_id = downstream("11:10", None)
    before = [item for item in demo.graph("edges", missing_id)["items"] if item["consumerId"] == ANALYTICS]
    inferred = [item for item in demo.graph("observations", missing_id)["items"] if item["edge"]["consumerId"] == ANALYTICS]
    require(before == [] and [item["strength"] for item in inferred] == ["inferred"], "inferred missing handoff")
    downstream("11:15", "publish-1")
    downstream("11:16", "publish-1", typed=False)
    mismatch = downstream("11:17", "another-delivery")
    candidates = [item for item in demo.graph("observations", mismatch)["items"] if item["edge"]["consumerId"] == ANALYTICS]
    counts = Counter(item["strength"] for item in candidates)
    require(counts == {"confirmed": 1, "inferred": 2}, "transit evidence classes")
    confirmed = next(item for item in candidates if item["strength"] == "confirmed")
    forms = [item["dataset"]["name"] for item in confirmed["deliveredForms"]]
    require(forms == ["analytics.customers.csv", "analytics.customers.json"], "grouped export formats")
    first_leg = confirmed["transitPaths"][0]["legs"][0]
    require(first_leg["indirectDependencies"][0]["dataset"]["name"] == FILTER_RULES
            and first_leg["output"]["claim"]["agreementId"] == "relay-internal", "intermediate provenance")
    diagnostics = demo.graph("diagnostics", mismatch)["items"]
    require(any(item["code"] == "transit_delivery_id_conflict" for item in diagnostics), "conflicting transit delivery IDs")
    row = next(row for row in demo.preview(mismatch)["rows"] if row["edge"]["consumerId"] == ANALYTICS)
    reviewed, = row["observations"]
    require(reviewed["claimStatus"] == "matched" and row["primary"] == "governed_flow", "end-to-end agreement claim")
    print(f"   With a missing handoff ID                           {len(inferred)} inferred, {len(before)} confirmed")
    print(f"   Across all four handoff examples                    {counts['confirmed']} confirmed, {counts['inferred']} inferred, 1 excluded")
    print(f"   Formats in the one confirmed delivery              {', '.join(forms)}")
    print("   Filter dependency and relay claim                 Retained as supporting detail")
    print(f"   Report lists one delivery under                     {reviewed['claim']['agreementId']}")


def corrections(demo, start, original):
    replacement = deepcopy(start)
    replacement["inputs"][0]["name"] = CORRECTED
    conflict = demo.ingest(replacement, 409)
    require(conflict["code"] == "event_conflict", "conflicting source submission")
    aborted = demo.ingest(event("09:06", "ABORT", "billing-batch", start["run"]["runId"]))
    items = demo.graph("observations", aborted)["items"]
    require(all(item["runId"] != start["run"]["runId"] for item in items), "batch terminal conflict")
    denied = demo.post("/api/v1/operator/event-corrections", "producer", 403, json={
        "commandId": "unscoped", "action": "withdraw", "reason": "Unauthorized attempt", "supersedesReceiptId": aborted["receiptId"],
    })
    require(denied["code"] == "forbidden", "operator-only authorization")
    withdrawn, _ = demo.correct(aborted, "withdraw-abort", "Source owner confirmed an erroneous abort message")
    require(any(item["runId"] == start["run"]["runId"] for item in demo.graph("observations", withdrawn)["items"]),
            "movement restored after withdrawal")
    corrected, file = demo.correct(original, "correct-export-name", "Source owner confirmed the published dataset name", replacement)
    require(demo.cli("maintainer", "evidence", "correct", str(file)) == corrected, "correction retry")
    evidence = demo.evidence(corrected)
    recorded = demo.evidence(original)
    require(evidence["correction"]["supersedesReceiptId"] == original["receiptId"]
            and evidence["normalized"]["inputs"][0]["name"] == CORRECTED
            and recorded["normalized"]["inputs"][0]["name"] == TYPO, "original and corrected evidence")
    malformed = demo.post(LINEAGE, "producer", 400, content=b"synthetic unreadable source payload")
    require(malformed["code"] == "malformed_event", "quarantine diagnostic")
    print("   Producer resubmitted conflicting facts              Rejected")
    print(f"   Unreadable submission                              Recorded as {malformed['code']}")
    print("   Completion and abort on the same run               Movement suspended until operator withdrawal")
    print(f"   Dataset in original and corrected evidence          {TYPO} → {CORRECTED}")
    print(f"   Original and correction evidence IDs                {original['receiptId']} / {corrected['receiptId']}")
    return admitted_dataset_endpoint(evidence), corrected, conflict, malformed


def admitted_dataset_endpoint(evidence):
    return evidence["admission"]["datasets"][0]["endpoint"]["endpointId"]


def aliases(demo, identity, corrected):
    conflict_name = "old-crm-billing"
    demo.propose(conflict_name, "v1", OLD_CRM, BILLING, INVOICES)
    demo.agreement("activate", {"agreementId": conflict_name, "revisionId": "v1", "effectiveAt": utc("09:00")}, "activate-old-crm")
    forbidden_file = command_file(demo.directory, "set_alias", {"fromEndpointId": OLD_CRM, "toEndpointId": CRM}, "alias-old-crm")
    denied = demo.cli("operator", "endpoint", "alias", forbidden_file, succeeds=False)
    require(denied["code"] == "agreement_overlap", "alias overlap protection")
    before = next(item for item in demo.graph("observations", corrected)["items"] if item["edge"]["dataset"]["name"] == CORRECTED)
    filename = command_file(demo.directory, "set_alias", {"fromEndpointId": identity, "toEndpointId": CRM}, "alias-legacy")
    receipt = demo.cli("operator", "endpoint", "alias", filename)
    after = next(item for item in demo.graph("observations", receipt)["items"] if item["edge"]["dataset"]["name"] == CORRECTED)
    original = demo.evidence(corrected)
    require(before["edge"]["providerId"] == identity and after["edge"]["providerId"] == CRM
            and before["receipts"] == after["receipts"] and admitted_dataset_endpoint(original) == identity,
            "aliased movement and original identity")
    print(f"   Source shown for {CORRECTED:<33} Unregistered identity → CRM")
    print(f"   Evidence ID after alias                             {corrected['receiptId']}")
    print(f"   Alias that would overlap agreements                Blocked by {denied['conflictingAgreementId']}")


def seed_demo_gap(store):
    # M3 can replay fixture gap records. The monitoring write API belongs to M4.
    data = {"sourceId": "airflow-fixture", "scopeId": "demo-replay-only",
            "interval": {"start": utc("11:30"), "end": utc("11:45")},
            "status": "unresolved", "reason": "Synthetic missing delivery for replay demonstration"}
    with store.connect() as connection, connection.cursor() as cursor:
        _head(cursor)
        receipt = _append(cursor, Actor("demo-gap-fixture", frozenset(), "airflow-fixture"),
                          datetime.now(timezone.utc), "coverage_gap", Jsonb(data))
    return receipt, data


def present(dsn, pause):
    def section(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    print("GLineage M3  |  Customer data from CRM to Billing and Analytics", flush=True)
    print("This rehearsal uses fictional records in a temporary database schema.", flush=True)
    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m3-demo-") as workspace:
        directory = Path(workspace)
        auth = build_auth_file(directory / "auth.json", {
            "crm-steward": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
            "issuer": {"permissions": ["report:issue"]},
            "maintainer": {"permissions": ["evidence:correct", "evidence:retain", "projection:rebuild", "diagnostics:read"]},
        })
        server = partial(running_service, schema, directory / "auth.json", directory / "service.log", settings={
            "GLINEAGE_DEFAULT_ENVIRONMENT": "production", "GLINEAGE_TRANSIT_WINDOW_SECONDS": "86400",
            "GLINEAGE_MAX_EVENT_BYTES": "2097152",
        })
        store = Store(schema)
        with server() as (client, _):
            demo = Demo(client, auth, directory)
            configure(demo)

            section("1. Late information completes the batch record")
            start, original = batch(demo)
            section("2. Billing counts distinct deliveries")
            streaming(demo)
            section("3. Analytics reviews confirmed and possible transfers")
            print("   Delivery route                                     CRM → Relay A → Relay B → Analytics")
            transit(demo)

            issued = demo.cli("issuer", "report", "issue", "--at", utc("12:00"))
            historical = demo.cli("reader", "report", "show", issued["reportId"])
            section("4. An operator corrects evidence and records why")
            identity, corrected, conflict, malformed = corrections(demo, start, original)
            section("5. The corrected delivery is linked to CRM")
            aliases(demo, identity, corrected)

            section("6. Evidence survives raw expiration, rebuild and restart")
            gap, gap_data = seed_demo_gap(store)
            graph = demo.graph("observations", gap)
            # Raw expiration removes the submitted originals. The normalized evidence must not change.
            evidence = [{key: value for key, value in demo.evidence(receipt).items() if key != "original"}
                        for receipt in (original, corrected)]
            require(all("rawPayload" in demo.quarantine(receipt) for receipt in (conflict, malformed)),
                    "original diagnostic bodies")
            removal = demo.cli("maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
            require(removal["removed"] > 0, "raw retention")
            rebuilt = demo.cli("maintainer", "operator", "rebuild")
            require(rebuilt["matchesActive"] and rebuilt["checkpoint"] == graph["checkpoint"], "same-checkpoint replay")

        with server() as (client, _):
            demo = Demo(client, auth, directory)
            require(demo.graph("observations", gap) == graph, "observations after restart")
            require([demo.evidence(receipt) for receipt in (original, corrected)] == evidence, "normalized evidence after restart")
            require(demo.cli("reader", "report", "show", issued["reportId"]) == historical, "issued report after restart")
            for receipt, code in ((conflict, "event_conflict"), (malformed, "malformed_event")):
                saved = demo.quarantine(receipt)
                require(saved["code"] == code and "rawPayload" not in saved, "retained diagnostic reasons")
            with store.connect() as connection:
                stored = connection.execute("SELECT data FROM projection_gap WHERE position = %s",
                                            (gap["checkpoint"],)).fetchone()
                require(stored == {"data": gap_data}, "unresolved demo gap after restart")
            print(f"   Original request bodies expired                   {removal['removed']}")
            print(f"   Rebuilt graph matched at record number              {rebuilt['checkpoint']}")
            print(f"   Previously issued report retrieved                 {issued['reportId']}")
            print("   After restart                                      Same graph and evidence IDs, diagnostic reasons and demo gap")

    print("\nDemo complete. The temporary service, credentials and schema are removed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause", action="store_true", help="Wait for Enter before each scene")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    try:
        present(os.environ["GLINEAGE_TEST_DSN"], args.pause)
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nDemo stopped.\n")
