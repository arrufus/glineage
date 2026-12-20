"""M12 step 2: accepting suggestions from the CLI, the flag forms, and saved command files."""

import json

from fastapi.testclient import TestClient
import pytest
import yaml

from glineage import cli
from glineage import cli_onboarding as onboarding
from glineage.cli_onboarding import build, command_id, save
from test_m1_service import Harness, authentication, token
from test_m3_service import JOBS, NAMESPACE, data, event


REGISTRY = "/api/v1/registry/commands"


# Building and saving commands


def test_command_ids_derive_from_content_and_basis():
    data = {"sourceId": "billing-airflow", "environment": "production", "jobScopes": []}
    assert command_id("register_source", data) == command_id("register_source", dict(reversed(data.items())))
    assert command_id("register_source", data, 3) != command_id("register_source", data, 4)
    assert command_id("register_source", data).startswith("cli-register_source-")
    assert build("register_source", data) == {"version": 1, "commandId": command_id("register_source", data),
                                              "kind": "register_source", "data": data}


def test_saved_commands_keep_their_order_and_never_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(onboarding, "_stamp", lambda: "20261220T101500Z")
    commands = [build("register_endpoint", {"endpointId": "store://a"}), build("set_alias", {"fromEndpointId": "x"})]
    paths = save(tmp_path / "commands", commands)
    assert [path.name for path in paths] == [f"20261220T101500Z-01-{commands[0]['commandId']}.json",
                                             f"20261220T101500Z-02-{commands[1]['commandId']}.json"]
    assert [json.loads(path.read_text()) for path in sorted(paths)] == commands
    with pytest.raises(FileExistsError):
        save(tmp_path / "commands", commands)
    assert [json.loads(path.read_text()) for path in sorted(paths)] == commands


@pytest.fixture
def sent(monkeypatch):
    requests = []

    def request(url, token, method, path, raw, wait, *, local_auth):
        requests.append((method, path, json.loads(raw) if raw else None))
        return 201, {"receiptId": "00000000-0000-0000-0000-000000000000", "checkpoint": 3}

    monkeypatch.setenv("GLINEAGE_TOKEN", "test-onboarding-cli-token")
    monkeypatch.setattr(cli, "_call", request)
    return requests


def test_source_register_builds_its_command_from_flags_and_saves_it(sent, tmp_path):
    assert cli.main(["source", "register", "--source-id", "billing-airflow", "--environment", "production",
                     "--job-scope", "billing-airflow", "*", "--save", str(tmp_path)]) == 0
    method, path, command = sent[0]
    assert (method, path) == ("POST", REGISTRY)
    assert command["kind"] == "register_source"
    assert command["data"] == {"sourceId": "billing-airflow", "environment": "production",
                               "jobScopes": [{"namespace": "billing-airflow", "name": "*"}]}
    assert [json.loads(path.read_text()) for path in tmp_path.iterdir()] == [command]


def test_agreement_activate_builds_its_command_from_flags(sent):
    arguments = ["agreement", "activate", "--agreement-id", "crm-billing", "--revision-id", "v1"]
    assert cli.main(arguments) == 0 and cli.main(arguments) == 0
    (_, _, first), (_, _, second) = sent
    assert first == second == build("activate_agreement", {"agreementId": "crm-billing", "revisionId": "v1"})


@pytest.mark.parametrize("arguments,message", [
    (["source", "register"], "--source-id and --environment"),
    (["source", "register", "command.json", "--source-id", "x"], "not both"),
    (["agreement", "activate", "--agreement-id", "x"], "--agreement-id and --revision-id"),
])
def test_flag_forms_need_their_flags_and_no_file_beside_them(sent, capsys, arguments, message):
    assert cli.main(arguments) == 1
    assert message in capsys.readouterr().err and sent == []


# Accepting suggestions against the service


