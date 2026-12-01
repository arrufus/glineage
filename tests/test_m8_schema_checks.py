"""M8 step 3: schema checks against the contract an agreement cites, and Drift from a missing or retyped attribute."""

from copy import deepcopy
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from conftest import CONFORMANCE
from glineage.contract_join import Candidate, Join, RegisteredContract
from glineage.schema_checks import SchemaChecks, compare, same_type
from test_api_and_conformance import _component_validator
from test_m1_service import Harness, authentication, register_source
from test_m2_service import CUSTOMER, NAMESPACE, declare
from test_m3_service import REDUCE, facet, rebuild
from test_m7_projection import PRINCIPALS, _configure
from test_m7_registration import digest, post, registration


integration = pytest.mark.integration
SCHEMA = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json"
STATISTICS = "https://openlineage.io/spec/facets/1-0-2/InputStatisticsInputDatasetFacet.json"
OBSERVED = {"namespace": NAMESPACE, "name": CUSTOMER}
TEST_ADAPTER = {"name": "glineage-test", "version": "1.0.0"}
ODCS_CUSTOMER = json.loads(CONFORMANCE.joinpath("contracts", "odcs", "customer-contract.parsed.json").read_text())


def field(name, kind=None, *children, **marks):
    item = {"name": name, **({"type": kind} if kind else {}), **marks}
    return {**item, "fields": list(children)} if children else item


def documented(openapi_contract, component, *documents):
    """Validate documents against an OpenAPI component that also declares every field they have."""
    declared = set(openapi_contract["components"]["schemas"][component]["properties"])
    for document in documents:
        _component_validator(openapi_contract, component).validate(document)
        assert set(document) <= declared, set(document) - declared


def prop(*path, physical=None, logical=None):
    item = {"path": list(path), "name": path[-1], "required": False}
    if physical:
        item["physicalType"] = physical
    if logical:
        item["logicalType"] = logical
    return item


@pytest.mark.parametrize("expected,observed,same", [
    ("BIGINT", "bigint", True),
    ("character  varying(255)", "VARCHAR", True),
    ("varchar(255)", "varchar(100)", False),
    ("numeric(10, 2)", "decimal(10,2)", True),
    ("int", "int4", True),
    ("integer", "INT", True),
    ("int8", "bigint", True),
    ("bool", "boolean", True),
    ("timestamp(3) with time zone", "timestamptz", True),
    ("timestamp without time zone", "timestamp", True),
    ("timestamp", "timestamptz", False),
    ("int4[]", "integer []", True),
    ("integer", "bigint", False),
    ("text", "string", False),
    ("struct<id:int>", "STRUCT<id:int>", True),
    ("struct<id:int>", "struct<id:integer>", False),
])
def test_types_compare_after_case_whitespace_parameters_and_aliases(expected, observed, same):
    assert same_type(expected, observed) is same
    assert same_type(observed, expected) is same


def test_nested_and_array_paths_follow_the_contracts_physical_names():
    observed = [
        field("customer_id", "BIGINT"), field("email", "varchar"),
        field("address", "struct", field("city", "string")),
        field("tags", "array", field("_element", "string")),
        field("orders", "array"),
    ]
    assert compare(ODCS_CUSTOMER["datasets"][0]["properties"], observed) == {
        "missing": [["address", "postcode"]],
        "retyped": [{"path": ["email"], "expected": "text", "observed": "varchar"}],
        # An observed array that doesn't list its items can't show whether they match.
        "presenceUnchecked": [{"path": ["orders", "[]"], "reason": "fields_not_listed"}],
        "typeUnchecked": [["address"], ["address", "city"], ["tags"], ["tags", "[]"], ["orders"]],
    }


