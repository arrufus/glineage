"""M7 step 6: the contract CLI commands, the contract formats in the compatibility matrix, and release packaging."""

import json
from copy import deepcopy

import pytest

from conftest import CONFORMANCE, ROOT
from glineage import cli
from glineage.contract_adapters import contract_formats, enabled_adapters, odcs
from glineage.contract_registry import ContractRegistration, prepare
from test_m6_readiness import _tool


COMMAND = {"version": 1, "commandId": "crm-customer-2.1.0", "kind": "register_contract",
           "data": {"providerId": "store://crm", "type": "ODCS", "id": "crm-customer", "version": "2.1.0"}}
# Windows line endings and a non-ASCII character must reach the service unchanged, or the digest would differ.
DOCUMENT = "apiVersion: v3.2.0\r\nkind: DataContract\r\nid: crm-customer\r\nversion: 2.1.0\r\ndomain: Société\r\n"


@pytest.fixture
def sent(monkeypatch):
    requests = []

    def request(url, token, method, path, raw, wait, *, local_auth):
        requests.append((method, path, raw))
        return 201, {"receiptId": "00000000-0000-0000-0000-000000000000", "checkpoint": 3, "revisionId": "2.1.0"}

    monkeypatch.setenv("GLINEAGE_TOKEN", "test-contract-cli-token")
    monkeypatch.setattr(cli, "_call", request)
    return requests


def _files(tmp_path, command=COMMAND, document=DOCUMENT, suffix=".yaml"):
    command_file, document_file = tmp_path / "command.json", tmp_path / f"contract{suffix}"
    command_file.write_text(json.dumps(command), encoding="utf-8")
    document_file.write_bytes(document.encode("utf-8") if isinstance(document, str) else document)
    return command_file, document_file


def test_contract_register_adds_the_document_and_sends_the_same_bytes_each_time(tmp_path, sent):
    command_file, document_file = _files(tmp_path)
    for _ in range(2):
        assert cli.main(["contract", "register", str(command_file), "--document", str(document_file)]) == 0
    (method, path, first), (_, _, second) = sent
    assert (method, path) == ("POST", "/api/v1/registry/commands") and first == second
    posted = json.loads(first.decode("utf-8"))
    assert posted == {**COMMAND, "data": {**COMMAND["data"], "mediaType": "application/yaml", "document": DOCUMENT}}


@pytest.mark.parametrize("suffix,media_type", [(".yaml", "application/yaml"), (".YML", "application/yaml"),
                                               (".json", "application/json")])
def test_contract_register_takes_the_media_type_from_the_extension(tmp_path, sent, suffix, media_type):
    command_file, document_file = _files(tmp_path, suffix=suffix)
    assert cli.main(["contract", "register", str(command_file), "--document", str(document_file)]) == 0
    assert json.loads(sent[0][2])["data"]["mediaType"] == media_type


@pytest.mark.parametrize("change,suffix,message", [
    ({"data": {**COMMAND["data"], "document": "inline"}}, ".yaml", "Leave document and mediaType out"),
    ({"data": {**COMMAND["data"], "mediaType": "application/yaml"}}, ".yaml", "Leave document and mediaType out"),
    ({"kind": "supersede_contract_version"}, ".yaml", "kind register_contract"),
    ({"commandId": " "}, ".yaml", "stable commandId"),
    ({"version": "1"}, ".yaml", "version 1 registry command"),
    ({"data": ["not", "an", "object"]}, ".yaml", "needs a data object"),
    ({}, ".txt", "ending in .json, .yaml or .yml"),
], ids=["inline-document", "inline-media-type", "other-kind", "blank-command-id", "string-version", "data-list",
        "unknown-extension"])
def test_contract_register_refuses_a_file_it_cannot_complete(tmp_path, sent, capsys, change, suffix, message):
    command_file, document_file = _files(tmp_path, {**COMMAND, **change}, suffix=suffix)
    assert cli.main(["contract", "register", str(command_file), "--document", str(document_file)]) == 1
    assert message in capsys.readouterr().err and sent == []


def test_contract_register_refuses_a_document_that_is_not_utf8(tmp_path, sent, capsys):
    command_file, document_file = _files(tmp_path, document=b"domain: Soci\xe9t\xe9\n")
    assert cli.main(["contract", "register", str(command_file), "--document", str(document_file)]) == 1
    assert "not UTF-8 text" in capsys.readouterr().err and sent == []


@pytest.mark.parametrize("arguments,path", [
    ([], "/api/v1/contracts"),
    (["--provider", "store://crm", "--type", "ODCS", "--id", "crm-customer", "--version", "2.1.0"],
     "/api/v1/contracts?providerId=store%3A%2F%2Fcrm&type=ODCS&id=crm-customer&version=2.1.0"),
    (["--min-checkpoint", "4", "--cursor", "abc"], "/api/v1/contracts?minCheckpoint=4&cursor=abc"),
])
def test_contract_show_passes_its_filters(sent, arguments, path):
    assert cli.main(["--json", "contract", "show", *arguments]) == 0
    assert sent == [("GET", path, None)]


