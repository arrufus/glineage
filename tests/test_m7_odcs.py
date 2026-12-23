"""M7 step 4: the ODCS adapter's pinned schemas, its YAML reader, and ODCS registration through the service.

The shared interface suite in test_m7_adapters.py runs the ODCS adapter's 29 conformance cases. These tests cover
what is specific to ODCS.
"""

from hashlib import sha256
import json
import math

from fastapi.testclient import TestClient
import pytest

from conftest import CONFORMANCE, ROOT
from glineage.contract_adapters import KNOWN_ADAPTERS, OdcsAdapter, ParsedContract, parse_contract
from glineage.contract_adapters import odcs
from glineage.contract_adapters.yaml_document import YamlRefused, load_yaml
from glineage.contracts import SCHEMAS
from test_m1_service import Harness, authentication, endpoint
from test_m7_registration import digest, post


FIXTURES = CONFORMANCE / "contracts" / "odcs"
CUSTOMER = FIXTURES.joinpath("customer-contract.odcs.yaml").read_bytes().decode("utf-8")
PROVIDER = "store://crm"


def test_every_accepted_version_has_a_pinned_schema_that_matches_its_checksum():
    assert list(odcs.SCHEMA_REVISIONS) == ["v3.0.0", "v3.0.1", "v3.0.2", "v3.1.0", "v3.2.0"]
    for name, checksum in odcs.SCHEMA_REVISIONS.values():
        assert sha256(SCHEMAS.joinpath("vendor", name).read_bytes()).hexdigest() == checksum
    notice = SCHEMAS.joinpath("vendor", "NOTICE.txt").read_text(encoding="utf-8")
    assert "7c7597ee04ec58f67ea4a9cbcddab2043ff7d01f" in notice and "Apache License 2.0" in notice


def test_a_changed_vendored_schema_stops_the_adapter_loading():
    name, checksum = odcs.SCHEMA_REVISIONS["v3.2.0"]
    with pytest.raises(RuntimeError, match="does not match its pinned checksum"):
        odcs._validator(name, "0" * 64)
    assert odcs._validator(name, checksum) is not None


@pytest.mark.parametrize("text,value", [
    # YAML 1.1 reads each of these differently. Contract documents use the YAML 1.2 core schema.
    ("value: no", "no"), ("value: NO", "NO"), ("value: yes", "yes"), ("value: on", "on"), ("value: off", "off"),
    ("value: y", "y"), ("value: 2026-11-01", "2026-11-01"), ("value: 2026-11-01T09:00:00Z", "2026-11-01T09:00:00Z"),
    ("value: 017", 17), ("value: 1_000", "1_000"), ("value: 12:30", "12:30"), ("value: 0b101", "0b101"),
    ("value: 0o17", 15), ("value: 0x1F", 31), ("value: -17", -17), ("value: +17", 17),
    ("value: true", True), ("value: False", False), ("value: TRUE", True),
    ("value: 1.10", 1.1), ("value: 2.1.0", "2.1.0"), ("value: 1e3", 1000.0), ("value: -.inf", -math.inf),
    ("value: ~", None), ("value: null", None), ("value:", None), ('value: "no"', "no"), ("value: '017'", "017"),
])
def test_yaml_scalars_follow_the_yaml_1_2_core_schema(text, value):
    assert load_yaml(text) == {"value": value}


def test_yaml_nan_reads_as_a_number():
    assert math.isnan(load_yaml("value: .nan")["value"])


@pytest.mark.parametrize("text,message", [
    ("a: &x 1\nb: *x", "Anchors and aliases"),
    ("a: !!int 1", "Explicit tags"),
    ("a: !custom value", "Explicit tags"),
    ("<<: {a: 1}", "Merge keys"),
    ("a: 1\na: 2", "appears twice"),
    ("1: one", "keys must be strings"),
    ("true: yes", "keys must be strings"),
    ("? [a]\n: 1", "keys must be strings"),
    ("a: 1\n---\nb: 2", "not valid YAML"),
    ("", "empty"),
    ("a: [1, 2", "not valid YAML"),
    ("a:\n\tb: 1", "not valid YAML"),
    ("a: \x01", "not valid YAML"),
    ("a: \ud800", "not valid YAML"),
])
def test_yaml_features_replay_cannot_rely_on_are_refused(text, message):
    with pytest.raises(YamlRefused, match=message) as refused:
        load_yaml(text)
    assert refused.value.too_deep is False


