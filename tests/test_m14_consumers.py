"""M14 step 2: the consumer register for a dataset, an endpoint as provider or consumer, and a contract."""

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage import query
from test_m1_service import END, REPORT, Harness, authentication, endpoint, mapping, register_source
from test_m3_service import JOBS, NAMESPACE, data, event, facet, ingest, output
from test_m4_service import COVERAGE, command
from test_m10_read_apis import validate
from test_m14_filtered_reads import (
    BILLING, CUSTOMER, ENTRY, LEDGER, ORDER, PRINCIPALS, PROVIDER, REPORTING, agree, configure, identity, observe_graph,
    read, read_by, register_contract, send,
)


pytestmark = pytest.mark.integration
CONSUMERS = "/api/v1/consumers"
AUDIT = "app://audit"
ANALYTICS = "store://analytics"
ARCHIVE = "store://archive"
LINEAGE = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
SCHEMA = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json"
STATISTICS = "https://openlineage.io/spec/facets/1-0-2/InputStatisticsInputDatasetFacet.json"


@pytest.fixture
def service(empty_schema):
    auth = authentication({**PRINCIPALS, "monitor": {"permissions": ["coverage:write"], "sourceId": "airflow-fixture"},
                           "reporting": {"permissions": ["agreement:write"], "partyIds": ["reporting-team"]},
                           "exporter": {"permissions": ["graph:read", "register:export"]}})
    harness = Harness(empty_schema, auth, contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        configure(harness)
        harness.register("register_endpoint", endpoint(AUDIT, "application", partyId="audit-team"))
        # The consumers' jobs write on their own endpoints, so their outputs' lineage shows what they read.
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "billing.*", BILLING))
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "reporting.*", REPORTING))
        harness.advance()
        yield harness


def consumers(service, expect=200, **params):
    service.advance()
    return read(service, CONSUMERS, expect, **params)


def by_consumer(register):
    return {item["edge"]["consumerId"]: item for item in register["items"]}


def lineage(*fields, output_name="billing.invoice"):
    """An output whose column lineage maps each of its fields to one field of the customer table."""
    mapped = {f"out_{field}": {"inputFields": [{"namespace": NAMESPACE, "name": CUSTOMER, "field": field,
                                                "transformations": [{"type": "DIRECT"}]}]} for field in fields}
    return output(output_name, pair={"columnLineage": facet(LINEAGE, fields=mapped, dataset=[])})


def read_with_lineage(service, job, at, *fields, dataset=CUSTOMER, schema=None, rows=None):
    item = data(dataset)
    if schema is not None:
        item["facets"] = {"schema": facet(SCHEMA, fields=[{"name": name, "type": "text"} for name in schema])}
    if rows is not None:
        item["inputFacets"] = {"inputStatistics": facet(STATISTICS, rowCount=rows)}
    outputs = [lineage(*fields, output_name=f"{job}.out")] if fields else []
    return ingest(service, event(at, job=job, inputs=[item], outputs=outputs))


