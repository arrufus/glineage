"""M16 step 2: facet schema 0-3-0, which adds the share facet's read count, and observations that carry it.

0-3-0 is 0-2-0 with one more optional field, under its own identity. Ingest accepts 0-1-0, 0-2-0 and 0-3-0, in one
event if need be. The SDK writes 0-2-0 unless a facet has a read count, so a 0.2.x service accepts what it writes.
"""

from copy import deepcopy
import json

import pytest

from glineage.contracts import (
    COMPATIBLE_FACET_SCHEMA_URL, FACET_SCHEMA_URL, FACET_SCHEMAS, FACET_VERSIONS, SCHEMAS, ContractError, validate_facet,
    validate_run_event,
)
from glineage.sdk import run_event, share_facet
from test_m1_service import OBSERVATIONS
from test_m3_service import CUSTOMER, JOBS, NAMESPACE, PRODUCER, configure, event, ingest, service  # noqa: F401
from test_m10_read_apis import validate


CURRENT = "https://arrufus.github.io/glineage/spec/facets/0-3-0/GLineageFacets.json"
SHARE = "GlineageShareInputDatasetFacet"
PERIOD = {"start": "2026-11-23T10:00:00Z", "end": "2026-11-23T11:00:00Z"}


def share(schema=CURRENT, **values):
    return {"_producer": PRODUCER, "_schemaURL": f"{schema}#/$defs/{SHARE}", **values}


def test_0_3_0_is_0_2_0_with_a_read_count_under_its_own_identity():
    assert FACET_VERSIONS[-1] == "0-3-0" and FACET_SCHEMA_URL == CURRENT
    assert COMPATIBLE_FACET_SCHEMA_URL == CURRENT.replace("0-3-0", "0-2-0")
    previous = SCHEMAS.joinpath("GLineageFacets-0-2-0.json").read_text(encoding="utf-8")
    current = json.loads(SCHEMAS.joinpath("GLineageFacets-0-3-0.json").read_text(encoding="utf-8"))
    count = current["$defs"]["Share"]["properties"].pop("readCount")
    assert (count["type"], count["minimum"], count["maximum"]) == ("integer", 1, 2**53 - 1)
    renamed = previous.replace(COMPATIBLE_FACET_SCHEMA_URL, CURRENT).replace("0.2.0 facet", "0.3.0 facet")
    assert current == json.loads(renamed)


def test_a_read_count_is_a_positive_whole_number_and_needs_0_3_0():
    validate_facet(SHARE, share(period=PERIOD, readCount=10_000))
    # A read count alone is enough for a share facet.
    validate_facet(SHARE, share(readCount=1))
    for count in (0, -1, 1.5, "3", True, 2**53):
        with pytest.raises(ContractError):
            validate_facet(SHARE, share(readCount=count))
    with pytest.raises(ContractError):
        validate_facet(SHARE, share(COMPATIBLE_FACET_SCHEMA_URL, period=PERIOD, readCount=3))
    for version in FACET_VERSIONS:
        validate_facet(SHARE, share(FACET_SCHEMAS[version]["$id"], period=PERIOD))


def test_one_event_can_mix_facet_versions(airflow_events):
    update = deepcopy(airflow_events[0])
    update["inputs"] = [
        {"namespace": NAMESPACE, "name": "a", "inputFacets": {"glineage_share": share(COMPATIBLE_FACET_SCHEMA_URL,
                                                                                         period=PERIOD)}},
        {"namespace": NAMESPACE, "name": "b", "inputFacets": {"glineage_share": share(period=PERIOD, readCount=4)}},
    ]
    validate_run_event(update)


def test_the_sdk_writes_0_2_0_unless_a_facet_has_a_read_count():
    plain = share_facet(PRODUCER, "input", period=PERIOD)
    assert plain["_schemaURL"] == f"{COMPATIBLE_FACET_SCHEMA_URL}#/$defs/{SHARE}"
    counted = share_facet(PRODUCER, "input", period=PERIOD, read_count=10_000)
    assert counted["_schemaURL"] == f"{CURRENT}#/$defs/{SHARE}" and counted["readCount"] == 10_000
    with pytest.raises(ContractError):
        share_facet(PRODUCER, "input", period=PERIOD, read_count=0)


@pytest.mark.integration
def test_an_observation_and_a_report_row_carry_the_read_count(service, openapi_contract):
    configure(service)
    facets = {"glineage_share": share_facet(PRODUCER, "input", period=PERIOD, read_count=10_000)}
    update = event("11:00", inputs=[{"namespace": NAMESPACE, "name": CUSTOMER, "inputFacets": facets}])
    ingest(service, update)
    plain = event("11:30", inputs=[{"namespace": NAMESPACE, "name": CUSTOMER}])
    ingest(service, plain)
    service.advance()
    response = service.request("GET", OBSERVATIONS)
    assert response.status_code == 200, response.text
    validate(openapi_contract, OBSERVATIONS, response.json())
    counts = {item["eventTime"]: item.get("readCount") for item in response.json()["items"]}
    assert counts == {"2026-11-23T11:00:00Z": 10_000, "2026-11-23T11:30:00Z": None}
    counted = next(item for item in response.json()["items"] if "readCount" in item)
    assert counted["reportedPeriods"] == [PERIOD]
    # The provenance keeps the share facet, with its count as a whole number.
    assert counted["deliveredForms"][0]["share"]["readCount"] == 10_000
    row, = service.report()["rows"]
    assert sorted(item.get("readCount", 0) for item in row["observations"]) == [0, 10_000]


@pytest.mark.integration
def test_the_service_serves_every_accepted_facet_version(service):
    for version in FACET_VERSIONS:
        response = service.request("GET", f"/spec/facets/{version}/GLineageFacets.json")
        assert response.status_code == 200
        assert response.content == SCHEMAS.joinpath(f"GLineageFacets-{version}.json").read_bytes()


def test_the_published_schemas_include_0_3_0():
    import importlib
    import sys
    from conftest import ROOT
    sys.path.insert(0, str(ROOT / "tools"))
    published = dict(importlib.import_module("publish_schemas").documents())
    assert published[CURRENT] == SCHEMAS.joinpath("GLineageFacets-0-3-0.json").read_bytes()


def test_a_summary_event_with_counted_reads_is_an_ordinary_run_event():
    facets = {"glineage_share": share_facet(PRODUCER, "input", period=PERIOD, read_count=3)}
    built = run_event(PRODUCER, event_type="RUNNING", event_time=PERIOD["end"], run_id="0b5a4f4e-8f59-4c55-9d43-5a2f1f9a7f10",
                      job={"namespace": JOBS, "name": "pricing-api"},
                      inputs=[{"namespace": NAMESPACE, "name": CUSTOMER, "inputFacets": facets}])
    assert built["inputs"][0]["inputFacets"]["glineage_share"]["readCount"] == 3
