"""M14 step 3: impact analysis of a set of attributes, or of the change between two registered contract versions."""

import pytest

from glineage.impact import compare_versions, overlaps
from test_m1_service import endpoint, mapping
from test_m3_service import JOBS, NAMESPACE, data, event, facet, ingest, output
from test_m10_read_apis import validate
from test_m14_consumers import (
    ANALYTICS, AUDIT, LINEAGE, column_lineage, configure_transit, read_with_lineage, service, source,
)
from test_m14_filtered_reads import (
    BILLING, CUSTOMER, PROVIDER, REPORTING, agree, identity, read, register_contract,
)


pytestmark = pytest.mark.integration
IMPACT = "/api/v1/impact"
PLANNED = "app://planned"
_ = service


def prop(name, physical=None, *children, required=False, classification=None):
    item = {"name": name, "required": required}
    if physical:
        item["physicalType"] = physical
    if classification:
        item["classification"] = classification
    if children:
        item["properties"] = list(children)
    return item


VERSION_1 = [prop("customer_id", "int4"), prop("email", "text", classification="confidential"),
             prop("segment", "text"), prop("address", None, prop("city", "text"), prop("zip", "text"))]
# Version 2 drops email and retypes segment. It also adds phone, requires customer_id, which it spells integer, and
# classifies the city.
VERSION_2 = [prop("customer_id", "integer", required=True), prop("segment", "integer"), prop("phone", "text"),
             prop("address", None, prop("city", "text", classification="internal"), prop("zip", "text"))]


def contract(service, *versions):
    for version, properties in versions:
        register_contract(service, "crm-customer", version, [("customers", identity(CUSTOMER), properties)])


def impact(service, expect=200, **params):
    service.advance()
    return read(service, IMPACT, expect, providerId=PROVIDER, **params)


def contract_impact(service, expect=200, **params):
    return impact(service, expect, **{"type": "GLINEAGE-TEST", "id": "crm-customer", "fromVersion": "1.0.0",
                                      "toVersion": "2.0.0", **params})


def by_consumer(result):
    return {item["edge"]["consumerId"]: item for item in result["consumers"]}


@pytest.fixture
def consumers(service):
    service.register("register_mapping", mapping("job", JOBS, "audit", AUDIT))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "audit.*", AUDIT))
    service.register("register_endpoint", endpoint(PLANNED, "application", partyId="planning-team"))
    return service


def test_ac34_a_version_that_drops_one_attribute_and_retypes_another_shows_who_it_breaks(consumers, openapi_contract):
    service = consumers
    contract(service, ("1.0.0", VERSION_1), ("2.0.0", VERSION_2))
    pin = {"type": "GLINEAGE-TEST", "id": "crm-customer"}
    agree(service, "billing-customers", BILLING, [CUSTOMER], permittedAttributes=["customer_id", "email"],
          contractRefs=[{**pin, "version": "1.0.0"}])
    agree(service, "reporting-customers", REPORTING, [CUSTOMER],
          contractRefs=[{**pin, "versionRange": {"min": "1.0.0", "max": "2.9.9"}}])
    # Billing's lineage shows it reads the dropped email. Reporting's shows it reads only the customer ID. Audit
    # sends no column lineage.
    read_with_lineage(service, "billing", "10:00", "customer_id", "email")
    read_with_lineage(service, "reporting", "10:10", "customer_id")
    read_with_lineage(service, "audit", "10:20")

    result = contract_impact(service)
    validate(openapi_contract, IMPACT, result)
    assert result["counts"] == {"affected": 1, "unaffected": 1, "unknown": 1, "inferred": 0}
    customers, = result["change"]["datasets"]
    assert customers["datasets"] == [identity(CUSTOMER)]
    # int4 and integer are one type, so only segment is retyped.
    assert customers["breaking"] == {"dropped": [["email"]], "retyped": [
        {"path": ["segment"], "from": "text", "to": "integer"}]}
    assert customers["listed"] == {
        "added": [["phone"]], "newlyRequired": [["customer_id"]],
        "classificationChanged": [{"path": ["address", "city"], "from": None, "to": "internal"}]}
    assert [item["status"] for item in result["consumers"]] == ["affected", "unknown", "unaffected"]
    rows = by_consumer(result)
    billing = rows[BILLING]
    assert billing["affectedAttributes"] == [{"attribute": "email", "reads": ["email"],
                                              "lastRead": "2026-11-23T10:00:00Z", "permission": "permitted"}]
    assert billing["pin"] == {"admits": "not_admitted", "pins": [{"version": "1.0.0", "admits": "not_admitted"}]}
    assert rows[REPORTING]["pin"]["admits"] == "in_range" and rows[REPORTING]["readNames"] == ["customer_id"]
    audit = rows[AUDIT]
    assert (audit["reasonCode"], audit["pin"]["admits"], audit["agreement"]) == ("no_column_evidence", "no_pin", None)
    assert audit["permissions"] == [{"attribute": "email", "permission": "no_agreement"},
                                    {"attribute": "segment", "permission": "no_agreement"}]


