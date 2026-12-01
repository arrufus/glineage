"""M8 step 4: attribute checks against the agreement's permitted attributes, and the Out-of-scope attributes finding."""

from copy import deepcopy
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from glineage.attribute_checks import attribute_check
from test_m1_service import REPORT, END, Harness, authentication, mapping, register_source
from test_m2_service import CONSUMER, CUSTOMER, NAMESPACE, declare, get_report, issue
from test_m3_service import REDUCE, facet, rebuild
from test_m7_projection import _configure
from test_api_and_conformance import _component_validator
from test_m8_schema_checks import CUSTOMER_ID, EMAIL, SCHEMA, documented, field, register


integration = pytest.mark.integration
LINEAGE = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
OBSERVED = {"namespace": NAMESPACE, "name": CUSTOMER}
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
    "issuer": {"permissions": ["report:issue"]},
}


class _Revision:
    def __init__(self, *permitted):
        self.data = {"permittedAttributes": list(permitted)}

    def reference(self):
        return {"agreementId": "agreement", "revisionId": "v1", "activationReceiptId": "activation"}


def read(*names, kinds=("DIRECT",), receipt="lineage"):
    return [{"name": name, "transformations": list(kinds), "receipts": [receipt]} for name in names]


def observation(evidence=None, *, direction="inputs", schema=("customer_id", "email"), receipt="schema"):
    origin = {"dataset": OBSERVED, "direction": direction,
              "schema": {"fields": [field(name, "text") for name in schema]}, "schemaReceiptId": receipt}
    data = {"eventTime": "2026-11-23T11:00:00Z", "originDatasets": [origin]}
    return data if evidence is None else {**data, "columnEvidence": evidence}


def check(revision, data, columns_read=frozenset()):
    result = attribute_check(revision, data, NAMESPACE, CUSTOMER, columns_read)
    return result and {key: value for key, value in result.items() if key not in ("agreement", "eventTime")}


def test_a_permitted_name_permits_the_names_beneath_it_and_names_compare_as_written():
    evidence = {"attributes": read("address", "address.city", "addressee", "customer_id", "Customer_ID")}
    assert check(_Revision("address", "customer_id"), observation(evidence)) == {
        "status": "out_of_scope", "basis": "columnLineage", "attributes": evidence["attributes"],
        "outOfScope": ["addressee", "Customer_ID"],
    }
    assert check(_Revision("address", "addressee", "customer_id", "Customer_ID"), observation(evidence))["status"] == (
        "permitted")


def test_an_empty_permitted_list_restricts_nothing_and_gives_no_check():
    assert check(_Revision(), observation({"attributes": read("email")})) is None


@pytest.mark.parametrize("evidence,columns_read,expected", [
    (None, frozenset(), {"status": "unknown", "reasonCode": "no_column_evidence"}),
    ({"attributes": [], "lineageOmitsDataset": True}, frozenset(),
     {"status": "unknown", "reasonCode": "lineage_omits_dataset"}),
    # Lineage that doesn't name the dataset gives way to a schema of the columns read.
    ({"attributes": [], "lineageOmitsDataset": True}, frozenset({"schema"}),
     {"status": "out_of_scope", "basis": "inputSchema", "attributes": [{"name": "customer_id"}, {"name": "email"}],
      "outOfScope": ["email"], "schemaReceiptId": "schema"}),
    (None, frozenset({"schema"}),
     {"status": "out_of_scope", "basis": "inputSchema", "attributes": [{"name": "customer_id"}, {"name": "email"}],
      "outOfScope": ["email"], "schemaReceiptId": "schema"}),
    # A trace that may have missed an attribute can't show that only permitted ones moved, but it can show one that
    # isn't permitted.
    ({"attributes": read("customer_id"), "lineageIncomplete": True}, frozenset({"schema"}),
     {"status": "unknown", "basis": "columnLineage", "attributes": read("customer_id"), "lineageIncomplete": True,
      "reasonCode": "lineage_incomplete"}),
    ({"attributes": read("customer_id", "email"), "lineageIncomplete": True}, frozenset(),
     {"status": "out_of_scope", "basis": "columnLineage", "attributes": read("customer_id", "email"),
      "lineageIncomplete": True, "outOfScope": ["email"]}),
    # Paths merged into one observation where one path's lineage omits the dataset.
    ({"attributes": read("customer_id"), "lineageOmitsDataset": True}, frozenset(),
     {"status": "unknown", "basis": "columnLineage", "attributes": read("customer_id"), "lineageOmitsDataset": True,
      "reasonCode": "lineage_omits_dataset"}),
    ({"attributes": read("customer_id", kinds=("DIRECT", "INDIRECT"))}, frozenset({"schema"}),
     {"status": "permitted", "basis": "columnLineage", "attributes": read("customer_id", kinds=("DIRECT", "INDIRECT"))}),
], ids=["no-evidence", "omits", "omits-then-schema", "schema", "incomplete", "incomplete-out-of-scope", "merged-omits",
        "lineage-first"])