@pytest.fixture
def service(empty_schema, monkeypatch):
    auth = authentication({
        "operator": {"permissions": ["registry:write", "diagnostics:read", "graph:read"]},
        "steward": {"permissions": ["agreement:write", "graph:read", "report:issue"], "partyIds": ["billing-team"]},
        "provider": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
    })
    harness = Harness(empty_schema, auth, contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client

        def request(url, bearer, method, path, raw, wait, *, local_auth):
            response = client.request(method, path, content=raw, headers={
                "Authorization": f"Bearer {bearer}", "Content-Type": "application/json"})
            return response.status_code, response.json()

        monkeypatch.setattr(cli, "_call", request)
        monkeypatch.setenv("GLINEAGE_TOKEN", token("operator"))
        yield harness


def run(*arguments, as_json=False):
    return cli.main([*(["--json"] if as_json else []), *arguments])


def output(capsys, *arguments):
    capsys.readouterr()
    assert run(*arguments, as_json=True) == 0
    return json.loads(capsys.readouterr().out)


def send(service, job, *names):
    return service.ingest(event("10:00", job=job, inputs=[data(name) for name in names]))


def test_from_a_source_with_no_scopes_to_registered_endpoints_without_a_command_file(service, capsys, tmp_path):
    assert run("source", "register", "--source-id", "airflow-fixture", "--environment", "production") == 0
    assert send(service, "billing", "crm.customer").status_code == 403
    service.advance()

    scopes = output(capsys, "discover", "scopes", "--source", "airflow-fixture")
    [suggestion] = scopes["suggestions"]
    assert run("discover", "accept", suggestion["groupId"], "--source", "airflow-fixture") == 0
    assert "Registered source airflow-fixture with scopes" in capsys.readouterr().out
    assert send(service, "billing", "crm.customer", "crm.orders").status_code == 201
    service.advance()

    groups = {group["entityKind"]: group for group in output(capsys, "discover", "endpoints")["groups"]}
    assert run("discover", "accept", groups["dataset"]["groupId"], "--party", "crm-team",
               "--save", str(tmp_path / "ci")) == 0
    printed = capsys.readouterr().out
    assert f"Registered store://{NAMESPACE}/crm (data_store, production, party crm-team)" in printed
    assert "Linked crm.customer to store://warehouse/crm" in printed
    assert run("discover", "accept", groups["job"]["groupId"], "--party", "billing-team",
               "--endpoint-id", "app://billing", "--save", str(tmp_path / "ci")) == 0
    capsys.readouterr()
    service.advance()

    assert output(capsys, "discover", "endpoints")["groups"] == []
    edges = {(row["edge"]["providerId"], row["edge"]["consumerId"])
             for row in service.report(environment="production")["rows"]}
    assert edges == {("store://warehouse/crm", "app://billing")}

    saved = sorted((tmp_path / "ci").iterdir())
    assert [json.loads(path.read_text())["kind"] for path in saved] == [
        "register_endpoint", "register_mapping", "set_alias", "set_alias",
        "register_endpoint", "register_mapping", "set_alias"]
    for path in saved:
        replay = service.client.post(REGISTRY, content=path.read_bytes(), headers={
            "Authorization": f"Bearer {token('operator')}", "Content-Type": "application/json"})
        assert replay.status_code == 200, f"{path.name} replays to its original receipt"


def test_accept_refuses_what_the_group_cannot_take(service, capsys):
    assert run("source", "register", "--source-id", "airflow-fixture", "--environment", "production",
               "--job-scope", JOBS, "*") == 0
    assert send(service, "billing", "crm.customer").status_code == 201
    service.advance()
    group = next(group for group in output(capsys, "discover", "endpoints")["groups"] if group["entityKind"] == "dataset")

    for arguments, message in (
        ([group["groupId"]], "--party"),
        (["000000000000", "--party", "crm-team"], "No endpoint group 000000000000"),
        ([group["groupId"], "--existing", "--party", "crm-team"], "--existing maps the group"),
        ([group["groupId"], "--source", "airflow-fixture", "--party", "crm-team"], "takes no endpoint options"),
    ):
        assert run("discover", "accept", *arguments) == 1
        assert message in capsys.readouterr().err, arguments

    service.register("register_endpoint", {"endpointId": "store://crm", "endpointType": "data_store",
                                           "environment": "production", "partyId": "crm-team"})
    service.register("register_mapping", {"entityKind": "dataset", "namespace": NAMESPACE, "name": "crm.*",
                                          "endpointId": "store://crm"})
    service.advance()
    group = next(group for group in output(capsys, "discover", "endpoints")["groups"] if group["entityKind"] == "dataset")
    assert group["status"] == "aliases_only"
    assert run("discover", "accept", group["groupId"], "--party", "crm-team") == 1
    assert "takes no --party" in capsys.readouterr().err
    assert run("discover", "accept", group["groupId"]) == 0
    assert "Linked crm.customer to store://crm" in capsys.readouterr().out


def test_a_refused_command_stops_the_rest_and_says_how_many_were_sent(service, capsys):
    assert run("source", "register", "--source-id", "airflow-fixture", "--environment", "production",
               "--job-scope", JOBS, "*") == 0
    assert send(service, "billing", "crm.customer").status_code == 201
    service.advance()
    group = next(group for group in output(capsys, "discover", "endpoints")["groups"] if group["entityKind"] == "dataset")
    service.register("register_endpoint", {"endpointId": "store://taken", "endpointType": "application",
                                           "environment": "production", "partyId": "other-team"})
    assert run("discover", "accept", group["groupId"], "--party", "crm-team", "--endpoint-id", "store://taken") == 1
    captured = capsys.readouterr()
    assert "Refused, after 0 of 3 commands" in captured.out and "endpoint_conflict" in captured.err


def test_listing_prints_each_group_and_how_to_accept_it(service, capsys):
    assert run("source", "register", "--source-id", "airflow-fixture", "--environment", "production",
               "--job-scope", JOBS, "*") == 0
    assert send(service, "billing", "crm.customer").status_code == 201
    service.advance()
    assert run("discover", "endpoints") == 0
    printed = capsys.readouterr().out
    assert "suggested  dataset  warehouse / crm.customer  → store://warehouse/crm.customer (data_store, production)" in printed
    assert "crm.customer  production  1 edge, 1 observation" in printed
    assert "Accept with: glineage discover accept" in printed


# Drafting and proposing from the CLI


def test_a_steward_drafts_and_proposes_and_the_provider_activates_without_a_command_file(service, capsys, monkeypatch,
                                                                                          airflow_events, tmp_path):
    from test_m7_projection import _configure
    from test_m12_drafts import deliver

    _configure(service)
    for hour in range(7, 12):
        deliver(service, airflow_events, hour, rows=100)
    service.advance()
    monkeypatch.setenv("GLINEAGE_TOKEN", token("steward"))
    assert run("discover", "agreements", "--preview", "--at", "2026-11-23T12:00:00Z") == 0
    printed = capsys.readouterr().out
    assert "Issue the report to propose them." in printed and "cadence 3600 s, the median of 4 gaps" in printed
    assert "volume 100 to 100 rows a delivery, from 5 measurements" in printed
    assert "attributes left out: no column evidence" in printed

    report = output(capsys, "report", "issue", "--at", "2026-11-23T12:00:00Z")
    [draft] = output(capsys, "discover", "agreements", "--report", report["reportId"])["drafts"]
    assert run("discover", "agreements", "--report", report["reportId"]) == 0
    assert (f"Propose with: glineage agreement propose --report {report['reportId']} --draft {draft['draftId']}"
            in capsys.readouterr().out)
    assert run("discover", "agreements", "--report", report["reportId"], "--lookback-seconds", "60") == 1
    assert "only with --preview" in capsys.readouterr().err

    arguments = ["agreement", "propose", "--report", report["reportId"], "--draft", draft["draftId"],
                 "--purpose", "invoicing", "--save", str(tmp_path)]
    assert run(*arguments) == 0
    assert f"Proposed {draft['proposal']['agreementId']} revision {draft['proposal']['revisionId']}" in (
        capsys.readouterr().out)
    [saved] = tmp_path.iterdir()
    command = json.loads(saved.read_text())
    assert command["data"]["origin"] == {"kind": "evidence", "reportId": report["reportId"], "draftId": draft["draftId"]}
    assert run("agreement", "propose", str(saved)) == 0, "the saved file replays to its original receipt"
    assert run("agreement", "propose", str(saved), "--purpose", "x") == 1
    assert "not both" in capsys.readouterr().err
    assert run("agreement", "propose", "--report", report["reportId"], "--draft", draft["draftId"]) == 1
    assert "--report, --draft and --purpose" in capsys.readouterr().err
    service.advance()

    assert run("report", "preview", "--at", "2026-11-23T12:00:00Z") == 0
    assert (f"Awaits its provider: {draft['proposal']['agreementId']} revision {draft['proposal']['revisionId']}, "
            f"proposed by billing-team at") in capsys.readouterr().out
    monkeypatch.setenv("GLINEAGE_TOKEN", token("provider"))
    assert run("agreement", "activate", "--agreement-id", draft["proposal"]["agreementId"],
               "--revision-id", draft["proposal"]["revisionId"], "--effective-at", draft["proposal"]["validFrom"]) == 0
    service.advance()
    rows = output(capsys, "report", "preview", "--at", "2026-11-23T12:00:00Z")["rows"]
    assert [row["primary"] for row in rows] == ["governed_flow"]


def test_agreement_import_builds_its_command_from_a_document_and_repeats_harmlessly(service, capsys, monkeypatch,
                                                                                    tmp_path):
    from test_m7_projection import _configure
    from test_m12_imports import DUAS, ODPS, contracts

    _configure(service)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("provider"))
    contracts(service)
    usage = tmp_path / "usage.json"
    usage.write_text(json.dumps(DUAS, indent=2) + "\n", encoding="utf-8")
    arguments = ["agreement", "import", str(usage), "--format", "duas", "--consumer", "app://billing",
                 "--save", str(tmp_path / "ci")]
    assert run(*arguments) == 0
    printed = capsys.readouterr().out
    assert "Imported billing-crm-customers" in printed
    assert "Proposed duas:billing-crm-customers revision import-" in printed
    [saved] = (tmp_path / "ci").iterdir()
    assert json.loads(saved.read_text())["data"]["mediaType"] == "application/json"
    assert run(*arguments[:-2]) == 0, "the same document and options give the same command"
    assert "Imported billing-crm-customers" in capsys.readouterr().out

    product = tmp_path / "product.yaml"
    product.write_text(yaml.safe_dump(ODPS, sort_keys=False), encoding="utf-8")
    assert run("agreement", "import", str(product), "--format", "odps", "--consumer", "app://billing") == 0
    printed = capsys.readouterr().out
    assert "Proposed odps:billing:customers" in printed
    assert "Not proposed: input port rates. No contract is registered under the ID the item cites" in printed
    assert run("agreement", "import", str(usage), "--format", "duas", "--consumer", "app://billing",
               "--provider", "store://crm") == 1
    assert "--provider and --selector together" in capsys.readouterr().err
