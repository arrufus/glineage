from copy import deepcopy
from datetime import datetime
import json

from jsonschema import Draft202012Validator
from openapi_spec_validator import validate
import pytest
from referencing import Registry, Resource

from conftest import CONFORMANCE, OPENAPI_PATH, ROOT
from glineage.contracts import FACET_SCHEMAS, OPENLINEAGE_SCHEMA, validate_run_event


CASE_SCHEMA = json.loads(CONFORMANCE.joinpath("case-v1.schema.json").read_text(encoding="utf-8"))
CASES = sorted(CONFORMANCE.glob("*.case.json"))
CASE_VALIDATOR = Draft202012Validator(CASE_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
# Case format 2 adds harvested coverage counts. A case states the format it was written in.
CASE_VALIDATORS = {
    version: Draft202012Validator(json.loads(CONFORMANCE.joinpath(f"case-v{version}.schema.json").read_text(
        encoding="utf-8")), format_checker=Draft202012Validator.FORMAT_CHECKER)
    for version in (1, 2)
}


def test_openapi_validates(openapi_contract):
    validate(openapi_contract, base_uri=OPENAPI_PATH.as_uri())
    assert openapi_contract["security"] == [{"bearer": []}]
    paths = openapi_contract["paths"]
    assert paths["/api/v1/lineage"]["post"]["x-permission"] == "ingest:write"
    assert paths["/api/v1/operator/diagnostics/{receiptId}"]["get"]["x-permission"] == "diagnostics:read"
    assert paths["/api/v1/reports"]["post"]["x-permission"] == "report:issue"
    assert paths["/api/v1/reports/preview"]["post"]["x-permission"] == "graph:read"
    for path in ("/api/v1/reports/preview", "/api/v1/reports"):
        assert paths[path]["post"]["responses"]["202"]["$ref"].endswith("/Pending")
    assert set(paths["/api/v1/lineage"]["post"]["responses"]) >= {"200", "201", "400", "401", "403", "409", "422"}


def test_openapi_has_no_empty_values(openapi_contract):
    """An unquoted comma in a flow mapping makes YAML split a description into a key with no value."""
    def empty(node, path):
        items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
        for key, value in items:
            if value is None:
                yield "/".join((*path, str(key)))
            yield from empty(value, (*path, str(key)))

    assert list(empty(openapi_contract, ())) == []


def _component_validator(contract, name):
    contract_uri = OPENAPI_PATH.as_uri()
    vendor_uri = ROOT.joinpath("src/glineage/schemas/vendor/OpenLineage-2-0-2.json").as_uri()
    registry = Registry().with_resources(
        (
            (contract_uri, Resource.from_contents({"$schema": CASE_SCHEMA["$schema"], **contract})),
            (vendor_uri, Resource.from_contents(OPENLINEAGE_SCHEMA)),
        )
    )
    return Draft202012Validator(
        {"$ref": f"{contract_uri}#/components/schemas/{name}"},
        registry=registry,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def test_receipt_pending_and_correction_contracts(openapi_contract, airflow_events):
    uuid = "b8db7701-1b0e-4bff-8d10-80468e5b51f4"
    receipt = _component_validator(openapi_contract, "Receipt")
    receipt.validate({"receiptId": uuid, "checkpoint": 2, "receivedAt": "2026-11-23T10:00:00Z"})
    assert not receipt.is_valid({"receiptId": uuid, "checkpoint": -1})

    pending = _component_validator(openapi_contract, "Pending")
    pending.validate({"status": "pending", "checkpoint": 9, "minCheckpoint": 10})
    assert not pending.is_valid({"status": "ready", "checkpoint": 9, "minCheckpoint": 10})

    correction = _component_validator(openapi_contract, "EventCorrection")
    base = {"commandId": "correction-1", "supersedesReceiptId": uuid, "reason": "Operator review"}
    correction.validate({**base, "action": "withdraw"})
    correction.validate({**base, "action": "replace", "replacement": airflow_events[0]})
    assert not correction.is_valid({**base, "action": "replace"})
    assert not correction.is_valid({**base, "action": "withdraw", "replacement": airflow_events[0]})


def test_coverage_command_requires_interval_or_repair_reference(openapi_contract):
    validator = _component_validator(openapi_contract, "CoverageCommand")
    data = {"commandId": "scope-command", "scopeId": "crm-share"}
    validator.validate({**data, "kind": "heartbeat"})
    assert not validator.is_valid({**data, "kind": "checkpoint"})
    assert not validator.is_valid({**data, "kind": "repair", "reason": "Backfilled"})


def test_report_contract_supports_empty_coverage_and_no_primary_finding(openapi_contract):
    validator = _component_validator(openapi_contract, "Report")
    end = "2026-11-23T12:00:00Z"
    empty_counts = {
        "total": 0,
        "instrumented": 0,
        "silent": 0,
        "unobserved": 0,
        "fractions": {"instrumented": None, "silent": None, "unobserved": None},
    }
    report = {
        "reportEnd": end,
        "checkpoint": 0,
        "ruleVersion": "mvp-draft-1",
        "request": {"reportEnd": end},
        "settings": {},
        "coverage": {"endpoints": empty_counts, "edges": empty_counts, "lowEdgeCoverage": None},
        "rows": [],
    }
    validator.validate(report)
    row = {
        "edge": {"providerId": "store://crm", "consumerId": "app://billing", "dataset": {"namespace": "warehouse", "name": "customer"}},
        "window": {"start": "2026-11-23T11:45:00Z", "end": end},
        "primary": None,
        "findings": [],
        "coverage": {
            "level": "instrumented",
            "reason": "Checkpoint complete through 11:00",
            "through": "2026-11-23T11:00:00Z",
            "pending": {"start": "2026-11-23T11:00:00Z", "end": end},
        },
    }
    validator.validate({**report, "rows": [row]})
    row["primary"] = "unsupported_finding"
    assert not validator.is_valid({**report, "rows": [row]})


@pytest.mark.parametrize("path", CASES, ids=lambda path: path.stem)
def test_ordered_conformance_examples_match_contracts(path, openapi_contract):
    document = json.loads(path.read_text(encoding="utf-8"))
    validator = CASE_VALIDATORS[document["version"]]
    Draft202012Validator.check_schema(validator.schema)
    validator.validate(document)
    # A case pins the schema versions it was written against. Each must still be accepted.
    assert document["schemaVersions"]["openLineage"] == OPENLINEAGE_SCHEMA["$id"]
    assert document["schemaVersions"]["glineageFacets"] in {schema["$id"] for schema in FACET_SCHEMAS.values()}

    components = {
        "registry": "RegistryCommand",
        "coverage": "CoverageCommand",
        "correct": "EventCorrection",
        "preview": "ReportRequest",
        "issue": "ReportRequest",
    }
    validators = {op: _component_validator(openapi_contract, name) for op, name in components.items()}
    codes = openapi_contract["components"]["schemas"]["FindingCode"]["enum"]
    instants = []
    checkpoint = 0
    # An import appends a proposal for each item it proposes, which case format 1 doesn't state. After one, the next
    # checkpoint a step states can be past the import's own.
    after_import = False
    for step in document["steps"]:
        instant = datetime.fromisoformat(step["at"])
        instants.append(instant)
        if step["op"] == "ingest":
            if "eventRef" in step:
                ref = step["eventRef"]
                events = json.loads(CONFORMANCE.joinpath(ref["file"]).read_text(encoding="utf-8"))
                event = events[ref["index"]]
            else:
                event = step["payload"]
            validate_run_event(event)
            assert datetime.fromisoformat(event["eventTime"]) <= instant
        else:
            validators[step["op"]].validate(step["payload"])

        expect = step["expect"]
        kind = step["payload"].get("kind") if step["op"] == "registry" else None
        if expect["status"] == 200 and step["op"] == "registry":
            # A repeat returns the original receipt.
            assert expect["checkpoint"] <= checkpoint
            continue
        # Issuing a report records it, and appends nothing to the ledger.
        stated = checkpoint + 1 if expect["status"] == 201 and step["op"] != "issue" else checkpoint
        assert expect["checkpoint"] == stated or after_import and expect["checkpoint"] > stated
        checkpoint, after_import = expect["checkpoint"], kind == "import_agreements" and expect["status"] == 201
        if "report" not in expect:
            continue
        report = expect["report"]
        assert report["K"] == checkpoint == step["payload"]["minCheckpoint"]
        assert report["T"] == step["payload"]["reportEnd"]
        assert datetime.fromisoformat(report["T"]) <= instant
        assert report["coverage"]["edges"]["total"] == len(report["rows"])
        for count in report["coverage"].values():
            assert count["total"] == sum(count.get(status, 0)
                                         for status in ("instrumented", "harvested", "silent", "unobserved"))
        for row in report["rows"]:
            assert row["primary"] is None or row["primary"] in codes
    assert instants == sorted(instants)


def test_case_schema_requires_one_event_source_and_report_expectation():
    case = json.loads(CONFORMANCE.joinpath("plain-airflow.case.json").read_text(encoding="utf-8"))
    double_source = deepcopy(case)
    double_source["steps"][5]["payload"] = {}
    assert not CASE_VALIDATOR.is_valid(double_source)
    del case["steps"][-1]["expect"]["report"]
    assert not CASE_VALIDATOR.is_valid(case)


def test_openapi_codes_match_the_rules_that_produce_them(openapi_contract):
    from typing import get_args

    from glineage import attribute_checks, contract_join, schema_checks
    from glineage.api import Finding
    from glineage.models import SourceCommand
    from glineage.reconciliation import FINDING_ORDER

    schemas = openapi_contract["components"]["schemas"]
    # FindingCode lists the codes in precedence order, as reports rank them.
    assert tuple(schemas["FindingCode"]["enum"]) == FINDING_ORDER == get_args(Finding)
    schema_check = schemas["SchemaCheck"]["properties"]
    assert set(schema_check["reasonCode"]["enum"]) == {
        contract_join.CONTRACT_NOT_REGISTERED, contract_join.DATASET_NOT_JOINED, contract_join.JOIN_AMBIGUOUS,
        contract_join.CONTRACT_DIGEST_MISMATCH, schema_checks.NO_SCHEMA_EVIDENCE,
    }
    assert set(schema_check["presenceUnchecked"]["items"]["properties"]["reason"]["enum"]) == {
        schema_checks.FIELDS_NOT_LISTED, schema_checks.FIELDS_TRUNCATED, schema_checks.SCHEMA_SHOWS_COLUMNS_READ,
    }
    attribute_check = schemas["AttributeCheck"]["properties"]
    assert set(attribute_check["reasonCode"]["enum"]) == {
        attribute_checks.NO_COLUMN_EVIDENCE, attribute_checks.LINEAGE_OMITS_DATASET, attribute_checks.LINEAGE_INCOMPLETE,
    }
    assert set(attribute_check["basis"]["enum"]) == {attribute_checks.COLUMN_LINEAGE, attribute_checks.INPUT_SCHEMA}
    assert set(schemas["SourceRegistration"]["properties"]) == set(SourceCommand.model_fields)


def test_source_registration_contract_accepts_the_columns_read_flag(openapi_contract):
    validator = _component_validator(openapi_contract, "RegistryCommand")
    command = {"version": 1, "commandId": "source", "kind": "register_source"}
    data = {"sourceId": "airflow-fixture", "environment": "production",
            "jobScopes": [{"namespace": "glineage-m0-airflow", "name": "*"}]}
    validator.validate({**command, "data": data})
    validator.validate({**command, "data": {**data, "inputSchemaShowsColumnsRead": True}})
    assert not validator.is_valid({**command, "data": {**data, "inputSchemaShowsColumnsRead": "yes"}})
    assert not validator.is_valid({**command, "data": {**data, "inputSchemasShowColumnsRead": True}})
