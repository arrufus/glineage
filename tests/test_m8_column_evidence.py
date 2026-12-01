"""M8 step 1: column evidence on observations, and the receipt of each dataset's schema facet."""

from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage import db, projection, transit
from test_m1_service import Harness, authentication, mapping, register_source
from test_m3_service import (
    CONSUMER, CUSTOMER, JOBS, NAMESPACE, PROVIDER, REDUCE, configure, configure_transit, data, event, facet, graph, ingest,
    output, rebuild,
)
from test_migrations import MIGRATIONS


pytestmark = pytest.mark.integration
PRINCIPALS = {"maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]}}
LINEAGE = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
SCHEMA = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json"
ANALYTICS = "store://analytics"


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        yield harness


def source(name, field, kind="DIRECT"):
    item = {"namespace": NAMESPACE, "name": name, "field": field}
    if kind:
        item["transformations"] = [{"type": kind}]
    return item


def column_lineage(fields=(), dataset=()):
    return {"columnLineage": facet(LINEAGE, fields={name: {"inputFields": list(entries)} for name, entries in dict(fields).items()},
                                   dataset=list(dataset))}


def schema(*names):
    return {"schema": facet(SCHEMA, fields=[{"name": name, "type": "string"} for name in names])}


def attribute(name, kinds, *receipts):
    return {"name": name, "transformations": list(kinds), "receipts": [receipt["receiptId"] for receipt in receipts]}


def observed(service, name, strength="confirmed"):
    items = [item for item in graph(service)["items"]
             if item["edge"]["dataset"]["name"] == name and item["strength"] == strength]
    assert len(items) == 1, items
    return items[0]


def replays_identically(service):
    """An incremental projection matches a rebuild, and raw reduction followed by a rebuild changes nothing."""
    before = graph(service)
    assert rebuild(service)["matchesActive"] is True
    reduced = service.request("POST", REDUCE, "maintainer", params={"before": "2026-11-24T00:00:00Z"})
    assert reduced.status_code == 200 and reduced.json()["removed"] > 0
    assert rebuild(service)["matchesActive"] is True
    assert graph(service) == before


def configure_consumer(service):
    configure(service)
    service.register("register_mapping", mapping("dataset", NAMESPACE, "billing.*", CONSUMER))


def test_a_read_records_every_entry_naming_the_dataset_in_each_output_of_the_delivery(service):
    configure_consumer(service)
    run = str(uuid4())
    first = ingest(service, event("10:59", kind="RUNNING", run=run, outputs=[
        output("billing.invoice", pair=column_lineage(
            {"amount": [source(CUSTOMER, "balance")], "order": [source("crm.order", "id")]},
            dataset=[source(CUSTOMER, "region", "INDIRECT")],
        )),
    ], inputs=[data(CUSTOMER, facets=schema("id", "balance", "region")), data("crm.order")]))
    last = ingest(service, event("11:00", run=run, inputs=[data(CUSTOMER)], outputs=[
        output("billing.summary", pair=column_lineage({"total": [source(CUSTOMER, "balance", "INDIRECT"),
                                                                 source(CUSTOMER, "id", None)]})),
    ]))
    service.advance(batch_size=1)

    customer = observed(service, CUSTOMER)
    assert customer["columnEvidence"] == {"attributes": [
        attribute("balance", ["DIRECT", "INDIRECT"], first, last),
        attribute("id", [], last),
        attribute("region", ["INDIRECT"], first),
    ]}
    assert observed(service, "crm.order")["columnEvidence"] == {"attributes": [attribute("id", ["DIRECT"], first)]}
    origin, = customer["originDatasets"]
    assert origin["schemaReceiptId"] == first["receiptId"]
    assert "schemaReceiptId" not in observed(service, "crm.order")["originDatasets"][0]
    replays_identically(service)


def test_lineage_that_omits_the_dataset_is_recorded_and_a_run_without_lineage_records_nothing(service):
    configure_consumer(service)
    ingest(service, event(inputs=[data(CUSTOMER), data("crm.order")], outputs=[
        output("billing.invoice", pair=column_lineage({"order": [source("crm.order", "id")]})),
    ]))
    ingest(service, event(inputs=[data("crm.account")], outputs=[output("billing.account")]))
    service.advance()

    assert observed(service, CUSTOMER)["columnEvidence"] == {"attributes": [], "lineageOmitsDataset": True}
    assert "columnEvidence" not in observed(service, "crm.account")
    replays_identically(service)


def test_a_push_records_the_fields_the_output_lineage_describes(service):
    configure_consumer(service)
    service.register("register_mapping", mapping("job", JOBS, "export", PROVIDER))
    pushed = ingest(service, event(job="export", inputs=[data(CUSTOMER)], outputs=[
        output("billing.customer", pair={**schema("id", "contact"), **column_lineage({
            "id": [source(CUSTOMER, "id")],
            "contact": [source(CUSTOMER, "email"), source(CUSTOMER, "phone", "INDIRECT")],
        })}),
        output("billing.region", pair=column_lineage(dataset=[source(CUSTOMER, "region")])),
    ]))
    service.advance()

    item = observed(service, "billing.customer")
    assert (item["edge"]["providerId"], item["edge"]["consumerId"]) == (PROVIDER, CONSUMER)
    assert item["columnEvidence"] == {"attributes": [
        attribute("contact", ["DIRECT", "INDIRECT"], pushed), attribute("id", ["DIRECT"], pushed),
    ]}
    assert item["originDatasets"][0]["schemaReceiptId"] == pushed["receiptId"]
    assert observed(service, "billing.region")["columnEvidence"] == {"attributes": [], "lineageOmitsDataset": True}
    replays_identically(service)


def test_one_leg_transit_traces_every_delivered_field_to_the_origin(service):
    configure_transit(service)
    relay = ingest(service, event(job="relay-b", inputs=[data(CUSTOMER), data("filter")], outputs=[
        output("final.csv", pair=column_lineage({
            "id": [source(CUSTOMER, "id")], "mail": [source(CUSTOMER, "email")], "flag": [source("filter", "active")],
        })),
    ]))
    service.advance()

    item = observed(service, CUSTOMER)
    assert item["edge"]["consumerId"] == ANALYTICS and len(item["transitPaths"]) == 1
    assert item["columnEvidence"] == {"attributes": [
        attribute("email", ["DIRECT"], relay), attribute("id", ["DIRECT"], relay),
    ]}
    assert observed(service, "filter")["columnEvidence"] == {"attributes": [attribute("active", ["DIRECT"], relay)]}
    replays_identically(service)


def test_two_leg_transit_traces_only_the_fields_delivered_back_through_each_leg(service):
    configure_transit(service)
    stage = ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("middle", delivery="handoff", pair=column_lineage({
            "id": [source(CUSTOMER, "id")], "contact": [source(CUSTOMER, "email")], "spare": [source(CUSTOMER, "phone")],
        })),
    ]))
    final = ingest(service, event("11:00", job="relay-b", inputs=[data("middle", delivery="handoff")], outputs=[
        output("final.csv", delivery="result", pair=column_lineage({
            "key": [source("middle", "id")], "mail": [source("middle", "contact", "INDIRECT")],
        })),
    ]))
    service.advance(batch_size=1)

    item = observed(service, CUSTOMER)
    path, = item["transitPaths"]
    assert item["edge"]["consumerId"] == ANALYTICS and len(path["legs"]) == 2
    assert item["columnEvidence"] == {"attributes": [
        attribute("email", ["DIRECT", "INDIRECT"], stage, final), attribute("id", ["DIRECT"], stage, final),
    ]}
    replays_identically(service)