def test_each_basis_and_unknown_reason(evidence, columns_read, expected):
    assert check(_Revision("customer_id"), observation(evidence), columns_read) == expected


def test_only_an_input_schema_counts_as_the_columns_read():
    assert check(_Revision("customer_id"), observation(direction="outputs"), frozenset({"schema"})) == {
        "status": "unknown", "reasonCode": "no_column_evidence",
    }


# Integration: checks and the new finding in reports.


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        _configure(harness)
        # The consumer's job writes invoices on its own endpoint, so their lineage shows what it read.
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "billing.*", CONSUMER))
        harness.advance()
        yield harness


def observe(service, airflow_events, at, *, lineage=None, schema=None):
    """Ingest the Airflow fixture's run reading the customer table, and return its receipts.

    `lineage` maps each invoice field to the customer fields it came from, on an output of the run's final event.
    """
    updates = deepcopy(airflow_events)
    run = str(uuid4())
    for event in updates:
        event["run"]["runId"] = run
        event["eventTime"] = at
    if schema is not None:
        updates[0]["inputs"][0]["facets"]["schema"] = facet(SCHEMA, fields=list(schema))
    if lineage is not None:
        fields = {output: {"inputFields": [{**OBSERVED, "field": name, "transformations": [{"type": "DIRECT"}]}
                                           for name in names]} for output, names in lineage.items()}
        updates[-1]["outputs"] = [{"namespace": NAMESPACE, "name": "billing.invoice",
                                   "facets": {"columnLineage": facet(LINEAGE, fields=fields, dataset=[])}}]
    receipts = []
    for event in updates:
        response = service.ingest(event)
        assert response.status_code == 201, response.text
        receipts.append(response.json()["receiptId"])
    return receipts


def row(service, **params):
    service.advance()
    response = service.request("POST", REPORT, params=params, json={"reportEnd": END})
    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert len(rows) == 1
    return rows[0]


def summary(item):
    return {key: value for key, value in item.items() if key not in ("agreement",)}


