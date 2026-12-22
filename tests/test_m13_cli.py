"""M13 step 3: sending and checking folders of command files of any kind."""

import json

from fastapi.testclient import TestClient
import pytest

from glineage import cli
from glineage.cli_onboarding import build
from test_m1_service import Harness, authentication, endpoint, mapping, token
from test_m2_service import CONSUMER, NAMESPACE, PROVIDER, proposal, transition
from test_m13_checks import state


pytestmark = pytest.mark.integration


@pytest.fixture
def service(empty_schema, monkeypatch):
    auth = authentication({
        "operator": {"permissions": ["registry:write", "agreement:write", "graph:read", "diagnostics:read"],
                     "partyIds": ["crm-team"]},
        "reader": {"permissions": ["graph:read"]},
    })
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        harness.calls = []

        def request(url, bearer, method, path, raw, wait, *, local_auth):
            harness.calls.append((method, path))
            response = client.request(method, path, content=raw, headers={
                "Authorization": f"Bearer {bearer}", "Content-Type": "application/json"})
            return response.status_code, response.json()

        monkeypatch.setattr(cli, "_call", request)
        monkeypatch.setenv("GLINEAGE_TOKEN", token("operator"))
        yield harness


def run(*arguments, as_json=False):
    return cli.main([*(["--json"] if as_json else []), *arguments])


def write(folder, name, document):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return path


def folder_of_commands(tmp_path):
    """Endpoints, a mapping and an agreement's proposal and activation, named so name order is send order."""
    commands = [build("register_endpoint", endpoint(PROVIDER, partyId="crm-team")),
                build("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team")),
                build("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER)),
                build("propose_agreement", proposal()),
                build("activate_agreement", transition())]
    folder = tmp_path / "commands"
    # Written out of order, so only sorting by name sends them in order.
    for number, command in reversed(list(enumerate(commands, 1))):
        write(folder, f"20261221T100000000000Z-{number:02d}-{command['commandId']}.json", command)
    return folder, commands


def test_a_folder_of_mixed_kinds_is_sent_in_name_order_and_replays_to_its_receipts(service, tmp_path, capsys):
    folder, commands = folder_of_commands(tmp_path)
    assert run("registry", "send", str(folder), as_json=True) == 0
    sent = json.loads(capsys.readouterr().out)
    assert [item["commandId"] for item in sent] == [command["commandId"] for command in commands]
    assert {item["status"] for item in sent} == {201}
    assert run("registry", "send", str(folder), as_json=True) == 0
    again = json.loads(capsys.readouterr().out)
    assert {item["status"] for item in again} == {200}
    assert [item["result"] for item in again] == [item["result"] for item in sent]

    assert run("registry", "send", str(folder)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith(f"-01-{commands[0]['commandId']}.json: register_endpoint (already sent) · receipt "
                             f"{sent[0]['result']['receiptId']} at checkpoint {sent[0]['result']['checkpoint']}")


def test_sending_stops_at_the_first_refusal(service, tmp_path, capsys):
    folder, commands = folder_of_commands(tmp_path)
    # The activation before its proposal: the registry refuses it, and the last file isn't sent.
    (folder / next(path.name for path in folder.iterdir() if "-04-" in path.name)).rename(folder / "zz-proposal.json")
    assert run("registry", "send", str(folder)) == 1
    captured = capsys.readouterr()
    assert "Refused, after 3 of 5 files" in captured.out and "agreement_not_found" in captured.err
    assert [path for method, path in service.calls].count("/api/v1/registry/commands") == 4


def test_check_records_nothing_and_exits_one_when_a_file_would_be_refused(service, tmp_path, capsys):
    folder, commands = folder_of_commands(tmp_path)
    before = state(service)
    assert run("registry", "send", "--check", str(folder)) == 0
    assert state(service) == before
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Checked 5 files after ledger position") and "Nothing was recorded" in lines[0]
    assert lines[4].endswith("propose_agreement would be accepted · revision v1 proposed, 0 edges")
    assert lines[5].endswith("activate_agreement would be accepted · revision v1 active, 0 edges")

    files = sorted(folder.iterdir())
    assert run("registry", "send", str(files[0])) == 0
    capsys.readouterr()
    # A file already sent repeats its receipt.
    assert run("registry", "send", "--check", str(files[0]), str(files[1]), str(files[2]), as_json=True) == 0
    checked = json.loads(capsys.readouterr().out)
    assert [item["outcome"] for item in checked["outcomes"]] == ["already_recorded", "accepted", "accepted"]
    assert checked["outcomes"][0]["file"] == str(files[0])
    # The activation before its proposal would be refused, and the check stops there.
    assert run("registry", "send", "--check", str(files[1]), str(files[4]), str(files[3])) == 1
    lines = capsys.readouterr().out.splitlines()
    assert "activate_agreement would be refused · 404 agreement_not_found" in lines[-2]
    assert lines[-1].endswith("propose_agreement not checked, after the refusal")


def test_files_are_read_before_any_is_sent(service, tmp_path, capsys):
    folder, commands = folder_of_commands(tmp_path)
    contract = build("register_contract", {"providerId": PROVIDER, "type": "ODCS", "id": "crm", "version": "1"})
    write(folder, "zz-contract.json", contract)
    assert run("registry", "send", str(folder)) == 1
    assert "glineage contract register" in capsys.readouterr().err and service.calls == []
    (folder / "zz-contract.json").write_text("not json", encoding="utf-8")
    assert run("registry", "send", str(folder)) == 1
    assert "is not a UTF-8 JSON command file" in capsys.readouterr().err and service.calls == []
    (folder / "zz-contract.json").unlink()
    write(folder, "zz-version.json", {**commands[0], "version": 2})
    assert run("registry", "send", "--check", str(folder)) == 1
    assert "not a version 1 registry command file" in capsys.readouterr().err and service.calls == []
    assert run("registry", "send", str(tmp_path / "missing")) == 1
    assert "No command file or folder" in capsys.readouterr().err
    (tmp_path / "empty").mkdir()
    assert run("registry", "send", str(tmp_path / "empty")) == 1
    assert "hold no .json command files" in capsys.readouterr().err


def test_check_takes_at_most_fifty_files(service, tmp_path, capsys):
    folder = tmp_path / "many"
    for number in range(51):
        command = build("register_endpoint", endpoint(f"store://{number}"))
        write(folder, f"{number:03d}.json", command)
    assert run("registry", "send", "--check", str(folder)) == 1
    assert "--check takes at most 50 files at once" in capsys.readouterr().err and service.calls == []


def test_check_needs_a_write_grant(service, tmp_path, capsys, monkeypatch):
    folder, _ = folder_of_commands(tmp_path)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("reader"))
    assert run("registry", "send", "--check", str(folder)) == 1
    assert "forbidden" in capsys.readouterr().err