def test_a_consumer_reading_from_a_transit_endpoint_traces_its_read_to_the_origin(service):
    configure_transit(service)
    service.register("register_mapping", mapping("dataset", NAMESPACE, "billing.*", CONSUMER))
    stage = ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("middle", delivery="handoff", pair=column_lineage({
            "id": [source(CUSTOMER, "id")], "contact": [source(CUSTOMER, "email")],
        })),
    ]))
    read = ingest(service, event("11:00", inputs=[data("middle", delivery="handoff")], outputs=[
        output("billing.invoice", pair=column_lineage({"customer": [source("middle", "id")]})),
    ]))
    service.advance()

    item = observed(service, CUSTOMER)
    assert (item["edge"]["providerId"], item["edge"]["consumerId"]) == (PROVIDER, CONSUMER)
    assert item["columnEvidence"] == {"attributes": [attribute("id", ["DIRECT"], stage, read)]}
    replays_identically(service)


@pytest.mark.parametrize("fields,dataset,strength,traced", [
    ({"id": [source(CUSTOMER, "id")]}, [], "confirmed", ["id"]),
    ({}, [source(CUSTOMER, "id")], "inferred", []),
], ids=["field-missing", "dataset-level-only"])
def test_a_leg_without_field_lineage_for_a_delivered_field_leaves_the_trace_incomplete(service, fields, dataset, strength,
                                                                                         traced):
    configure_transit(service)
    stage = ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("middle", delivery="handoff", pair=column_lineage(fields, dataset)),
    ]))
    final = ingest(service, event("11:00", job="relay-b", inputs=[data("middle", delivery="handoff")], outputs=[
        output("final.csv", delivery="result", pair=column_lineage({
            "key": [source("middle", "id")], "mail": [source("middle", "contact")],
        })),
    ]))
    service.advance()

    evidence = observed(service, CUSTOMER, strength)["columnEvidence"]
    assert evidence == {"attributes": [attribute(name, ["DIRECT"], stage, final) for name in traced], "lineageIncomplete": True}
    replays_identically(service)


def test_migrations_rebuild_observations_projected_before_m8(empty_schema, tmp_path, monkeypatch):
    earlier = [name for name in MIGRATIONS if name < "0009"]
    for name in earlier:
        tmp_path.joinpath(name).write_bytes(db._MIGRATIONS.joinpath(name).read_bytes())
    auth = authentication(PRINCIPALS)
    with monkeypatch.context() as patch:
        # The M7 schema and projection, which recorded no column evidence.
        patch.setattr(db, "_MIGRATIONS", tmp_path)
        patch.setattr(transit, "column_evidence", lambda movements: None)
        harness = Harness(empty_schema, auth)
        with TestClient(harness.app) as client:
            harness.client = client
            register_source(harness)
            configure_consumer(harness)
            read = ingest(harness, event(inputs=[data(CUSTOMER)], outputs=[
                output("billing.invoice", pair=column_lineage({"amount": [source(CUSTOMER, "balance")]})),
            ]))
            harness.advance()
            assert "columnEvidence" not in observed(harness, CUSTOMER)
    with psycopg.connect(empty_schema) as connection:
        assert [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")] == earlier

    upgraded = Harness(empty_schema, auth)
    with TestClient(upgraded.app) as client:
        upgraded.client = client
        upgraded.advance()
        assert observed(upgraded, CUSTOMER)["columnEvidence"] == {"attributes": [attribute("balance", ["DIRECT"], read)]}
        assert projection.rebuild_projection(upgraded.store)["matchesActive"] is True
    with psycopg.connect(empty_schema) as connection:
        assert [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")] == MIGRATIONS
