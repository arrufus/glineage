"""M9 step 3: classification claims from the OpenLineage tags facet, recorded on observations and checked in reports."""

from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage import db, evidence
from test_api_and_conformance import _component_validator
from test_m1_service import REGISTRY, Harness, authentication, mapping, register_source
from test_m2_service import get_report, issue
from test_m3_service import (
    CONSUMER, CUSTOMER, JOBS, NAMESPACE, PROVIDER, configure_transit, data, event, facet, ingest, output, rebuild,
)
from test_m8_column_evidence import column_lineage, configure_consumer, observed, replays_identically, source
from test_migrations import MIGRATIONS


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
    "classifier": {"permissions": ["classification:write"]},
    "issuer": {"permissions": ["report:issue"]},
}
TAGS = "https://openlineage.io/spec/facets/1-0-0/TagsDatasetFacet.json"
# The dataset facets normalized evidence kept before M9.
M8_FACETS = tuple(name for name in evidence._DATASET_FACETS if name != "tags")


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        yield harness


def tag(key, value, **extra):
    return {"key": key, "value": value, **extra}


def tags(*items):
    return {"tags": facet(TAGS, tags=list(items))}


def claim(label, receipt, **extra):
    return {"label": label, "receiptId": receipt["receiptId"], **extra}


def claims(service, name, strength="confirmed"):
    origin, = observed(service, name, strength)["originDatasets"]
    return origin.get("classificationClaims")


def classify(service, name, label):
    response = service.request("POST", REGISTRY, "classifier", json={
        "version": 1, "commandId": str(uuid4()), "kind": "set_dataset_classification",
        "data": {"namespace": NAMESPACE, "name": name, "classification": label, "reason": "Governance review"}})
    assert response.status_code == 201, response.text


def test_a_dataset_tag_keyed_classification_is_a_claim_and_other_tags_are_not(service):
    configure_consumer(service)
    read = ingest(service, event(inputs=[data(CUSTOMER, facets=tags(
        tag("Classification", "Restricted", source="USER"),
        tag("classification", "internal", field="email"),
        tag("pii", "true"),
        tag("classification", "   "),
        tag("CLASSIFICATION", "Restricted", source="USER"),
    ))], outputs=[output("billing.invoice")]))
    service.advance()
    # The key compares in any case. A field's tag, another key and a blank value claim nothing, and a repeat is one claim.
    assert claims(service, CUSTOMER) == [claim("Restricted", read, source="USER")]
    replays_identically(service)


def test_claims_are_recorded_on_reads_and_pushes(service):
    configure_consumer(service)
    service.register("register_mapping", mapping("job", JOBS, "export", PROVIDER))
    read = ingest(service, event(inputs=[data(CUSTOMER, facets=tags(tag("classification", "confidential")))],
                                 outputs=[output("billing.invoice")]))
    pushed = ingest(service, event(job="export", inputs=[data(CUSTOMER)], outputs=[
        output("billing.customer", pair=tags(tag("classification", "internal", source="INTEGRATION"))),
    ]))
    service.advance()
    assert claims(service, CUSTOMER) == [claim("confidential", read)]
    item = observed(service, "billing.customer")
    assert (item["edge"]["providerId"], item["edge"]["consumerId"]) == (PROVIDER, CONSUMER)
    assert claims(service, "billing.customer") == [claim("internal", pushed, source="INTEGRATION")]


def test_a_transit_path_records_the_claim_the_origin_carried(service):
    configure_transit(service)
    # Column lineage pairs the delivered form with the origin, which confirms the path.
    relay = ingest(service, event(job="relay-b", inputs=[data(CUSTOMER, facets=tags(tag("classification", "restricted")))],
                                  outputs=[output("final.csv", pair={**column_lineage({"id": [source(CUSTOMER, "id")]}),
                                                                     **tags(tag("classification", "public"))})]))
    service.advance()
    item = observed(service, CUSTOMER)
    assert item["edge"]["consumerId"] == "store://analytics" and len(item["transitPaths"]) == 1
    # The claim on the delivered form describes another dataset, not the one the edge shares.
    assert claims(service, CUSTOMER) == [claim("restricted", relay)]
    assert item["deliveredForms"][0]["classificationClaims"] == [claim("public", relay)]


