"""M16 step 7: `glineage harvest check` and `glineage harvest run`.

`check` prints the events one period would give, one per line, and sends nothing. `run` checks the platform's grants
before it reads, then logs each poll. A refused grant or an unreachable service exits 1, and `--once` polls once.
"""

from argparse import Namespace
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from glineage import cli
from glineage.harvest import Harvester, HarvestError, Platform
from glineage.harvest import cli as harvest_cli
from harvest_support import JOBS, SCOPE, agree, at, caller, configure, principals
from test_m1_service import Harness

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "harvest" / "file-harvester.json"
LOG = ROOT / "conformance" / "harvest-access.jsonl"


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, principals())
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def settings(tmp_path, **values):
    path = tmp_path / "harvester.json"
    path.write_text(json.dumps({"kind": "file", "scopeId": SCOPE, "namespace": JOBS, "start": "2026-11-23T08:00:00Z",
                                "state": "state.json", "marginSeconds": 0, "platform": {"path": str(LOG)},
                                **values}))
    return path


def test_check_prints_each_event_a_period_would_give_and_sends_nothing(capsys):
    state = EXAMPLE.parent / "file-state.json"
    existed = state.exists()
    assert cli.main(["harvest", "check", "--config", str(EXAMPLE), "--period", "2026-11-23T08:00:00Z"]) == 0
    printed = capsys.readouterr()
    events = [json.loads(line) for line in printed.out.splitlines()]
    assert [(event["eventType"], event["job"]["namespace"]) for event in events] == [("COMPLETE", JOBS)]
    assert {item["name"] for item in events[0]["inputs"]} == {"CRM.PUBLIC.CUSTOMER", "CRM.PUBLIC.ORDERS"}
    assert printed.err == "1 events for 2026-11-23T08:00:00Z\n"
    # Nothing was sent, so nothing was checkpointed.
    assert state.exists() == existed


def test_check_refuses_a_time_that_does_not_start_a_period(capsys):
    assert cli.main(["harvest", "check", "--config", str(EXAMPLE), "--period", "2026-11-23T08:30:00Z"]) == 1
    printed = capsys.readouterr()
    assert printed.out == ""
    assert printed.err == ("glineage: A period starts on a multiple of 3600 s, such as 2026-11-23T08:00:00Z\n")


@pytest.mark.parametrize("values, message", [
    ({"kind": "warehouse"}, "Unknown harvester kind warehouse. Known kinds: file, snowflake"),
    ({"platform": {"path": "missing.jsonl"}}, "No such file or directory: '{folder}/missing.jsonl'"),
])
def test_check_explains_a_configuration_it_cannot_use(tmp_path, capsys, values, message):
    assert cli.main(["harvest", "check", "--config", str(settings(tmp_path, **values)),
                     "--period", "2026-11-23T08:00:00Z"]) == 1
    printed = capsys.readouterr()
    assert printed.out == ""
    assert printed.err.startswith("glineage: ") and printed.err.endswith(message.format(folder=tmp_path) + "\n")


def test_run_once_reads_each_final_period_then_logs_its_checkpoint(service, tmp_path, capsys, monkeypatch):
    configure(service)
    agree(service)
    service.time = at("09:30")
    monkeypatch.setattr(harvest_cli, "Harvester", lambda *args, **kwargs: Harvester(
        *args, **kwargs, clock=lambda: service.time))
    path = settings(tmp_path)
    assert harvest_cli.run(Namespace(config=path, once=True), caller(service)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith("Harvesting file for scope warehouse-reads, 3600 s periods, polling every 900 s. "
                             "The scope's heartbeat must exceed 4500 s.")
    assert lines[-1].endswith("Checkpointed through 2026-11-23T09:00:00Z, 0 open gaps")
    assert json.loads((tmp_path / "state.json").read_text())["cursor"] == "2026-11-23T09:00:00Z"


class Refusing(Platform):
    kind = "refusing"
    integration = "REFUSING"

    def __init__(self):
        self.read = False
        self.closed = False

    def verify(self):
        raise HarvestError("The harvester's role can't read the access history")

    def reads(self, start, end):
        self.read = True
        return []

    def close(self):
        self.closed = True


def test_run_stops_before_reading_when_the_platform_refuses_its_grants(tmp_path, capsys, monkeypatch):
    platform = Refusing()
    monkeypatch.setattr(harvest_cli, "platform_for", lambda config: platform)
    sent = []
    assert harvest_cli.run(Namespace(config=settings(tmp_path), once=False), lambda *request: sent.append(request)) == 1
    assert capsys.readouterr().err == "glineage: The harvester's role can't read the access history\n"
    assert (platform.read, platform.closed, sent) == (False, True, [])


def test_run_once_exits_1_and_checkpoints_nothing_when_the_service_is_unreachable(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(harvest_cli, "Harvester", lambda *args, **kwargs: Harvester(
        *args, **kwargs, clock=lambda: at("09:30")))

    def unreachable(*_):
        raise ConnectionRefusedError("refused")

    assert harvest_cli.run(Namespace(config=settings(tmp_path), once=True), unreachable) == 1
    assert capsys.readouterr().out.splitlines()[-1].endswith(
        "GLineage couldn't be reached: refused. Trying again next poll.")
    assert not (tmp_path / "state.json").exists()