def test_only_the_outermost_missing_or_added_structure_is_listed_and_case_differences_are_hinted():
    properties = [prop("ID", physical="int"), prop("address"), prop("address", "city", physical="text"),
                  prop("profile"), prop("profile", "tier", physical="text")]
    observed = [
        field("id", "int"),
        field("profile", "struct", field("tier", "text"), field("score", "int", field("raw", "int"))),
        field("extra", "struct", field("inner", "text")),
    ]
    assert compare(properties, observed) == {
        "missing": [["ID"], ["address"]],
        "added": [["id"], ["profile", "score"], ["extra"]],
        "typeUnchecked": [["profile"]],
        "caseHints": [{"contract": ["ID"], "observed": ["id"]}],
    }
    # A structure the contract leaves undescribed adds nothing beneath it.
    assert compare([prop("profile")], [field("profile", "struct", field("tier", "text"))]) == {
        "typeUnchecked": [["profile"]],
    }


def test_truncated_fields_and_a_columns_read_schema_leave_presence_unchecked():
    properties = [prop("customer_id", physical="bigint"), prop("deep"), prop("deep", "leaf", physical="text"),
                  prop("email", physical="text")]
    observed = [field("customer_id", "text"), field("deep", "struct", fieldsTruncated=True)]
    assert compare(properties, observed) == {
        "missing": [["email"]], "retyped": [{"path": ["customer_id"], "expected": "bigint", "observed": "text"}],
        "presenceUnchecked": [{"path": ["deep", "leaf"], "reason": "fields_truncated"}],
        "typeUnchecked": [["deep"]],
    }
    # A schema of the columns read can't show a missing attribute, but it still shows a retyped or added one.
    assert compare(properties, [*observed, field("note", "text")], columns_read=True) == {
        "retyped": [{"path": ["customer_id"], "expected": "bigint", "observed": "text"}],
        "added": [["note"]],
        "presenceUnchecked": [{"path": ["deep", "leaf"], "reason": "fields_truncated"},
                              {"path": ["email"], "reason": "schema_shows_columns_read"}],
        "typeUnchecked": [["deep"]],
    }


class _Catalog:
    def __init__(self, join, reference):
        self.join, self.reference = join, reference

    def joins(self, revision, namespace, name):
        return [(self.reference, self.join)]


class _Revision:
    def reference(self):
        return {"agreementId": "agreement", "revisionId": "v1", "activationReceiptId": "activation"}


def test_a_columns_read_flag_applies_only_to_a_schema_the_run_read():
    contract = RegisteredContract("GLINEAGE-TEST", "crm-customer", "2.1.0", "sha256:document", "registration",
                                  {"adapter": TEST_ADAPTER, "datasets": []})
    dataset = {"name": "customers", "properties": [prop("customer_id", physical="bigint"), prop("email", physical="text")]}
    reference = {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0",
                 "datasets": [{"contractDataset": "customers", **OBSERVED}]}
    checks = SchemaChecks(_Catalog(Join((Candidate(contract, dataset, "mapping"),)), reference), frozenset({"flagged"}))

    def check(direction):
        origin = {"dataset": OBSERVED, "direction": direction, "schema": {"fields": [field("customer_id", "int8")]},
                  "schemaReceiptId": "flagged"}
        result, = checks.checks(_Revision(), {"eventTime": "2026-11-23T11:00:00Z", "originDatasets": [origin]},
                                NAMESPACE, CUSTOMER)
        return result

    read = check("inputs")
    assert read == {
        "status": "conforms", "agreement": _Revision().reference(), "eventTime": "2026-11-23T11:00:00Z",
        "contractRef": {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"},
        "contract": {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0", "digest": "sha256:document",
                     "receiptId": "registration", "adapter": TEST_ADAPTER, "dataset": "customers", "join": "mapping"},
        "presenceUnchecked": [{"path": ["email"], "reason": "schema_shows_columns_read"}],
        "schemaReceiptId": "flagged",
    }
    # A provider's output schema describes the dataset it wrote, whatever the source's input schemas show.
    written = check("outputs")
    assert (written["status"], written["missing"], "presenceUnchecked" in written) == ("drift", [["email"]], False)


# Integration: checks in reports.


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("ODCS", "GLINEAGE-TEST"))
    with TestClient(harness.app) as client:
        harness.client = client
        _configure(harness)
        harness.advance()
        yield harness


def contract_property(name, physical):
    return {"name": name, "physicalType": physical}