def test_one_read_answers_who_consumes_a_dataset_what_an_endpoint_provides_and_what_it_depends_on(service,
                                                                                                   openapi_contract):
    observe_graph(service)
    # An agreement names an edge that hasn't moved, so it is a row too.
    agree(service, "audit-customers", AUDIT, [CUSTOMER])
    register = consumers(service, namespace=NAMESPACE, name=CUSTOMER)
    validate(openapi_contract, CONSUMERS, register)
    assert register["subject"]["kind"] == "dataset" and register["count"] == 3
    assert [(item["edge"]["consumerId"], item["evidence"]) for item in register["items"]] == [
        (AUDIT, "declared"), (BILLING, "confirmed"), (REPORTING, "confirmed")]
    assert register["subject"]["providers"] == [{"providerId": PROVIDER, "classification": {"rank": 0, "source": "none"}}]
    audit = register["items"][0]
    assert audit["agreement"]["status"] == "active" and "firstEventTime" not in audit["movement"]
    assert audit["provider"] == {"endpointId": PROVIDER, "environment": "production", "registered": True,
                                 "endpointType": "data_store", "partyId": "crm-team", "transit": False}

    provides = consumers(service, endpointId=PROVIDER, role="provider")
    validate(openapi_contract, CONSUMERS, provides)
    assert provides["subject"]["endpoint"]["partyId"] == "crm-team"
    assert [(item["edge"]["consumerId"], item["edge"]["dataset"]["name"]) for item in provides["items"]] == [
        (AUDIT, CUSTOMER), (BILLING, CUSTOMER), (BILLING, ORDER), (REPORTING, CUSTOMER)]
    depends = consumers(service, endpointId=REPORTING, role="consumer")
    assert [(item["edge"]["providerId"], item["edge"]["dataset"]["name"]) for item in depends["items"]] == [
        (PROVIDER, CUSTOMER), (LEDGER, ENTRY)]
    # A dataset's register can be narrowed to one provider.
    assert consumers(service, namespace=NAMESPACE, name=ENTRY, providerId=PROVIDER)["count"] == 0
    assert consumers(service, namespace=NAMESPACE, name=ENTRY, providerId=LEDGER)["count"] == 1


def test_a_contract_s_register_lists_the_edges_of_the_datasets_it_describes_and_those_its_agreements_name(service):
    observe_graph(service)
    register_contract(service, "crm-customer", "1.0.0", [("customers", identity(CUSTOMER), [])])
    # A data sharing agreement is cited by reference: it has no registered versions.
    agree(service, "billing-orders", BILLING, [ORDER],
          contractRefs=[{"type": "custom", "id": "dsa-42", "version": "2026-01", "location": "https://example.com/dsa-42",
                         "digest": "sha256:" + "a" * 64}])
    register = consumers(service, providerId=PROVIDER, type="GLINEAGE-TEST", id="crm-customer")
    assert register["subject"]["registeredVersions"] == ["1.0.0"]
    assert register["subject"]["datasets"] == [{"dataset": identity(CUSTOMER), "contractDatasets": [
        {"version": "1.0.0", "contractDataset": "customers", "join": "derived"}]}]
    assert [item["edge"]["consumerId"] for item in register["items"]] == [BILLING, REPORTING]
    document = consumers(service, providerId=PROVIDER, type="custom", id="dsa-42")
    assert [(item["edge"]["consumerId"], item["edge"]["dataset"]["name"]) for item in document["items"]] == [
        (BILLING, ORDER)]
    pin, = document["items"][0]["contractPins"]
    assert pin == {"type": "custom", "id": "dsa-42", "version": "2026-01", "location": "https://example.com/dsa-42",
                   "digest": "sha256:" + "a" * 64, "status": "by_reference", "registeredVersions": []}


def test_the_agreement_is_the_revision_that_decides_the_edge_at_the_time_read(service):
    observe_graph(service)
    agree(service, "billing-customers", BILLING, [CUSTOMER], purpose="invoicing")
    agree(service, "reporting-customers", REPORTING, [CUSTOMER])
    send(service, "terminate_agreement", {"agreementId": "reporting-customers", "revisionId": "v1",
                                          "effectiveAt": "2026-11-23T10:30:00Z"})
    agree(service, "reporting-entries", REPORTING, [ENTRY], providerId=LEDGER, activate=False, actor="reporting")
    rows = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER))
    billing, reporting = rows[BILLING]["agreement"], rows[REPORTING]["agreement"]
    assert (billing["status"], billing["purpose"], billing["effectiveFrom"]) == ("active", "invoicing",
                                                                                 "2026-11-23T09:00:00Z")
    assert (reporting["status"], reporting["effectiveTo"]) == ("terminated", "2026-11-23T10:30:00Z")
    # Before the termination, the same revision was active.
    earlier = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER, at="2026-11-23T10:20:00Z"))
    assert earlier[REPORTING]["agreement"]["status"] == "active"
    # An edge with only a proposal has no agreement, and lists the proposal that awaits it.
    entries, = consumers(service, namespace=NAMESPACE, name=ENTRY)["items"]
    assert entries["agreement"] is None
    assert [item["agreementId"] for item in entries["pendingProposals"]] == ["reporting-entries"]