def test_reports_check_each_claim_and_a_claim_never_changes_the_classification(service, openapi_contract):
    configure_consumer(service)
    received = {}
    for name, label in (("crm.customer", "Restricted"), ("crm.order", "public"), ("crm.account", "internal")):
        received[name] = ingest(service, event(inputs=[data(name, facets=tags(tag("classification", label)))],
                                               outputs=[output("billing.invoice")]))
    classify(service, "crm.customer", "restricted")
    classify(service, "crm.order", "confidential")
    service.advance()

    report = service.report()
    _component_validator(openapi_contract, "Report").validate(report)
    rows = {row["edge"]["dataset"]["name"]: row for row in report["rows"]}

    def check(name, status, label, **classified):
        run = received[name]
        return [{"eventTime": "2026-11-23T11:00:00Z", "runId": rows[name]["observations"][0]["runId"], "label": label,
                 "receiptId": run["receiptId"], "status": status, **classified}]

    assert rows["crm.customer"]["classificationClaims"] == check("crm.customer", "matches", "Restricted",
                                                                 classification="restricted")
    assert rows["crm.order"]["classificationClaims"] == check("crm.order", "differs", "public", classification="confidential")
    assert rows["crm.account"]["classificationClaims"] == check("crm.account", "unverifiable", "internal")
    # The claims leave each dataset as governance classified it.
    for name, expected in (("crm.customer", "restricted"), ("crm.order", "confidential"), ("crm.account", None)):
        response = service.request("GET", "/api/v1/classifications",
                                   params={"providerId": PROVIDER, "namespace": NAMESPACE, "name": name})
        assert response.json()["classification"].get("label") == expected

    # A claim check isn't part of a finding, so a classification change re-checks claims without revising findings.
    first = get_report(service, issue(service))
    classify(service, "crm.order", "public")
    service.advance()
    second = get_report(service, issue(service))
    order = [row for row in second["rows"] if row["edge"]["dataset"]["name"] == "crm.order"][0]
    assert order["classificationClaims"][0]["status"] == "matches"
    assert [detail["id"] for row in second["rows"] for detail in row["findingDetails"]] == [
        detail["id"] for row in first["rows"] for detail in row["findingDetails"]]


def test_a_retry_of_an_event_received_before_m9_still_deduplicates(service, monkeypatch):
    configure_consumer(service)
    update = event(inputs=[data(CUSTOMER, facets=tags(tag("classification", "restricted")))],
                   outputs=[output("billing.invoice")])
    with monkeypatch.context() as patch:
        patch.setattr(evidence, "_DATASET_FACETS", M8_FACETS)
        original = ingest(service, update)
    retry = service.ingest(update)
    assert (retry.status_code, retry.json()) == (200, original)
    service.advance()
    # The evidence kept before M9 has no tags facet, so the event claims nothing.
    assert claims(service, CUSTOMER) is None


def generation(dsn):
    with psycopg.connect(dsn) as connection:
        return connection.execute("SELECT generation, position FROM projection_checkpoint").fetchone()


def test_an_m8_database_upgrades_without_a_rebuild(empty_schema, tmp_path, monkeypatch):
    earlier = [name for name in MIGRATIONS if name < "0011"]
    for name in earlier:
        tmp_path.joinpath(name).write_bytes(db._MIGRATIONS.joinpath(name).read_bytes())
    auth = authentication(PRINCIPALS)
    with monkeypatch.context() as patch:
        # The M8 schema and normalized evidence, which kept no tags facet.
        patch.setattr(db, "_MIGRATIONS", tmp_path)
        patch.setattr(evidence, "_DATASET_FACETS", M8_FACETS)
        harness = Harness(empty_schema, auth)
        with TestClient(harness.app) as client:
            harness.client = client
            register_source(harness)
            configure_consumer(harness)
            ingest(harness, event("10:00", inputs=[data(CUSTOMER, facets=tags(tag("classification", "restricted")))],
                                  outputs=[output("billing.invoice")]))
            harness.advance()
            before = observed(harness, CUSTOMER)
    projected = generation(empty_schema)

    upgraded = Harness(empty_schema, auth)
    with TestClient(upgraded.app) as client:
        upgraded.client = client
        upgraded.advance()
        # Migration 0011 adds only an index, and the projection is not rebuilt.
        assert generation(empty_schema) == projected and observed(upgraded, CUSTOMER) == before
        assert rebuild(upgraded)["matchesActive"] is True
        later = ingest(upgraded, event(inputs=[data("crm.order", facets=tags(tag("classification", "internal")))],
                                       outputs=[output("billing.invoice")]))
        upgraded.advance()
        assert claims(upgraded, "crm.order") == [claim("internal", later)]
        replays_identically(upgraded)
    with psycopg.connect(empty_schema) as connection:
        assert [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")] == MIGRATIONS