def register(service, version, *properties):
    """Register a GLINEAGE-TEST version of crm-customer whose one dataset derives the observed identity."""
    document = json.dumps({"format": "glineage-test-contract/1", "id": "crm-customer", "version": version, "datasets": [
        {"name": "customers", "openLineage": OBSERVED, "properties": list(properties)},
    ]}, indent=2) + "\n"
    response = post(service, registration(document, version=version), actor="provider")
    assert response.status_code == 201, response.text
    return {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": version, "digest": digest(document),
            "receiptId": response.json()["receiptId"], "adapter": TEST_ADAPTER, "dataset": "customers", "join": "derived"}


def observe(service, airflow_events, at, fields=None, *, rows=None):
    """Ingest the Airflow fixture's run reading the customer table, and return the receipt of its first event."""
    updates = deepcopy(airflow_events)
    run = str(uuid4())
    for event in updates:
        event["run"]["runId"] = run
        event["eventTime"] = at
    read = updates[0]["inputs"][0]
    if fields is not None:
        read["facets"]["schema"] = facet(SCHEMA, fields=fields)
    if rows is not None:
        read["inputFacets"] = {"inputStatistics": facet(STATISTICS, rowCount=rows)}
    receipts = []
    for event in updates:
        response = service.ingest(event)
        assert response.status_code == 201, response.text
        receipts.append(response.json()["receiptId"])
    return receipts[0]


def row(service):
    service.advance()
    rows = service.report()["rows"]
    assert len(rows) == 1
    return rows[0]


def summary(check):
    """What a check found, without the agreement and evidence references every check carries."""
    return {key: value for key, value in check.items() if key not in ("agreement", "contractRef", "schemaReceiptId")}


CUSTOMER_ID, EMAIL, REGION = (contract_property("customer_id", "bigint"), contract_property("email", "text"),
                              contract_property("region", "text"))


@integration
def test_ac17_dropped_and_retyped_attributes_drift_an_added_one_warns_and_no_schema_is_unknown(service, airflow_events,
                                                                                                 openapi_contract):
    contract = register(service, "2.1.0", CUSTOMER_ID, EMAIL, REGION)
    declare(service, contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}])
    shown = observe(service, airflow_events, "2026-11-23T11:00:00Z",
                    [field("customer_id", "string"), field("region", "TEXT"), field("loyalty_tier", "text")])
    observe(service, airflow_events, "2026-11-23T11:30:00Z")

    result = row(service)
    drifted, unknown = result["schemaChecks"]
    assert drifted == {
        "status": "drift", "agreement": result["activeAgreement"], "eventTime": "2026-11-23T11:00:00Z",
        "contractRef": {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"},
        # The check names the contract version and the adapter that parsed it (AC-22).
        "contract": contract,
        "missing": [["email"]],
        "retyped": [{"path": ["customer_id"], "expected": "bigint", "observed": "string"}],
        "added": [["loyalty_tier"]],
        "schemaReceiptId": shown,
    }
    assert summary(unknown) == {"status": "unknown", "eventTime": "2026-11-23T11:30:00Z", "contract": contract,
                                "reasonCode": "no_schema_evidence"}
    assert (result["primary"], result["findings"]) == ("drift", ["drift"])
    # The agreement permits every attribute, so it has no attribute checks.
    assert "attributeChecks" not in result
    finding, = result["findingDetails"]
    assert finding["reason"] == "An observed schema drops or retypes a contract attribute"
    assert finding["schemaChecks"] == [drifted] and "checks" not in finding
    assert [item["eventTime"] for item in finding["observations"]] == ["2026-11-23T11:00:00Z"]
    assert {shown, contract["receiptId"]} <= set(finding["evidenceReceipts"])

    documented(openapi_contract, "SchemaCheck", drifted, unknown)

    # Checks are evaluated from normalized evidence, so raw reduction and a rebuild change no report.
    before = service.report()
    _component_validator(openapi_contract, "Report").validate(before)
    assert service.request("POST", REDUCE, "maintainer", params={"before": "2026-11-24T00:00:00Z"}).json()["removed"] > 0
    assert rebuild(service)["matchesActive"] is True
    assert service.report() == before


@integration
def test_under_a_range_data_conforms_to_any_covered_version_and_otherwise_drifts_against_the_highest(service,
                                                                                                    airflow_events):
    older = register(service, "2.0.0", CUSTOMER_ID, EMAIL)
    newer = register(service, "2.1.0", CUSTOMER_ID, EMAIL, REGION)
    register(service, "3.0.0", CUSTOMER_ID)
    declare(service, contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer",
                                    "versionRange": {"min": "2.0.0", "max": "2.9.0"}}])
    observe(service, airflow_events, "2026-11-23T11:00:00Z", [field("customer_id", "int8"), field("email", "text")])
    observe(service, airflow_events, "2026-11-23T11:30:00Z", [field("customer_id", "int8")])

    conforming, drifting = row(service)["schemaChecks"]
    assert summary(conforming) == {"status": "conforms", "eventTime": "2026-11-23T11:00:00Z", "contract": older}
    assert summary(drifting) == {"status": "drift", "eventTime": "2026-11-23T11:30:00Z", "contract": newer,
                                 "missing": [["email"], ["region"]]}
    assert conforming["contractRef"]["versionRange"] == {"min": "2.0.0", "max": "2.9.0"}