def test_each_contract_pin_has_its_status(service):
    observe_graph(service)
    for version in ("1.0.0", "1.1.0"):
        register_contract(service, "crm-customer", version, [("customers", identity(CUSTOMER), [])])
    pins = [{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "1.0.0"},
            {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "9.9.9"},
            {"type": "GLINEAGE-TEST", "id": "crm-customer", "versionRange": {"min": "1.0.0", "max": "1.9.9"}}]
    agree(service, "billing-customers", BILLING, [CUSTOMER], contractRefs=pins)
    send(service, "supersede_contract_version", {"providerId": PROVIDER, "type": "GLINEAGE-TEST", "id": "crm-customer",
                                                 "version": "1.0.0", "effectiveAt": "2026-11-23T11:00:00Z"})
    found = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER))[BILLING]["contractPins"]
    assert [(item.get("version") or item["versionRange"]["max"], item["status"], item["registeredVersions"])
            for item in found] == [("1.0.0", "superseded", ["1.0.0"]), ("9.9.9", "unregistered", []),
                                   ("1.9.9", "range", ["1.1.0", "1.0.0"])]
    assert found[0]["supersession"]["effectiveAt"] == "2026-11-23T11:00:00Z"
    assert found[2]["supersededVersions"] == ["1.0.0"]
    # Before the supersession took effect, the literal pin was current.
    earlier = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER, at="2026-11-23T10:59:00Z"))
    assert earlier[BILLING]["contractPins"][0]["status"] == "current"


def test_movement_counts_the_period_and_first_and_last_come_from_all_history(service):
    for at, rows in (("2026-11-10T10:00:00Z", 100), ("2026-11-20T10:00:00Z", 110), ("2026-11-21T10:00:00Z", 130),
                     ("2026-11-22T10:00:00Z", 120), ("2026-11-22T10:00:00Z", 125)):
        read_with_lineage(service, "billing", at, rows=rows)
    movement = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER))[BILLING]["movement"]
    # The first falls outside the seven-day period. Two runs at one time are two observations of one delivery.
    assert (movement["firstEventTime"], movement["lastEventTime"]) == ("2026-11-10T10:00:00Z", "2026-11-22T10:00:00Z")
    assert movement["observations"] == 4
    assert movement["cadence"] == {"deliveries": 3, "gaps": 2, "medianSeconds": 86400}
    assert movement["volume"] == {"measurements": 4, "otherBases": 0, "unit": "rows", "min": 110, "max": 130}
    # A period chosen by the reader, and a time before the last movement.
    narrow = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER, since="2026-11-21T00:00:00Z",
                                   at="2026-11-22T00:00:00Z"))[BILLING]["movement"]
    assert (narrow["observations"], narrow["lastEventTime"], narrow["cadence"]) == (
        1, "2026-11-21T10:00:00Z", {"deliveries": 1, "gaps": 0})
    # Nothing had moved before the first observation, so no row.
    assert consumers(service, namespace=NAMESPACE, name=CUSTOMER, at="2026-11-09T00:00:00Z")["count"] == 0


