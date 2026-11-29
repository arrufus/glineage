"""M7 step 1: the contract adapter interface, the interface tests every adapter must pass, and the adapter setting.

The interface tests run once for each adapter GLineage knows, with that adapter's cases in conformance/contracts/.
A new adapter joins the suite by registering in KNOWN_ADAPTERS and adding its cases.
"""

import json
import os
import socket

import pytest
from pydantic import ValidationError

from conftest import CONFORMANCE
from glineage import api
from glineage.auth import AuthConfig, Authenticator
from glineage.contract_adapters import (
    FAILURE_CODES, KNOWN_ADAPTERS, AdapterDefect, AdapterFailure, GlineageTestAdapter, OdcsAdapter, ParsedContract,
    enabled_adapters, parse_contract,
)
from glineage.contract_adapters.base import AdapterIdentity, ContractIdentity, Dataset, FormatIdentity, Property


FIXTURES = CONFORMANCE / "contracts"
# Every adapter's cases include these, so each one is shown to refuse the same problems.
REQUIRED_CASES = {"unreadable", "nesting-too-deep", "duplicate-dataset-name", "duplicate-property-path"}


def _manifest(adapter):
    return json.loads(FIXTURES.joinpath(adapter.name, "cases.json").read_text(encoding="utf-8"))


def _cases(expectation):
    for adapter in KNOWN_ADAPTERS.values():
        for case in _manifest(adapter)["cases"]:
            if expectation in case["expect"]:
                yield pytest.param(adapter, case, id=f"{adapter.name}:{case['id']}")


def _document(adapter, case):
    # Exact bytes: newline translation would change the document, and with it the digest registration computes.
    return FIXTURES.joinpath(adapter.name, case["document"]).read_bytes().decode("utf-8")


def _parse(adapter, case, *, document=None, media_type=None, **identity):
    contract = {**case["contract"], **identity}
    return parse_contract(
        adapter, _document(adapter, case) if document is None else document, media_type or case["mediaType"],
        contract_id=contract["id"], version=contract["version"],
    )


def _expected(adapter, case):
    return json.loads(FIXTURES.joinpath(adapter.name, case["expect"]["parsed"]).read_text(encoding="utf-8"))


@pytest.mark.parametrize("adapter", KNOWN_ADAPTERS.values(), ids=lambda adapter: adapter.name)
def test_every_adapter_has_its_interface_cases(adapter):
    manifest = _manifest(adapter)
    identities = [case["id"] for case in manifest["cases"]]
    assert manifest["version"] == 1 and manifest["contractType"] == adapter.contract_type
    assert len(set(identities)) == len(identities)
    assert REQUIRED_CASES <= set(identities)
    assert any("parsed" in case["expect"] for case in manifest["cases"])
    for case in manifest["cases"]:
        assert FIXTURES.joinpath(adapter.name, case["document"]).is_file()
        assert case["mediaType"] in adapter.media_types
        failure = case["expect"].get("failure")
        assert failure is None or failure["code"] in FAILURE_CODES - {"contract_identity_mismatch"}


@pytest.mark.parametrize("adapter,case", _cases("parsed"))
def test_a_valid_document_parses_to_its_expected_record(adapter, case):
    result = _parse(adapter, case)
    assert isinstance(result, ParsedContract), result
    assert result.document() == _expected(adapter, case)
    assert result.adapter == AdapterIdentity(name=adapter.name, version=adapter.version)
    assert result.format.type == adapter.contract_type
    # The record round-trips through its own model, as projection will read it back from the ledger.
    assert ParsedContract.model_validate(result.document(), strict=False) == result


@pytest.mark.parametrize("adapter,case", _cases("parsed"))
def test_parsing_the_same_document_twice_gives_the_same_record(adapter, case):
    first, second = _parse(adapter, case), _parse(adapter, case)
    assert json.dumps(first.document()) == json.dumps(second.document())


@pytest.mark.parametrize("adapter,case", _cases("parsed"))
def test_parsing_needs_no_network_or_environment(adapter, case, monkeypatch):
    expected = _parse(adapter, case).document()
    document = _document(adapter, case)

    def refuse(*args, **kwargs):
        raise AssertionError("An adapter must not use the network")

    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse)
    for name in list(os.environ):
        monkeypatch.delenv(name)
    assert _parse(adapter, case, document=document).document() == expected


@pytest.mark.parametrize("adapter,case", _cases("failure"))
def test_an_invalid_document_fails_with_its_code_and_pointer(adapter, case):
    result = _parse(adapter, case)
    expected = case["expect"]["failure"]
    assert isinstance(result, AdapterFailure), result
    assert (result.code, result.pointer) == (expected["code"], expected["pointer"])
    assert result.message


@pytest.mark.parametrize("adapter,case", _cases("parsed"))
@pytest.mark.parametrize("field", ["id", "version"])
def test_a_document_for_another_contract_or_version_is_refused(adapter, case, field):
    named = case["contract"][field] + "-other"
    result = _parse(adapter, case, **{field: named})
    assert isinstance(result, AdapterFailure)
    assert result.code == "contract_identity_mismatch"
    assert result.detail == {"field": field, "documentValue": case["contract"][field], "commandValue": named}


