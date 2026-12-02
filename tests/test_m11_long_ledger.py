"""M11 step 1: the long-ledger generator measures projection, rebuild and reads. An hour at a small share of the pilot
profile keeps the tool working without the hours its measurements take."""

from datetime import datetime, timedelta, timezone
import importlib
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient

from glineage.api import create_app
from glineage.auth import AuthConfig, Authenticator
from glineage.quickstart import _credentials
from glineage.storage import Store


ROOT = Path(__file__).resolve().parents[1]


def long_ledger():
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    return importlib.import_module("long_ledger")


def test_an_hour_of_the_pilot_profile_catches_up_rebuilds_and_reads(empty_schema):
    tool = long_ledger()
    profile = tool.load_profile(tool.CONFORMANCE / "reference-workload.json", "pilot")
    credentials = _credentials()
    auth = Authenticator(AuthConfig.model_validate(credentials))
    headers = tool.headers_by_role(json.dumps(credentials))
    start = (datetime.now(timezone.utc) - timedelta(hours=3)).replace(minute=0, second=0, microsecond=0)
    clock = tool.Clock(start)
    with TestClient(create_app(empty_schema, auth, run_projector=False, clock=clock)) as client:
        generated = tool.generate(client, clock, headers, profile, 1, 0.01, start)
    store = Store(empty_schema, clock=clock)

    caught = tool.catch_up(store, every=50)
    assert caught["entries"] == tool.ledger_size(store)["n"] and caught["stretches"]
    assert tool.timed_rebuild(store)["matchesActive"]

    environments = [generated["environment"], generated["transitEnvironment"]]
    with TestClient(create_app(empty_schema, auth, run_projector=False, clock=clock)) as client:
        timings, opened = tool.time_reads(client, headers, environments, clock.at, 2)
    assert [item["environment"] for item in timings] == [item["environment"] for item in opened] == environments
    for item in timings:
        # A preview and the report issued from it hold the same rows.
        assert item["preview"]["samples"] == item["read"]["samples"] == 2
        assert item["preview"]["rows"] == item["read"]["rows"] > 0 and item["documentBytes"] > 0
    # The hour's two hand-offs, each paired, on the transit store's one edge.
    assert timings[1]["read"]["rows"] == 1 and timings[1]["read"]["observations"] == 2
    # The browser opens each issued report at its busiest edge.
    with TestClient(create_app(empty_schema, auth, run_projector=False, clock=clock)) as client:
        for item in opened:
            report = client.get(f"/api/v1/reports/{item['reportId']}", headers=headers["reader"]).json()
            edges = [{"provider": row["edge"]["providerId"], "consumer": row["edge"]["consumerId"],
                      "namespace": row["edge"]["dataset"]["namespace"], "name": row["edge"]["dataset"]["name"]}
                     for row in report["rows"]]
            assert item["edge"] in edges and item["rows"] == len(report["rows"])