def test_attributes_read_name_their_basis_and_observations_without_evidence_are_counted(service):
    read_with_lineage(service, "billing", "10:00", "customer_id", "email")
    read_with_lineage(service, "billing", "11:00", "customer_id")
    read_with_lineage(service, "billing", "11:30")
    # The reporting source shows only the columns its jobs read in their input schemas.
    register_source(service, inputSchemaShowsColumnsRead=True)
    read_with_lineage(service, "reporting", "10:30", schema=("customer_id", "segment"))
    rows = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER))
    billing = rows[BILLING]["attributes"]
    assert billing["read"] == [
        {"name": "customer_id", "lastRead": "2026-11-23T11:00:00Z", "bases": ["columnLineage"]},
        {"name": "email", "lastRead": "2026-11-23T10:00:00Z", "bases": ["columnLineage"]}]
    assert billing["observations"] == {"total": 3, "complete": 2, "lineageIncomplete": 0, "lineageOmitsDataset": 0,
                                       "noColumnEvidence": 1}
    reporting = rows[REPORTING]["attributes"]
    assert [(item["name"], item["bases"]) for item in reporting["read"]] == [
        ("customer_id", ["inputSchema"]), ("segment", ["inputSchema"])]


def test_coverage_and_classification_equal_the_report_row_s_for_the_same_edge_and_time(service):
    register_contract(service, "crm-customer", "1.0.0", [("customers", identity(CUSTOMER), [
        {"name": "email", "required": True, "classification": "confidential"}])])
    agree(service, "billing-customers", BILLING, [CUSTOMER], cadenceSeconds=3600)
    service.register("register_scope", {
        "scopeId": "crm-share", "sourceId": "airflow-fixture", "endpointId": PROVIDER, "direction": "outbound",
        "dataset": identity(CUSTOMER), "counterpartyEndpointIds": [BILLING], "effectiveFrom": "2026-11-23T07:00:00Z"})
    read_by(service, "billing", CUSTOMER, "11:00")
    read_by(service, "reporting", CUSTOMER, "11:10")
    response = service.request("POST", COVERAGE, "monitor", json=command(
        "checkpoint", "crm-share", ("07:00", "11:45")))
    assert response.status_code == 201, response.text
    service.advance()
    report = service.request("POST", REPORT, json={"reportEnd": END}).json()
    rows = by_consumer(consumers(service, namespace=NAMESPACE, name=CUSTOMER, at=END))
    for row in report["rows"]:
        mine = rows[row["edge"]["consumerId"]]
        assert mine["coverage"] == row["coverage"] and mine["classification"] == row["classification"]
    assert rows[BILLING]["coverage"]["level"] == "instrumented" and rows[REPORTING]["coverage"]["level"] == "unobserved"
    assert rows[BILLING]["classification"]["label"] == "confidential"


def configure_transit(service):
    """Two transit applications, between the customer table and two stores."""
    for identity_, kind, transit in (("app://relay-a", "application", True), ("app://relay-b", "application", True),
                                     (ANALYTICS, "data_store", False), (ARCHIVE, "data_store", False)):
        service.register("register_endpoint", endpoint(identity_, kind, partyId="platform-team", transit=transit))
    for dataset, identity_ in (("middle", "app://relay-a"), ("loose", "app://relay-a"), ("final.*", ANALYTICS),
                               ("archive.*", ARCHIVE)):
        service.register("register_mapping", mapping("dataset", NAMESPACE, dataset, identity_))
    for job in ("relay-a", "relay-b"):
        service.register("register_mapping", mapping("job", JOBS, job, f"app://{job}"))


def column_lineage(fields=(), dataset=()):
    return {"columnLineage": facet(LINEAGE, fields={name: {"inputFields": list(entries)} for name, entries in fields},
                                   dataset=list(dataset))}


def source(name, field):
    return {"namespace": NAMESPACE, "name": name, "field": field, "transformations": [{"type": "DIRECT"}]}