def test_names_compare_in_both_directions():
    assert overlaps("address", "address.city") and overlaps("address.city", "address")
    assert not overlaps("address", "addresses") and not overlaps("address.city", "address.zip")


def test_a_contract_change_lists_dropped_structures_once_and_compares_types_as_schema_checks_do():
    old = {"properties": [{"path": ["address"], "required": False}, {"path": ["address", "city"], "physicalType": "text",
                                                                      "required": False},
                          {"path": ["amount"], "physicalType": "numeric(10, 2)", "required": False},
                          {"path": ["tags", "[]"], "physicalType": "text", "required": False},
                          {"path": ["note"], "required": False}]}
    new = {"properties": [{"path": ["amount"], "physicalType": "decimal(10,2)", "required": False},
                          {"path": ["tags", "[]"], "physicalType": "varchar", "required": False},
                          {"path": ["note"], "physicalType": "text", "required": False},
                          {"path": ["extra"], "required": False}, {"path": ["extra", "inner"], "required": False}]}
    breaking, listed = compare_versions(old, new)
    assert breaking == {"dropped": [["address"]], "retyped": [{"path": ["tags", "[]"], "from": "text", "to": "varchar"}]}
    assert listed == {"added": [["extra"]], "typeUnchecked": [["note"]]}
    # A dataset one version doesn't define drops or adds every property.
    assert compare_versions(old, None)[0]["dropped"] == [["address"], ["amount"], ["tags", "[]"], ["note"]]
    assert compare_versions(None, new)[1]["added"] == [["amount"], ["tags", "[]"], ["note"], ["extra"]]


def test_a_read_of_a_part_is_broken_when_its_structure_is_dropped_and_a_read_of_a_structure_when_a_part_is(consumers):
    service = consumers
    nested = [prop("customer_id", "int4"), prop("address", None, prop("city", "text"), prop("zip", "text"))]
    contract(service, ("1.0.0", nested), ("2.0.0", [prop("customer_id", "int4")]),
             ("3.0.0", [prop("customer_id", "int4"), prop("address", None, prop("city", "text"), prop("zip", "int"))]))
    read_with_lineage(service, "billing", "10:00", "address.city")
    read_with_lineage(service, "reporting", "10:10", "address")
    dropped = by_consumer(contract_impact(service))
    assert dropped[BILLING]["affectedAttributes"][0] == {"attribute": "address", "reads": ["address.city"],
                                                         "lastRead": "2026-11-23T10:00:00Z", "permission": "no_agreement"}
    retyped = by_consumer(contract_impact(service, toVersion="3.0.0"))
    assert (retyped[REPORTING]["status"], retyped[REPORTING]["affectedAttributes"][0]["attribute"]) == (
        "affected", "address.zip")
    assert retyped[BILLING]["status"] == "unaffected"


