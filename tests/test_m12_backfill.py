"""M12 step 5: backfill from Marquez, by time slice, through ordinary ingest (the backfill part of AC-29)."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from glineage import cli
from glineage.cli_backfill import Marquez, events_in, instant, read_slices, restore
from test_m1_service import Harness, authentication, configure, token


START = datetime(2026, 11, 23, 9, tzinfo=timezone.utc)


def as_marquez(event):
    """An event as Marquez 0.50.0 serves it: each property its model knows and the event left out is null."""
    served = deepcopy(event)
    for key in ("run", "job"):
        if isinstance(served.get(key), dict):
            served[key].setdefault("facets", None)
    for key, extra in (("inputs", "inputFacets"), ("outputs", "outputFacets")):
        for item in served.get(key) or []:
            for name in ("facets", "inputFacets", "outputFacets"):
                item.setdefault(name, None)
            if isinstance(item["facets"], dict):
                for name in ("documentation", "schema", "dataSource", "description", "symlinks"):
                    item["facets"].setdefault(name, None)
    return served


class StubMarquez:
    """Marquez's events read: run events from after, inclusive, to before, exclusive, by event time alone, each as
    Marquez serves it."""

    def __init__(self):
        self.events, self.requests = [], []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parts = urlsplit(self.path)
                query = {key: values[0] for key, values in parse_qs(parts.query).items()}
                stub.requests.append({"path": parts.path, "query": query,
                                      "authorization": self.headers.get("Authorization")})
                after, before = instant(query["after"]), instant(query["before"])
                selected = sorted((event for event in stub.events if after <= instant(event["eventTime"]) < before),
                                  key=lambda event: instant(event["eventTime"]))
                if query.get("sortDirection") == "desc":
                    selected.reverse()
                page = selected[:int(query.get("limit", 100))]
                # Marquez's count also covers dataset and job events, so the command never uses it.
                body = json.dumps({"events": [as_marquez(event) for event in page], "totalCount": len(stub.events) + 7},
                                  indent=1).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *arguments):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def marquez():
    stub = StubMarquez()
    yield stub
    stub.close()


def run_events(airflow_events, at, job=None, namespace=None):
    updates = deepcopy(airflow_events)
    run = str(uuid4())
    for number, update in enumerate(updates):
        update["run"]["runId"] = run
        update["eventTime"] = (at + timedelta(seconds=number)).isoformat().replace("+00:00", "Z")
        if job:
            update["job"]["name"] = job
        if namespace:
            update["job"]["namespace"] = namespace
    return updates


# Reading by time slice


def test_a_page_gives_its_events_and_each_loses_the_nulls_marquez_adds(airflow_events):
    text = '{"totalCount": 3, "events": [ {"b": 1.50, "a": [1, {"c": null}]} ,{"eventTime":"x"}], "other": {}}'
    assert events_in(text) == [{"b": 1.5, "a": [1, {"c": None}]}, {"eventTime": "x"}]
    assert events_in('{"events": []}') == []
    for page in ('{"totalCount": 0}', '[]', '{"events": {}}'):
        with pytest.raises(ValueError):
            events_in(page)
    assert restore({"b": None, "a": [1, None, {"c": None, "d": {"e": None}}]}) == {"a": [1, None, {"d": {}}]}
    assert [restore(as_marquez(event)) for event in airflow_events] == airflow_events
    assert [as_marquez(event) for event in airflow_events] != airflow_events


def test_slices_that_fill_their_limit_are_halved_and_each_event_is_read_once_in_order(marquez):
    marquez.events = [{"eventTime": (START + timedelta(minutes=7 * index)).isoformat().replace("+00:00", "Z"),
                       "index": index} for index in range(10)]
    read = [event["index"] for event in read_slices(Marquez(marquez.url), START, START + timedelta(hours=2), 4)]
    assert read == list(range(10))
    assert len(marquez.requests) > 3
    assert all(request["query"]["sortDirection"] == "asc" and request["query"]["limit"] == "4"
               for request in marquez.requests)


def test_events_that_share_an_event_time_are_all_read_once(marquez):
    tied = (START + timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
    marquez.events = [{"eventTime": tied, "index": index} for index in range(9)]
    marquez.events.append({"eventTime": START.isoformat().replace("+00:00", "Z"), "index": 9})
    read = sorted(event["index"] for event in read_slices(Marquez(marquez.url), START, START + timedelta(hours=1), 4))
    assert read == list(range(10))
    # A slice one microsecond wide can't be halved, so its limit grows instead.
    assert {request["query"]["limit"] for request in marquez.requests} >= {"4", "8", "16"}


def test_the_marquez_token_is_sent_only_when_set(marquez, monkeypatch):
    list(read_slices(Marquez(marquez.url), START, START + timedelta(hours=1)))
    list(read_slices(Marquez(marquez.url, "marquez-secret"), START, START + timedelta(hours=1)))
    assert [request["authorization"] for request in marquez.requests] == [None, "Bearer marquez-secret"]


# Backfilling a service


@pytest.fixture
def service(empty_schema, monkeypatch):
    harness = Harness(empty_schema, authentication())
    with TestClient(harness.app) as client:
        harness.client = client
        configure(harness)

        def request(url, bearer, method, path, raw, wait, *, local_auth):
            response = client.request(method, path, content=raw, headers={
                "Authorization": f"Bearer {bearer}", "Content-Type": "application/json"})
            return response.status_code, response.json()

        monkeypatch.setattr(cli, "_call", request)
        monkeypatch.setenv("GLINEAGE_TOKEN", token("producer"))
        monkeypatch.delenv("MARQUEZ_TOKEN", raising=False)
        yield harness


def backfill(marquez, capsys, *arguments, after="2026-11-23T00:00:00Z", before="2026-11-24T00:00:00Z"):
    capsys.readouterr()
    status = cli.main(["--json", "backfill", "marquez", "--url", marquez.url, "--after", after, "--before", before,
                       *arguments])
    return status, json.loads(capsys.readouterr().out)


def observations(service):
    service.advance()
    rows = service.report(environment="production")["rows"]
    return sorted((row["edge"]["providerId"], row["edge"]["consumerId"], len(row["observations"])) for row in rows)


def test_a_backfill_sends_each_event_once_and_a_second_changes_nothing(service, marquez, capsys, airflow_events,
                                                                        monkeypatch):
    for hour in (9, 10, 11):
        marquez.events.extend(run_events(airflow_events, START.replace(hour=hour)))
    status, summary = backfill(marquez, capsys, "--limit", "2")
    assert status == 0
    assert {key: summary[key] for key in ("read", "accepted", "alreadyReceived", "conflicting", "outOfScope")} == {
        "read": 6, "accepted": 6, "alreadyReceived": 0, "conflicting": 0, "outOfScope": 0}
    graph = observations(service)
    assert graph == [("store://crm", "app://billing", 3)]

    status, again = backfill(marquez, capsys)
    assert status == 0 and again["accepted"] == 0 and again["alreadyReceived"] == 6
    assert observations(service) == graph

    monkeypatch.setenv("MARQUEZ_TOKEN", "marquez-secret")
    backfill(marquez, capsys)
    assert marquez.requests[-1]["authorization"] == "Bearer marquez-secret"


def test_events_received_live_are_recognised_and_a_different_copy_is_refused(service, marquez, capsys, airflow_events):
    live = run_events(airflow_events, START)
    for update in live:
        assert service.ingest(update).status_code == 201
    changed = deepcopy(live)
    changed[1]["producer"] = "https://glineage.example/re-serialized"
    marquez.events = [live[0], changed[1], *run_events(airflow_events, START.replace(hour=10), namespace="other-airflow")]
    status, summary = backfill(marquez, capsys)
    assert status == 1
    assert {key: summary[key] for key in ("read", "accepted", "alreadyReceived", "conflicting", "outOfScope")} == {
        "read": 4, "accepted": 0, "alreadyReceived": 1, "conflicting": 1, "outOfScope": 2}
    assert [(item["status"], item["code"]) for item in summary["refusals"]] == [
        (409, "event_conflict"), (403, "job_out_of_scope"), (403, "job_out_of_scope")]
    assert summary["refusals"][0]["runId"] == live[1]["run"]["runId"]


def test_namespace_keeps_only_its_jobs_runs_and_the_summary_reads_plainly(service, marquez, capsys, airflow_events):
    marquez.events = [*run_events(airflow_events, START), *run_events(airflow_events, START, namespace="other-airflow")]
    namespace = airflow_events[0]["job"]["namespace"]
    status, summary = backfill(marquez, capsys, "--namespace", namespace)
    assert status == 0 and summary["read"] == 4 and summary["otherNamespaces"] == 2 and summary["accepted"] == 2

    marquez.events.extend(run_events(airflow_events, START.replace(hour=12)))
    assert cli.main(["backfill", "marquez", "--url", marquez.url, "--after", "2026-11-23T00:00:00Z",
                     "--before", "2026-11-24T00:00:00Z", "--namespace", namespace]) == 0
    printed = capsys.readouterr().out
    assert "Read 6 events from Marquez, 2026-11-23T00:00:00.000000Z to 2026-11-24T00:00:00.000000Z" in printed
    assert "accepted 2 · already received 2 · conflicting 0" in printed


@pytest.mark.parametrize("after,before,message", [
    ("2026-11-24T00:00:00Z", "2026-11-23T00:00:00Z", "--after must precede --before"),
    ("2026-11-23T00:00:00", "2026-11-24T00:00:00Z", "with a UTC offset"),
])
def test_a_period_must_be_ordered_and_in_utc(service, marquez, capsys, after, before, message):
    assert cli.main(["backfill", "marquez", "--url", marquez.url, "--after", after, "--before", before]) == 1
    assert message in capsys.readouterr().err and marquez.requests == []