def test_a_transit_row_names_its_transit_endpoints_and_inferred_edges_are_listed_apart(service, openapi_contract):
    configure_transit(service)
    # Correlated hand-offs through relay A and relay B: confirmed from the provider to the analytics store.
    ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("middle", delivery="handoff", pair=column_lineage([("id", [source(CUSTOMER, "id")])]))]))
    ingest(service, event("11:00", job="relay-b", inputs=[data("middle", delivery="handoff")], outputs=[
        output("final.csv", delivery="result", pair=column_lineage([("key", [source("middle", "id")])]))]))
    # Lineage at the dataset level alone can't pair the fields, so the archive is reached only by inference.
    ingest(service, event("10:40", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("loose", delivery="spare", pair=column_lineage([], [source(CUSTOMER, "id")]))]))
    ingest(service, event("11:10", job="relay-b", inputs=[data("loose", delivery="spare")], outputs=[
        output("archive.csv", delivery="kept", pair=column_lineage([("key", [source("loose", "id")])]))]))
    register = consumers(service, namespace=NAMESPACE, name=CUSTOMER)
    validate(openapi_contract, CONSUMERS, register)
    analytics = by_consumer(register)[ANALYTICS]
    assert analytics["transitEndpointIds"] == ["app://relay-a", "app://relay-b"]
    assert ARCHIVE not in by_consumer(register)
    inferred, = [item for item in register["inferred"] if item["edge"]["consumerId"] == ARCHIVE]
    assert inferred["observations"] == 1 and inferred["lastEventTime"] == "2026-11-23T11:10:00Z"
    assert inferred["transitEndpointIds"] == ["app://relay-a", "app://relay-b"]


def test_pages_continue_at_the_same_time_and_a_subject_is_named_once(service, monkeypatch):
    observe_graph(service)
    monkeypatch.setattr(query, "_PAGE_SIZE", 2)
    first = consumers(service, endpointId=PROVIDER, role="provider")
    assert first["count"] == 3 and len(first["items"]) == 2 and "inferred" in first
    second = consumers(service, endpointId=PROVIDER, role="provider", cursor=first["cursor"])
    assert (second["at"], second["since"]) == (first["at"], first["since"]) and "inferred" not in second
    assert [item["edge"]["dataset"]["name"] for item in first["items"] + second["items"]] == [CUSTOMER, ORDER, CUSTOMER]
    refused = consumers(service, 422, endpointId=PROVIDER, role="consumer", cursor=first["cursor"])
    assert refused["code"] == "invalid_cursor"

    for params, path in (({}, "/namespace"), ({"namespace": NAMESPACE}, "/name"), ({"endpointId": PROVIDER}, "/role"),
                         ({"role": "provider"}, "/endpointId"),
                         ({"endpointId": PROVIDER, "role": "provider", "name": CUSTOMER}, "/name"),
                         ({"type": "GLINEAGE-TEST", "id": "crm-customer"}, "/providerId"),
                         ({"namespace": NAMESPACE, "name": CUSTOMER, "type": "GLINEAGE-TEST"}, "/namespace"),
                         ({"providerId": PROVIDER}, "/namespace")):
        refused = consumers(service, 422, **params)
        assert (refused["code"], refused["path"]) == ("invalid_subject", path), params
    for params, code in (({"namespace": NAMESPACE, "name": "nothing.here"}, "dataset_not_found"),
                         ({"endpointId": "app://nobody", "role": "consumer"}, "endpoint_not_found"),
                         ({"providerId": PROVIDER, "type": "GLINEAGE-TEST", "id": "nothing"}, "contract_not_found")):
        assert consumers(service, 404, **params)["code"] == code
    assert consumers(service, 422, namespace=NAMESPACE, name=CUSTOMER, since=END, at=END)["code"] == "invalid_period"
    assert read(service, CONSUMERS, 403, "producer", namespace=NAMESPACE, name=CUSTOMER)["code"] == "forbidden"