@integration
def test_ac18_an_unpermitted_attribute_is_out_of_scope_above_drift_and_no_lineage_is_unknown(service, airflow_events,
                                                                                               openapi_contract):
    register(service, "2.1.0", CUSTOMER_ID, EMAIL)
    declare(service, permittedAttributes=["customer_id"],
            contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}])
    # The run reads a permitted attribute and one outside the list. Its schema also lacks an attribute the contract has.
    _, complete = observe(service, airflow_events, "2026-11-23T11:00:00Z",
                          lineage={"customer": ["customer_id"], "contact": ["email"]},
                          schema=[field("customer_id", "bigint")])
    # The same read again, with a full schema and without column lineage.
    observe(service, airflow_events, "2026-11-23T11:30:00Z", schema=[field("customer_id", "bigint"), field("email", "text")])

    result = row(service)
    outside, unknown = result["attributeChecks"]
    assert outside == {
        "status": "out_of_scope", "agreement": result["activeAgreement"], "eventTime": "2026-11-23T11:00:00Z",
        "basis": "columnLineage",
        "attributes": [{"name": "customer_id", "transformations": ["DIRECT"], "receipts": [complete]},
                       {"name": "email", "transformations": ["DIRECT"], "receipts": [complete]}],
        "outOfScope": ["email"],
    }
    assert summary(unknown) == {"status": "unknown", "eventTime": "2026-11-23T11:30:00Z", "reasonCode": "no_column_evidence"}
    assert [check["status"] for check in result["schemaChecks"]] == ["drift", "conforms"]

    assert (result["primary"], result["findings"]) == ("out_of_scope_attributes", ["out_of_scope_attributes", "drift"])
    finding = result["findingDetails"][0]
    assert finding["reason"] == "An observation shows attributes outside the agreement's permitted list"
    assert finding["attributeChecks"] == [outside]
    assert [item["eventTime"] for item in finding["observations"]] == ["2026-11-23T11:00:00Z"]
    assert complete in finding["evidenceReceipts"]
    assert row(service, finding="out_of_scope_attributes") == result
    documented(openapi_contract, "AttributeCheck", outside, unknown)
    _component_validator(openapi_contract, "Report").validate(service.report())
    observation = next(item for item in service.request("GET", "/api/v1/observations").json()["items"]
                       if item["edge"]["dataset"] == OBSERVED and "columnEvidence" in item)
    _component_validator(openapi_contract, "Observation").validate(observation)
    documented(openapi_contract, "ColumnEvidence", observation["columnEvidence"])

    # Checks are evaluated from normalized evidence, so raw reduction and a rebuild change no report.
    before = service.report()
    assert service.request("POST", REDUCE, "maintainer", params={"before": "2026-11-24T00:00:00Z"}).json()["removed"] > 0
    assert rebuild(service)["matchesActive"] is True
    assert service.report() == before


@integration
def test_a_flagged_sources_input_schema_counts_from_reports_at_later_checkpoints(service, airflow_events,
                                                                                  openapi_contract):
    declare(service, permittedAttributes=["customer_id"])
    shown, _ = observe(service, airflow_events, "2026-11-23T11:00:00Z",
                       schema=[field("customer_id", "bigint"), field("email", "text")])
    service.advance()
    issued = issue(service)
    unflagged = row(service)
    assert [summary(item) for item in unflagged["attributeChecks"]] == [
        {"status": "unknown", "eventTime": "2026-11-23T11:00:00Z", "reasonCode": "no_column_evidence"},
    ]
    assert unflagged["findings"] == ["governed_flow"]

    register_source(service, inputSchemaShowsColumnsRead=True)
    # A report at a checkpoint before the registration reads the source as it was.
    response = service.request("POST", REPORT, json={"reportEnd": END})
    assert response.json()["rows"][0]["attributeChecks"] == unflagged["attributeChecks"]

    flagged = row(service)
    check, = flagged["attributeChecks"]
    assert summary(check) == {
        "status": "out_of_scope", "eventTime": "2026-11-23T11:00:00Z", "basis": "inputSchema",
        "attributes": [{"name": "customer_id"}, {"name": "email"}], "outOfScope": ["email"],
        "schemaReceiptId": shown,
    }
    assert flagged["primary"] == "out_of_scope_attributes"
    documented(openapi_contract, "AttributeCheck", check)
    # The report issued before the change is unchanged, and the next issuance reads the flag.
    assert get_report(service, issued)["rows"][0]["attributeChecks"] == unflagged["attributeChecks"]
    reissued = get_report(service, issue(service))
    assert reissued["rows"][0]["findings"] == ["out_of_scope_attributes"]

    register_source(service)
    assert row(service)["attributeChecks"] == unflagged["attributeChecks"]
