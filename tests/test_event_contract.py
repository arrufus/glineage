from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json

from jsonschema import Draft202012Validator
import pytest

from glineage.contracts import (
    ContractError,
    FACET_SCHEMA,
    OPENLINEAGE_SCHEMA,
    RUN_SCHEMA_URL,
    SCHEMAS,
    parse_run_event,
    validate_run_event,
)

from conftest import CONFORMANCE


FACET_EXAMPLES = json.loads(CONFORMANCE.joinpath("facet-examples.json").read_text(encoding="utf-8"))


def _attach(event, location, key, value):
    node = event
    for step in location[:-1]:
        node = node[step]
    node.setdefault(location[-1], {})[key] = value


def test_packaged_schemas_are_valid_and_vendor_copy_is_unchanged():
    Draft202012Validator.check_schema(OPENLINEAGE_SCHEMA)
    Draft202012Validator.check_schema(FACET_SCHEMA)
    raw_schema = SCHEMAS.joinpath("vendor", "OpenLineage-2-0-2.json").read_bytes()
    assert sha256(raw_schema).hexdigest() == "69f68bee00b9beac88a87059c0102410e7bb05f3f43c46d02a0409831eceb0d2"


def test_plain_airflow_capture(airflow_events):
    start, complete = airflow_events
    assert [start["eventType"], complete["eventType"]] == ["START", "COMPLETE"]
    assert start["run"]["runId"] == complete["run"]["runId"]
    assert start["job"]["name"] == "glineage_m0.read_customers"
    assert start["inputs"][0]["name"] == "crm.public.customer"
    assert complete["inputs"] == []
    for event in airflow_events:
        assert event["schemaURL"] == RUN_SCHEMA_URL
        entities = [event["run"], event["job"], *event["inputs"], *event["outputs"]]
        for entity in entities:
            for container in ("facets", "inputFacets", "outputFacets"):
                assert all(not key.startswith("glineage_") for key in entity.get(container, {}))
        validate_run_event(event)


@pytest.mark.parametrize("example", FACET_EXAMPLES, ids=lambda case: case["className"])
@pytest.mark.parametrize("variant", ["valid", "invalid"])
def test_facet_placement_shapes(airflow_events, example, variant):
    event = airflow_events[0]
    event["outputs"] = [{"namespace": "postgresql://warehouse", "name": "crm.public.out"}]
    _attach(event, example["location"], example["key"], example[variant])
    if variant == "valid":
        validate_run_event(event)
    else:
        with pytest.raises(ContractError) as failed:
            validate_run_event(event)
        assert failed.value.code == "invalid_facet"
        assert failed.value.path[: len(example["location"]) + 1] == (*example["location"], example["key"])


def test_dataset_endpoint_facet_can_appear_on_outputs(airflow_events):
    event = airflow_events[0]
    event["outputs"] = [deepcopy(event["inputs"][0])]
    example = next(item for item in FACET_EXAMPLES if item["className"] == "GlineageEndpointDatasetFacet")
    _attach(event, ["outputs", 0, "facets"], example["key"], example["valid"])
    validate_run_event(event)


@pytest.mark.parametrize("location", [["job", "facets"], ["run", "facets"], ["inputs", 0, "outputFacets"]])
def test_rejects_misplaced_glineage_agreement(airflow_events, location):
    event = airflow_events[0]
    example = next(item for item in FACET_EXAMPLES if item["className"] == "GlineageAgreementInputDatasetFacet")
    _attach(event, location, example["key"], example["valid"])
    with pytest.raises(ContractError) as failed:
        validate_run_event(event)
    assert failed.value.code == "invalid_facet_placement"


def test_rejects_wrong_facet_schema_pointer(airflow_events):
    event = airflow_events[0]
    example = FACET_EXAMPLES[0]
    misplaced = {**example["valid"], "_schemaURL": FACET_EXAMPLES[1]["valid"]["_schemaURL"]}
    _attach(event, example["location"], example["key"], misplaced)
    with pytest.raises(ContractError) as failed:
        validate_run_event(event)
    assert failed.value.code == "invalid_facet"


def test_boundary_endpoint_requires_counterparty_and_direction(airflow_events):
    event = airflow_events[0]
    example = FACET_EXAMPLES[0]
    boundary = {**example["valid"], "endpointType": "boundary"}
    _attach(event, example["location"], example["key"], boundary)
    with pytest.raises(ContractError) as failed:
        validate_run_event(event)
    assert failed.value.code == "invalid_facet"
    boundary.update(direction="outbound", counterparty={"name": "Example", "type": "partner"})
    validate_run_event(event)


@pytest.mark.parametrize("field", ["eventType", "run", "schemaURL", "job"])
def test_required_run_fields(airflow_events, field):
    event = airflow_events[0]
    del event[field]
    with pytest.raises(ContractError) as failed:
        validate_run_event(event)
    assert failed.value.code == "malformed_event"


def test_static_event_has_diagnostic(airflow_events):
    event = airflow_events[0]
    del event["run"]
    del event["eventType"]
    event["schemaURL"] = OPENLINEAGE_SCHEMA["$id"]
    with pytest.raises(ContractError) as failed:
        validate_run_event(event)
    assert failed.value.code == "unsupported_event"


def test_event_schema_is_allowlisted_without_loading_remote_urls(airflow_events):
    event = airflow_events[0]
    event["schemaURL"] = "https://invalid.example/run.json"
    with pytest.raises(ContractError) as failed:
        validate_run_event(event)
    assert failed.value.code == "unsupported_schema"


def test_unknown_external_facet_is_opaque(airflow_events):
    event = airflow_events[0]
    event["job"]["facets"]["external_test"] = {
        "_producer": "https://example.org/producer",
        "_schemaURL": "https://unreachable.example/schema.json",
        "customValue": {"columns": [1, None, "kept"]},
    }
    original = deepcopy(event)
    validate_run_event(event)
    assert event == original


@pytest.mark.parametrize("body", [b"\xff", b"{", b"[]", b'{"a": 1, "a": 2}', b'{"a": NaN}'])
def test_malformed_json_is_diagnosable(body):
    with pytest.raises(ContractError) as failed:
        parse_run_event(body)
    assert failed.value.code == "malformed_event"


def test_parser_preserves_numeric_precision(airflow_events):
    raw = json.dumps(airflow_events[0])[:-1] + ', "measurement": 0.12345678901234567890}'
    assert parse_run_event(raw.encode())["measurement"] == Decimal("0.12345678901234567890")