@pytest.mark.parametrize("adapter,case", _cases("parsed"))
def test_a_media_type_the_adapter_does_not_read_is_unreadable(adapter, case):
    result = _parse(adapter, case, media_type="text/plain")
    assert isinstance(result, AdapterFailure) and result.code == "contract_unreadable"
    assert result.detail == {"mediaType": "text/plain"}


@pytest.mark.parametrize("adapter,case", _cases("parsed"))
def test_text_that_is_not_unicode_is_unreadable(adapter, case):
    # A JSON request can carry a lone surrogate escape, which has no UTF-8 encoding.
    result = _parse(adapter, case, document="\ud800")
    assert isinstance(result, AdapterFailure) and result.code == "contract_unreadable"


class _Broken:
    contract_type, name, version, media_types = "BROKEN", "broken", "1.0.0", frozenset({"application/json"})

    def __init__(self, result):
        self.result = result

    def parse(self, document, media_type):
        return self.result


def _record(adapter_name="broken", contract_type="BROKEN"):
    return ParsedContract(
        adapter=AdapterIdentity(name=adapter_name, version="1.0.0"), format=FormatIdentity(type=contract_type, version="1"),
        contract=ContractIdentity(id="c", version="1"), datasets=[],
    )


@pytest.mark.parametrize("result", [
    {"not": "a record"},
    _record(adapter_name="impostor"),
    _record(contract_type="OTHER"),
    AdapterFailure("digest_mismatch", "Only the registry checks digests"),
    AdapterFailure("contract_identity_mismatch", "Only the shared check compares identities"),
])
def test_an_adapter_that_breaks_the_interface_is_a_defect(result):
    with pytest.raises(AdapterDefect):
        parse_contract(_Broken(result), "{}", "application/json", contract_id="c", version="1")


def test_the_parsed_record_keeps_dataset_names_and_property_paths_unique():
    customer = Property(path=["customer_id"], name="customer_id", required=True)
    with pytest.raises(ValidationError, match="Property paths must be unique"):
        Dataset(name="customers", identities=[], unjoined=[], properties=[customer, customer])
    dataset = Dataset(name="customers", identities=[], unjoined=[], properties=[customer]).model_dump(mode="json")
    with pytest.raises(ValidationError, match="Dataset names must be unique"):
        ParsedContract.model_validate({**_record().document(), "datasets": [dataset, dataset]}, strict=False)


@pytest.mark.parametrize("change", [
    {"required": "yes"}, {"path": []}, {"classification": ""}, {"name": "x" * 513}, {"name": "nul\x00"}, {"extra": 1},
])
def test_the_parsed_record_refuses_values_outside_its_model(change):
    with pytest.raises(ValidationError):
        Property.model_validate({"path": ["customer_id"], "name": "customer_id", "required": True, **change})


_AUTH = ('{"mode":"development","principals":{"reader":{"permissions":["graph:read"]}},'
         '"tokens":{"fixture-reader-token-at-least-24":"reader"}}')


def _start(tmp_path, monkeypatch, adapters=None):
    auth_file = tmp_path / "auth.json"
    auth_file.write_text(_AUTH)
    monkeypatch.setenv("GLINEAGE_DSN", "postgresql://example.invalid/test")
    monkeypatch.setenv("GLINEAGE_AUTH_FILE", str(auth_file))
    monkeypatch.setenv("GLINEAGE_ENABLE_DEV_TOKENS", "1")
    if adapters is None:
        monkeypatch.delenv("GLINEAGE_CONTRACT_ADAPTERS", raising=False)
    else:
        monkeypatch.setenv("GLINEAGE_CONTRACT_ADAPTERS", adapters)
    return api.from_env()


def test_only_the_odcs_adapter_is_enabled_by_default(tmp_path, monkeypatch):
    enabled = _start(tmp_path, monkeypatch).state.contract_adapters
    assert list(enabled) == ["ODCS"] and isinstance(enabled["ODCS"], OdcsAdapter)
    assert list(_start(tmp_path, monkeypatch, "").state.contract_adapters) == []


@pytest.mark.parametrize("value", ["GLINEAGE-TEST", " GLINEAGE-TEST "])
def test_the_setting_enables_the_named_adapters(value, tmp_path, monkeypatch):
    enabled = _start(tmp_path, monkeypatch, value).state.contract_adapters
    assert list(enabled) == ["GLINEAGE-TEST"] and isinstance(enabled["GLINEAGE-TEST"], GlineageTestAdapter)


@pytest.mark.parametrize("value", ["NOT-A-FORMAT", "glineage-test", "GLINEAGE-TEST,GLINEAGE-TEST", "GLINEAGE-TEST,"])
def test_an_unknown_or_repeated_adapter_stops_startup_with_a_named_message(value, tmp_path, monkeypatch):
    with pytest.raises(api.ConfigurationError) as stopped:
        _start(tmp_path, monkeypatch, value)
    message = str(stopped.value)
    assert message.startswith("glineage: GLINEAGE_CONTRACT_ADAPTERS must be") and "GLINEAGE-TEST" in message


def test_the_application_refuses_an_unknown_adapter():
    auth = Authenticator(AuthConfig.model_validate_json(_AUTH))
    with pytest.raises(ValueError, match="No contract adapter handles NOT-A-FORMAT"):
        api.create_app("postgresql://example.invalid/test", auth, contract_adapters=("NOT-A-FORMAT",))
    assert list(enabled_adapters(["GLINEAGE-TEST"])) == ["GLINEAGE-TEST"]