def test_operator_contract_document_needs_the_whole_identity(sent, capsys):
    with pytest.raises(SystemExit):
        cli.main(["operator", "contract-document", "--provider", "store://crm", "--type", "ODCS"])
    assert "--id" in capsys.readouterr().err
    assert cli.main(["--json", "operator", "contract-document", "--provider", "store://crm", "--type", "ODCS",
                     "--id", "crm-customer", "--version", "2.1.0"]) == 0
    assert sent[-1] == ("GET", "/api/v1/operator/contract-documents?providerId=store%3A%2F%2Fcrm&type=ODCS"
                               "&id=crm-customer&version=2.1.0", None)


def test_a_document_prints_exactly_as_registered(capsys):
    cli._show({"providerId": "store://crm", "type": "ODCS", "id": "crm-customer", "version": "2.1.0",
               "mediaType": "application/yaml", "digest": "sha256:" + "0" * 64, "document": DOCUMENT})
    assert capsys.readouterr().out == DOCUMENT


def test_a_contract_list_prints_one_line_for_each_version(capsys):
    parsed = {"adapter": {"name": "odcs", "version": "1.0.0"}, "format": {"type": "ODCS", "version": "v3.2.0"},
              "contract": {"id": "crm-customer", "version": "2.1.0"}, "datasets": [{}, {}]}
    cli._show({"checkpoint": 9, "cursor": "next", "items": [
        {"providerId": "store://crm", "type": "ODCS", "id": "crm-customer", "version": "2.1.0", "digest": "sha256:ab",
         "parsed": parsed}]})
    output = capsys.readouterr().out
    assert "Contracts at checkpoint 9" in output
    assert "store://crm  ODCS crm-customer 2.1.0  odcs 1.0.0 · v3.2.0 · 2 datasets  sha256:ab" in output
    assert "--cursor next" in output


def test_a_page_without_contracts_still_prints_as_json(capsys):
    cli._show({"checkpoint": 2, "items": [{"endpointId": "store://crm"}]})
    assert json.loads(capsys.readouterr().out) == {"checkpoint": 2, "items": [{"endpointId": "store://crm"}]}


def test_the_compatibility_matrix_names_each_contract_format():
    formats = {item["type"]: item for item in contract_formats()}
    assert set(formats) == {"ODCS", "GLINEAGE-TEST"}
    assert formats["ODCS"] == {
        "type": "ODCS", "adapter": {"name": "odcs", "version": "1.0.0"},
        "mediaTypes": ["application/json", "application/yaml"],
        "formatVersions": ["v3.0.0", "v3.0.1", "v3.0.2", "v3.1.0", "v3.2.0"], "enabledByDefault": True,
        "schemas": {version: {"file": name, "sha256": checksum}
                    for version, (name, checksum) in odcs.SCHEMA_REVISIONS.items()},
    }
    assert formats["GLINEAGE-TEST"]["enabledByDefault"] is False and "schemas" not in formats["GLINEAGE-TEST"]
    json.dumps(contract_formats())


def _evidence():
    verification = {
        "glineage": "0.1.0rc1", "backupRestore": {"matched": True}, "senderDowntime": "passed",
        "compatibility": {"preserved": {str(index): {"glineage": True, "marquez": True} for index in range(6)}},
        "contracts": {"formats": contract_formats(), "registered": {
            "adapter": {"name": "odcs", "version": "1.0.0"}, "format": {"type": "ODCS", "version": "v3.2.0"}}},
    }
    return verification, {"serviceVersion": "0.1.0rc1", "withinReferenceBudgets": True}


@pytest.mark.parametrize("change", [
    None,
    lambda evidence: evidence.pop("contracts"),
    lambda evidence: evidence["contracts"]["registered"]["adapter"].update(version="0.9.0"),
    lambda evidence: evidence["contracts"]["registered"]["format"].update(version="v2.2.2"),
    lambda evidence: evidence["compatibility"]["preserved"]["0"].update(marquez=False),
], ids=["qualified", "no-contract", "other-adapter-version", "unsupported-format", "facet-lost"])
def test_packaging_needs_a_contract_the_packaged_odcs_adapter_parsed(change):
    package = _tool("package_m5")
    verification, reference = _evidence()
    changed = deepcopy(verification)
    if change:
        change(changed)
    assert package.qualified(changed, reference, "0.1.0rc1") is (change is None)


def test_the_example_command_registers_the_conformance_contract(sent):
    """The guide's example file and the ODCS conformance contract make a registration the service accepts."""
    example = ROOT / "examples" / "contract-register.json"
    odcs_fixtures = CONFORMANCE / "contracts" / "odcs"
    assert cli.main(["contract", "register", str(example), "--document",
                     str(odcs_fixtures / "customer-contract.odcs.yaml")]) == 0
    data = ContractRegistration.model_validate(json.loads(sent[0][2])["data"]).model_dump(exclude_none=True)
    _, parsed = prepare(enabled_adapters(("ODCS",)), data)
    assert parsed == json.loads(odcs_fixtures.joinpath("customer-contract.parsed.json").read_text(encoding="utf-8"))