def omitting_read(service, job, at):
    """A run whose column lineage names only another of its inputs, so it omits the customer table."""
    fields = {"out_key": {"inputFields": [{"namespace": NAMESPACE, "name": "crm.order", "field": "id",
                                           "transformations": [{"type": "DIRECT"}]}]}}
    ingest(service, event(at, job=job, inputs=[data(CUSTOMER), data("crm.order")], outputs=[
        output(f"{job}.out", pair={"columnLineage": facet(LINEAGE, fields=fields, dataset=[])})]))


def test_each_reason_a_consumer_is_unknown(consumers):
    service = consumers
    configure_transit(service)
    contract(service, ("1.0.0", VERSION_1), ("2.0.0", VERSION_2))
    agree(service, "planned-customers", PLANNED, [CUSTOMER])
    read_with_lineage(service, "billing", "10:00", "customer_id", "phone_number")
    omitting_read(service, "reporting", "10:10")
    read_with_lineage(service, "audit", "10:20")
    # A transit leg that doesn't trace every delivered field leaves the analytics store's evidence incomplete.
    ingest(service, event("10:30", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("middle", delivery="handoff", pair=column_lineage([("id", [source(CUSTOMER, "customer_id")])]))]))
    ingest(service, event("11:00", job="relay-b", inputs=[data("middle", delivery="handoff")], outputs=[
        output("final.csv", delivery="result", pair=column_lineage([
            ("key", [source("middle", "id")]), ("mail", [source("middle", "contact")])]))]))
    rows = by_consumer(contract_impact(service))
    assert {consumer: (item["status"], item.get("reasonCode")) for consumer, item in rows.items()} == {
        PLANNED: ("unknown", "no_observations"), AUDIT: ("unknown", "no_column_evidence"),
        REPORTING: ("unknown", "lineage_omits_dataset"), ANALYTICS: ("unknown", "lineage_incomplete"),
        BILLING: ("unknown", "unmatched_names")}
    assert rows[BILLING]["unmatchedNames"] == ["phone_number"]
    assert rows[PLANNED]["evidence"] == "declared"
    assert rows[ANALYTICS]["transitEndpointIds"] == ["app://relay-a", "app://relay-b"]
    # An attribute change has no old version to match names against, so the same read is unaffected.
    attributes = by_consumer(impact(service, namespace=NAMESPACE, name=CUSTOMER, attribute=["email", "segment"]))
    assert attributes[BILLING]["status"] == "unaffected" and "pin" not in attributes[BILLING]


def test_each_pin_outcome(consumers):
    service = consumers
    contract(service, ("1.0.0", VERSION_1), ("2.0.0", VERSION_2))
    pin = {"type": "GLINEAGE-TEST", "id": "crm-customer"}
    agree(service, "billing", BILLING, [CUSTOMER], contractRefs=[{**pin, "version": "2.0.0"}])
    agree(service, "reporting", REPORTING, [CUSTOMER], contractRefs=[{**pin, "versionRange": {"min": "1.0.0",
                                                                                              "max": "1.9.9"}}])
    agree(service, "audit", AUDIT, [CUSTOMER], contractRefs=[{"type": "custom", "id": "dsa-1", "version": "1"}])
    rows = by_consumer(contract_impact(service))
    assert {consumer: item["pin"]["admits"] for consumer, item in rows.items()} == {
        BILLING: "pinned", REPORTING: "not_admitted", AUDIT: "no_pin"}