def test_the_cli_lists_the_same_register(service, monkeypatch, capsys):
    import json

    from glineage import cli
    from test_m1_service import token

    observe_graph(service)
    agree(service, "audit-customers", AUDIT, [CUSTOMER])
    service.advance()

    def request(url, bearer, method, path, raw, wait, *, local_auth):
        response = service.client.request(method, path, headers={"Authorization": f"Bearer {bearer}"})
        return response.status_code, response.json()

    monkeypatch.setattr(cli, "_call", request)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("reader"))
    assert cli.main(["--json", "consumers", "--namespace", NAMESPACE, "--name", CUSTOMER, "--at", END]) == 0
    assert json.loads(capsys.readouterr().out) == consumers(service, namespace=NAMESPACE, name=CUSTOMER, at=END)
    assert cli.main(["consumers", "--endpoint", PROVIDER, "--role", "provider", "--at", END]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(f"Consumers of {PROVIDER} as provider at 2026-11-23T12:00:00Z")
    assert lines[1] == (f"{PROVIDER} → {AUDIT}  {NAMESPACE} / {CUSTOMER}  declared · agreement audit-customers active · "
                        "no movement · unclassified · unobserved")
    assert lines[2].startswith(f"{PROVIDER} → {BILLING}  {NAMESPACE} / {CUSTOMER}  confirmed · no agreement · last moved "
                               "2026-11-23T11:00:00Z, 2 observations in the period")
    assert cli.main(["consumers", "--endpoint", PROVIDER]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "invalid_subject"


def test_a_register_reads_the_same_with_every_field_of_its_observations(service, monkeypatch):
    """Registers and impact analysis read only OBSERVATION_FIELDS of each observation. Reading every field must give
    the same documents, so a later read of another field can't go unnoticed."""
    from glineage import registers
    configure_transit(service)
    register_source(service, inputSchemaShowsColumnsRead=True)
    read_with_lineage(service, "billing", "09:00", "customer_id", "email", rows=10)
    read_with_lineage(service, "billing", "09:30", rows=12)
    read_with_lineage(service, "reporting", "09:40", schema=("customer_id", "segment"), rows=3)
    ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("middle", delivery="handoff", pair=column_lineage([("id", [source(CUSTOMER, "id")])]))]))
    ingest(service, event("11:00", job="relay-b", inputs=[data("middle", delivery="handoff")], outputs=[
        output("final.csv", delivery="result", pair=column_lineage([("key", [source("middle", "id")])]))]))
    ingest(service, event("10:40", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("loose", delivery="spare", pair=column_lineage([], [source(CUSTOMER, "id")]))]))
    ingest(service, event("11:10", job="relay-b", inputs=[data("loose", delivery="spare")], outputs=[
        output("archive.csv", delivery="kept", pair=column_lineage([("key", [source("loose", "id")])]))]))
    service.advance()
    reads = [(CONSUMERS, {"namespace": NAMESPACE, "name": CUSTOMER}),
             (CONSUMERS, {"endpointId": PROVIDER, "role": "provider"}),
             (CONSUMERS, {"endpointId": BILLING, "role": "consumer"}),
             ("/api/v1/impact", {"providerId": PROVIDER, "namespace": NAMESPACE, "name": CUSTOMER,
                                 "attribute": "email"})]
    kept = [read(service, path, **params) for path, params in reads]
    with psycopg.connect(service.dsn) as connection:
        every = tuple(row[0] for row in connection.execute(
            "SELECT DISTINCT jsonb_object_keys(data) FROM graph_observation ORDER BY 1"))
    assert set(registers.OBSERVATION_FIELDS) < set(every)
    monkeypatch.setattr(registers, "OBSERVATION_FIELDS", every)
    assert [read(service, path, **params) for path, params in reads] == kept
    # The documents show each kind of evidence the kept fields carry.
    billing = by_consumer(kept[0])[BILLING]
    assert billing["movement"]["volume"]["measurements"] == 2 and billing["attributes"]["read"]
    assert by_consumer(kept[0])[REPORTING]["attributes"]["read"][0]["bases"] == ["inputSchema"]
    assert by_consumer(kept[0])[ANALYTICS]["transitEndpointIds"] == ["app://relay-a", "app://relay-b"]
    assert kept[0]["inferred"]