@integration
def test_a_flagged_sources_input_schema_cant_show_missing_attributes_but_still_shows_retyped_ones(service,
                                                                                                    airflow_events,
                                                                                                    openapi_contract):
    contract = register(service, "2.1.0", CUSTOMER_ID, EMAIL)
    declare(service, contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}])
    observe(service, airflow_events, "2026-11-23T11:00:00Z", [field("customer_id", "bigint")])
    observe(service, airflow_events, "2026-11-23T11:30:00Z", [field("customer_id", "text")])
    assert [summary(check) for check in row(service)["schemaChecks"]] == [
        {"status": "drift", "eventTime": "2026-11-23T11:00:00Z", "contract": contract, "missing": [["email"]]},
        {"status": "drift", "eventTime": "2026-11-23T11:30:00Z", "contract": contract, "missing": [["email"]],
         "retyped": [{"path": ["customer_id"], "expected": "bigint", "observed": "text"}]},
    ]

    # Reports read the registration at their checkpoint, so the flag changes the next report.
    register_source(service, inputSchemaShowsColumnsRead=True)
    unchecked = [{"path": ["email"], "reason": "schema_shows_columns_read"}]
    result = row(service)
    assert [summary(check) for check in result["schemaChecks"]] == [
        {"status": "conforms", "eventTime": "2026-11-23T11:00:00Z", "contract": contract, "presenceUnchecked": unchecked},
        {"status": "drift", "eventTime": "2026-11-23T11:30:00Z", "contract": contract, "presenceUnchecked": unchecked,
         "retyped": [{"path": ["customer_id"], "expected": "bigint", "observed": "text"}]},
    ]
    assert [item["eventTime"] for item in result["findingDetails"][0]["observations"]] == ["2026-11-23T11:30:00Z"]
    documented(openapi_contract, "SchemaCheck", *result["schemaChecks"])


@integration
def test_an_odcs_contract_checks_nested_and_array_attributes_and_names_its_adapter(service, airflow_events,
                                                                                    openapi_contract):
    document = CONFORMANCE.joinpath("contracts", "odcs", "customer-contract.odcs.json").read_text()
    response = post(service, registration(document, type="ODCS"), actor="provider")
    assert response.status_code == 201, response.text
    # The contract derives a production identity, so the agreement maps its dataset to the one observed.
    declare(service, contractRefs=[{"type": "ODCS", "id": "crm-customer", "version": "2.1.0",
                                    "datasets": [{"contractDataset": "customers", **OBSERVED}]}])
    observe(service, airflow_events, "2026-11-23T11:00:00Z", [
        field("customer_id", "BIGINT"), field("email", "text"),
        field("address", "struct", field("city", "string")),
        field("tags", "array", field("_element", "string")),
        field("orders", "array", field("_element", "struct", field("order_id", "string"), field("total", "double"))),
    ])

    check, = row(service)["schemaChecks"]
    assert summary(check) == {
        "status": "drift", "eventTime": "2026-11-23T11:00:00Z",
        "contract": {"type": "ODCS", "id": "crm-customer", "version": "2.1.0", "digest": digest(document),
                     "receiptId": response.json()["receiptId"], "adapter": {"name": "odcs", "version": "1.0.0"},
                     "dataset": "customers", "join": "mapping"},
        "missing": [["address", "postcode"]],
        "typeUnchecked": [["address"], ["address", "city"], ["tags"], ["tags", "[]"], ["orders"], ["orders", "[]"],
                          ["orders", "[]", "order_id"], ["orders", "[]", "total"]],
    }
    documented(openapi_contract, "SchemaCheck", check)


