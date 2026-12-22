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
    # M14: a rebuild without the register indexes, then the migration that creates them, on the same observations.
    costs = tool.index_costs(store)
    assert costs["observations"] > 0 and costs["rebuildWithoutSeconds"] >= 0 and costs["migrationSeconds"] >= 0
    with store.connect() as connection:
        names = {row["indexname"] for row in connection.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'graph_observation'")}
    assert set(tool.REGISTER_INDEXES) <= names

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


def test_discovery_reads_find_every_unmapped_dataset_and_refused_job(empty_schema):
    """M12: the last hour's unmapped datasets and refused jobs reach the discovery reads that the tool times."""
    tool = long_ledger()
    profile = tool.load_profile(tool.CONFORMANCE / "reference-workload.json", "pilot")
    credentials = tool.tool_credentials()
    auth = Authenticator(AuthConfig.model_validate(credentials))
    headers = tool.headers_by_role(json.dumps(credentials))
    start = (datetime.now(timezone.utc) - timedelta(hours=3)).replace(minute=0, second=0, microsecond=0)
    clock = tool.Clock(start)
    with TestClient(create_app(empty_schema, auth, run_projector=False, clock=clock)) as client:
        generated = tool.generate(client, clock, headers, profile, 1, 0.01, start, discovery=100)
    # 100 runs of two events each, and ten refused runs.
    assert generated["discoveryRequests"] == 210
    tool.catch_up(Store(empty_schema, clock=clock))
    with TestClient(create_app(empty_schema, auth, run_projector=False, clock=clock)) as client:
        timings = tool.time_discovery(client, headers, generated["environment"], clock.at, 1)
    # Each run reads its own dataset, spread over the four namespaces, and the ten refused runs are of ten jobs.
    assert (timings["endpoints"]["groups"], timings["endpoints"]["members"]) == (tool.DISCOVERY_NAMESPACES, 100)
    assert (timings["scopes"]["suggestions"], timings["scopes"]["jobs"]) == (1, 10)
    assert (timings["drafts"]["drafts"], timings["drafts"]["observations"]) == (100, 100)
    assert timings["busiestDraft"]["observations"] == 1

    # M13: each kind of write the browser checks, for the busiest edge and for discovery's suggestions.
    with TestClient(create_app(empty_schema, auth, run_projector=False, clock=clock)) as client:
        checks = tool.time_checks(client, headers, generated["environment"], clock.at, 1, 100)
    assert sorted(checks) == ["classification", "endpointGroup", "namespaceProposal", "proposal", "revision", "scope",
                              "supersession"]
    assert checks["proposal"]["edges"] == checks["revision"]["edges"] == 1
    assert checks["namespaceProposal"]["edges"] > 1 and checks["revision"]["commands"] == 2
    # A group registers its endpoint, maps its names and relinks its members' evidence: the last command's effect.
    assert checks["endpointGroup"]["commands"] == 2 + 100 // tool.DISCOVERY_NAMESPACES
    assert checks["endpointGroup"]["edges"] == 1
    with TestClient(create_app(empty_schema, auth, run_projector=False, clock=clock)) as client:
        awaited = tool.time_awaiting(client, headers, 1)
    assert awaited["samples"] == 1 and awaited["toActivate"] == 0


def test_page_load_and_rebuild_budgets_apply_only_when_the_profile_sets_them():
    tool = long_ledger()
    profile = {"periodDays": 28, "budgets": {"ingestP95Milliseconds": 1000}}
    pages = [{"environment": "datasets", "page": "report", "interfaceMilliseconds": 80, "firstOpenMilliseconds": 300,
              "p95Milliseconds": 30},
             {"environment": "transit", "page": "graph", "interfaceMilliseconds": 90, "firstOpenMilliseconds": 3_950,
              "p95Milliseconds": 132}]
    run = {"hours": 672, "rebuild": {"seconds": 809.0}, "pages": pages}
    # A profile without them, as the pilot's is until the pilot owner agrees them, gets no checks.
    assert tool.budget_checks(profile, run) == []

    profile["budgets"].update(pageP95Milliseconds=2000, pageFirstOpenMilliseconds=4000, rebuildSeconds=1800)
    checks = {check["budget"]: check for check in tool.budget_checks(profile, run)}
    assert checks["pageP95Milliseconds"] == {"budget": "pageP95Milliseconds", "limit": 2000, "measured": 132,
                                             "where": "graph of transit", "passed": True}
    # A first open counts loading the interface: 90 ms and 3,950 ms miss 4 s.
    assert checks["pageFirstOpenMilliseconds"]["measured"] == 4040
    assert checks["pageFirstOpenMilliseconds"]["passed"] is False
    assert checks["rebuildSeconds"]["passed"] is True

    # Untimed pages show nothing. A day's ledger can miss the rebuild budget, but can't show 28 days meet it.
    day = {"hours": 24, "rebuild": {"seconds": 18.0}}
    assert [check["passed"] for check in tool.budget_checks(profile, day)] == [None, None, None]
    slow = {"hours": 24, "rebuild": {"seconds": 1900.0}}
    assert tool.budget_checks(profile, slow)[-1]["passed"] is False

    # M13's checks keep the report budget, which the pilot's profile sets.
    profile["budgets"]["reportP95Milliseconds"] = 2000
    timed = {**day, "checks": {"proposal": {"p95Milliseconds": 140}, "endpointGroup": {"p95Milliseconds": 2100}}}
    check = tool.budget_checks(profile, timed)[2]
    assert check == {"budget": "reportP95Milliseconds", "limit": 2000, "measured": 2100,
                     "where": "the endpointGroup check", "passed": False}