def test_a_quoted_merge_key_is_an_ordinary_key():
    assert load_yaml('"<<": {a: 1}') == {"<<": {"a": 1}}


def test_yaml_nesting_is_bounded_like_json_events():
    assert load_yaml("a: " + "[" * 63 + "]" * 63)
    with pytest.raises(YamlRefused) as refused:
        load_yaml("a: " + "[" * 64 + "]" * 64)
    assert refused.value.too_deep is True


def test_the_customer_contract_reads_the_same_as_yaml_and_json():
    adapter = KNOWN_ADAPTERS["ODCS"]
    as_yaml = parse_contract(adapter, CUSTOMER, "application/yaml", contract_id="crm-customer", version="2.1.0")
    as_json = parse_contract(adapter, FIXTURES.joinpath("customer-contract.odcs.json").read_text(encoding="utf-8"),
                             "application/json", contract_id="crm-customer", version="2.1.0")
    assert isinstance(as_yaml, ParsedContract) and as_yaml == as_json
    assert load_yaml(CUSTOMER)["tenant"] == "NO"


def test_the_parsed_record_leaves_out_free_text():
    parsed = OdcsAdapter().parse(FIXTURES.joinpath("bitol-full-example.odcs.yaml").read_text(encoding="utf-8"),
                                 "application/yaml").document()
    text = json.dumps(parsed)
    for phrase in ("Provides core payment metrics", "Keeper of the grail", "priceAmount", "transformLogic", "quality"):
        assert phrase not in text


def test_the_sdist_includes_the_yaml_fixtures():
    assert "recursive-include conformance *.json *.jsonl *.yaml" in ROOT.joinpath("MANIFEST.in").read_text(encoding="utf-8")


@pytest.fixture
def service(empty_schema):
    auth = authentication({"steward": {"permissions": ["contract:write", "graph:read"], "partyIds": ["crm-team"]}})
    # No contract_adapters option: the service runs with its default, the ODCS adapter.
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
        harness.advance()
        yield harness


def odcs_registration(document=CUSTOMER, **changes):
    return {"providerId": PROVIDER, "type": "ODCS", "id": "crm-customer", "version": "2.1.0",
            "mediaType": "application/yaml", "document": document, **changes}


@pytest.mark.integration
def test_ac16_with_an_odcs_contract(service):
    first = post(service, odcs_registration(digest=digest(CUSTOMER)), command_id="crm-customer-2.1.0")
    assert first.status_code == 201, first.text
    assert post(service, odcs_registration(digest=digest(CUSTOMER)), command_id="crm-customer-2.1.0").json() == first.json()

    changed = CUSTOMER.replace("domain: crm", "domain: sales")
    conflict = post(service, odcs_registration(changed))
    assert (conflict.status_code, conflict.json()["code"]) == (409, "contract_version_conflict")
    mismatch = post(service, odcs_registration(changed, version="2.2.0", digest=digest(CUSTOMER)))
    assert (mismatch.status_code, mismatch.json()["code"]) == (422, "digest_mismatch")

    service.advance()
    [item] = service.request("GET", "/api/v1/contracts", params={"type": "ODCS"}).json()["items"]
    expected = json.loads(FIXTURES.joinpath("customer-contract.parsed.json").read_text(encoding="utf-8"))
    assert item["parsed"] == expected and item["mediaType"] == "application/yaml"


@pytest.mark.integration
def test_an_odcs_document_the_adapter_refuses_names_its_location(service):
    response = post(service, odcs_registration(FIXTURES.joinpath("property-without-name.odcs.yaml").read_text()))
    assert response.status_code == 422
    body = response.json()
    assert (body["code"], body["path"], body["documentPath"]) == ("contract_invalid", "/data/document",
                                                                  "/schema/0/properties/0")
    assert post(service, odcs_registration(type="GLINEAGE-TEST")).json()["code"] == "unsupported_contract_type"