def test_an_attribute_change_names_its_dataset_and_inferred_consumers_stay_unknown(consumers, openapi_contract):
    service = consumers
    configure_transit(service)
    agree(service, "billing", BILLING, [CUSTOMER], permittedAttributes=["customer_id"])
    read_with_lineage(service, "billing", "10:00", "customer_id", "email")
    ingest(service, event("10:40", job="relay-a", inputs=[data(CUSTOMER)], outputs=[
        output("loose", delivery="spare", pair=column_lineage([], [source(CUSTOMER, "id")]))]))
    ingest(service, event("11:10", job="relay-b", inputs=[data("loose", delivery="spare")], outputs=[
        output("archive.csv", delivery="kept", pair=column_lineage([("key", [source("loose", "id")])]))]))
    result = impact(service, namespace=NAMESPACE, name=CUSTOMER, attribute=["email"])
    validate(openapi_contract, IMPACT, result)
    assert result["change"] == {"kind": "attributes", "providerId": PROVIDER, "dataset": identity(CUSTOMER),
                                "attributes": ["email"]}
    billing, = result["consumers"]
    # The agreement lists the attributes it permits, and email isn't one of them.
    assert billing["affectedAttributes"][0]["permission"] == "not_permitted"
    inferred, = result["inferred"]
    assert (inferred["edge"]["consumerId"], inferred["status"], inferred["reasonCode"]) == (
        "store://archive", "unknown", "inferred")
    assert result["counts"]["inferred"] == 1


def test_a_change_must_be_named_whole_and_both_versions_registered(consumers):
    service = consumers
    contract(service, ("1.0.0", VERSION_1))
    for params, path in (({"namespace": NAMESPACE, "name": CUSTOMER}, "/attribute"),
                         ({"type": "GLINEAGE-TEST", "id": "crm-customer", "fromVersion": "1.0.0"}, "/toVersion"),
                         ({"type": "GLINEAGE-TEST", "id": "crm-customer", "fromVersion": "1.0.0", "toVersion": "1.0.0"},
                          "/toVersion"),
                         ({"namespace": NAMESPACE, "type": "GLINEAGE-TEST"}, "/namespace")):
        refused = impact(service, 422, **params)
        assert (refused["code"], refused["path"]) == ("invalid_change", path), params
    assert read(service, IMPACT, 422, namespace=NAMESPACE, name=CUSTOMER, attribute="email")["path"] == "/providerId"
    missing = contract_impact(service, 404)
    assert (missing["code"], missing["path"]) == ("contract_version_not_found", "/toVersion")


def test_the_cli_shows_the_same_impact(consumers, monkeypatch, capsys):
    import json

    from glineage import cli
    from test_m1_service import END, token

    service = consumers
    contract(service, ("1.0.0", VERSION_1), ("2.0.0", VERSION_2))
    agree(service, "billing-customers", BILLING, [CUSTOMER], permittedAttributes=["customer_id", "email"],
          contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "1.0.0"}])
    read_with_lineage(service, "billing", "10:00", "customer_id", "email")
    read_with_lineage(service, "audit", "10:20")
    service.advance()

    def request(url, bearer, method, path, raw, wait, *, local_auth):
        response = service.client.request(method, path, headers={"Authorization": f"Bearer {bearer}"})
        return response.status_code, response.json()

    monkeypatch.setattr(cli, "_call", request)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("reader"))
    arguments = ["impact", "--provider", PROVIDER, "--type", "GLINEAGE-TEST", "--id", "crm-customer", "--from", "1.0.0",
                 "--to", "2.0.0", "--at", END]
    assert cli.main(["--json", *arguments]) == 0
    assert json.loads(capsys.readouterr().out) == contract_impact(service, at=END)
    assert cli.main(arguments) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        "  customers: drops email; retypes segment; adds phone",
        f"{BILLING}  {NAMESPACE} / {CUSTOMER}  affected · reads email (permitted) · pin not admitted",
        f"{AUDIT}  {NAMESPACE} / {CUSTOMER}  unknown · no column evidence · pin no pin",
    ]
    assert cli.main(["impact", "--provider", PROVIDER, "--namespace", NAMESPACE, "--name", CUSTOMER, "--attribute",
                     "email", "--attribute", "segment", "--at", END]) == 0
    assert capsys.readouterr().out.splitlines()[0].startswith(
        f"Impact of email, segment of {NAMESPACE} / {CUSTOMER} from {PROVIDER} at 2026-11-23T12:00:00Z")