def register_other(service, contract_id, *datasets):
    """Register version 1.0.0 of another GLINEAGE-TEST contract with the given datasets."""
    document = json.dumps({"format": "glineage-test-contract/1", "id": contract_id, "version": "1.0.0",
                           "datasets": list(datasets)}, indent=2) + "\n"
    response = post(service, registration(document, id=contract_id, version="1.0.0"), actor="provider")
    assert response.status_code == 201, response.text


@integration
def test_a_reference_that_cant_be_joined_gives_an_unknown_check_and_the_flow_stays_governed(service, airflow_events,
                                                                                             openapi_contract):
    stale = "sha256:" + "0" * 64
    registered = register(service, "2.1.0", CUSTOMER_ID)
    twin = {"openLineage": OBSERVED, "properties": [CUSTOMER_ID]}
    register_other(service, "crm-twins", {"name": "customers", **twin}, {"name": "clients", **twin})
    register_other(service, "crm-elsewhere", {"name": "customers", "properties": [CUSTOMER_ID],
                                              "openLineage": {"namespace": "postgres://crm-db:5432", "name": CUSTOMER}})
    declare(service, contractRefs=[
        {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0", "digest": stale},
        {"type": "GLINEAGE-TEST", "id": "crm-orders", "version": "1.0.0"},
        {"type": "GLINEAGE-TEST", "id": "crm-twins", "version": "1.0.0"},
        {"type": "GLINEAGE-TEST", "id": "crm-elsewhere", "version": "1.0.0"},
    ])
    shown = observe(service, airflow_events, "2026-11-23T11:00:00Z", [field("customer_id", "bigint")])

    result = row(service)
    mismatch, unregistered, ambiguous, elsewhere = result["schemaChecks"]
    assert mismatch == {
        "status": "unknown", "agreement": result["activeAgreement"], "eventTime": "2026-11-23T11:00:00Z",
        "contractRef": {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0", "digest": stale},
        "reasonCode": "contract_digest_mismatch", "declaredDigest": stale,
        "registered": [{"version": "2.1.0", "digest": registered["digest"]}],
        "schemaReceiptId": shown,
    }
    assert (unregistered["reasonCode"], unregistered["contractRef"]["id"]) == ("contract_not_registered", "crm-orders")
    assert (ambiguous["reasonCode"], ambiguous["versions"]) == (
        "join_ambiguous", [{"version": "1.0.0", "contractDatasets": ["clients", "customers"]}])
    assert elsewhere["reasonCode"] == "dataset_not_joined" and "contractDataset" not in elsewhere
    assert result["findings"] == ["governed_flow"]
    documented(openapi_contract, "SchemaCheck", *result["schemaChecks"])


@integration
def test_schema_drift_joins_movement_drift_in_one_finding(service, airflow_events, openapi_contract):
    register(service, "2.1.0", CUSTOMER_ID, EMAIL)
    declare(service, volumeLimits={"unit": "rows", "basis": "delivery", "min": 1, "max": 5},
            contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}])
    observe(service, airflow_events, "2026-11-23T11:00:00Z", [field("customer_id", "bigint")], rows=100)

    result = row(service)
    finding, = result["findingDetails"]
    assert finding["reason"] == ("Measured cadence or volume exceeds the agreement tolerance, and an observed schema "
                                 "drops or retypes a contract attribute")
    assert finding["checks"] == result["volumeChecks"] and finding["schemaChecks"] == result["schemaChecks"]
    assert [check["status"] for check in (*finding["checks"], *finding["schemaChecks"])] == ["drift", "drift"]
    assert len(finding["observations"]) == 1
    _component_validator(openapi_contract, "Report").validate(service.report())
