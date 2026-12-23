"""M15 step 5: signed webhooks after each scheduled run, with retries, to targets set in configuration (AC-37).

A local receiver plays the target. It answers as each test scripts it, and a verifier written here from the Standard
Webhooks 1.0.0 specification, not from the service's code, checks each signature.
"""

from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import socket
from threading import Barrier, Thread
import time

import psycopg
import pytest

from glineage import api, cli
from glineage.schedules import Runner
from glineage.webhooks import RETRIES, Sender, load_targets, queue
from test_m15_policies import _validator
from test_m15_schedules import SCHEDULE, at, scheduled, send, until
from test_m1_service import token


pytestmark = pytest.mark.integration
DELIVERIES = "/api/v1/operator/deliveries"
BODY, PAGE = _validator("WebhookScheduleRun"), _validator("WebhookDeliveryPage")


def secret_file(folder, name, size=32):
    path = folder / name
    path.write_text("whsec_" + b64encode(os.urandom(size)).decode("ascii") + "\n", encoding="ascii")
    return path


def verify(secret, headers, body, now, tolerance=300):
    """Standard Webhooks 1.0.0: the signed content is the ID, the timestamp and the body, joined by full stops, and a
    signature is v1 and its Base64 HMAC-SHA256 under the secret's bytes. Any one listed signature may match."""
    message_id, timestamp = headers["webhook-id"], headers["webhook-timestamp"]
    if abs(int(timestamp) - now.timestamp()) > tolerance:
        return False
    key = b64decode(secret.strip().removeprefix("whsec_"))
    content = f"{message_id}.{timestamp}.{body.decode('utf-8')}".encode("utf-8")
    expected = b64encode(hmac.new(key, content, sha256).digest()).decode("ascii")
    listed = [item.split(",", 1)[1] for item in headers["webhook-signature"].split(" ") if item.startswith("v1,")]
    return any(hmac.compare_digest(expected, signature) for signature in listed)


class Receiver:
    """A webhook target on loopback. Each request takes the next scripted answer: a status, headers and a delay."""

    def __init__(self):
        self.requests, self.answers = [], []
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                receiver.requests.append(({key.lower(): value for key, value in self.headers.items()}, body))
                status, headers, delay = receiver.answers.pop(0) if receiver.answers else (204, {}, 0)
                time.sleep(delay)
                try:
                    self.send_response(status)
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *arguments):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/glineage"
        Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def service(empty_schema):
    with scheduled(empty_schema) as harness:
        yield harness


@pytest.fixture
def receiver():
    target = Receiver()
    yield target
    target.close()


def configure(service, folder, url, *, rotating=False, timeout=1, notify=("governance",)):
    """Webhook targets from a file, as the service reads them at startup, and a runner and sender that use them."""
    primary = secret_file(folder, "governance.secret")
    target = {"name": "governance", "url": url, "secretFile": str(primary)}
    if rotating:
        target["previousSecretFile"] = str(secret_file(folder, "governance-old.secret"))
    path = folder / "webhooks.json"
    path.write_text(json.dumps({"targets": [target]}), encoding="utf-8")
    targets = load_targets(path)
    service.runner = Runner(service.store, "production", worker="worker-a", queue=queue(targets, service.store.clock))
    service.sender = Sender(service.store, targets, timeout=timeout, jitter=lambda: 1)
    service.time = at("09:00")
    send(service, "register_schedule", {**SCHEDULE, "revision": 2, "notify": list(notify)})
    secrets = [primary.read_text(encoding="ascii")]
    if rotating:
        secrets.append((folder / "governance-old.secret").read_text(encoding="ascii"))
    return secrets


def deliveries(service, **params):
    response = service.request("GET", DELIVERIES, "watcher", params=params)
    assert response.status_code == 200, response.text
    PAGE.validate(response.json())
    return response.json()["items"]


def test_ac37_a_run_after_an_outage_reaches_the_receiver_signed_once_it_accepts(service, receiver, tmp_path):
    secret, = configure(service, tmp_path, receiver.url)
    until(service, "11:05")
    assert service.sender.deliver_due() == 1
    first_headers, first_body = receiver.requests[0]
    assert verify(secret, first_headers, first_body, service.time)
    assert json.loads(first_body)["data"]["policies"][0]["outcome"] == "pass"

    # The service stops through the 12:00 run. When it is back, the 13:00 run's policy fails while the receiver is
    # unavailable.
    until(service, "13:06", run=False)
    assert service.runner.run_due() == 1
    receiver.answers = [(503, {}, 0), (503, {}, 0)]
    assert service.sender.deliver_due() == 1
    service.time += timedelta(seconds=4)
    assert service.sender.deliver_due() == 0
    service.time += timedelta(seconds=1)
    assert service.sender.deliver_due() == 1
    service.time += timedelta(seconds=RETRIES[1])
    assert service.sender.deliver_due() == 1
    assert service.sender.deliver_due() == 0

    attempts = receiver.requests[1:]
    assert len(attempts) == 3 and len({headers["webhook-id"] for headers, _ in attempts}) == 1
    assert len({body for _, body in attempts}) == 1
    headers, body = attempts[-1]
    assert verify(secret, headers, body, service.time) and not verify(secret, headers, body + b" ", service.time)
    assert headers["content-type"] == "application/json" and headers["user-agent"].startswith("GLineage/")
    document = json.loads(body)
    BODY.validate(document)
    data = document["data"]
    assert (document["type"], data["runAt"], data["missedRuns"]) == (
        "glineage.schedule.run", "2026-11-23T13:00:00Z", {"count": 1, "items": [
            {"runAt": "2026-11-23T12:00:00Z", "status": "missed"}]})
    policy = data["policies"][0]
    assert (policy["outcome"], [rule["ruleId"] for rule in policy["rules"]]) == (
        "fail", ["no-undeclared-personal-outbound", "outbound-authority"])
    assert {rule["result"] for rule in policy["rules"]} == {"unknown"}
    assert data["report"]["path"] == f"/reports/{data['report']['reportId']}"
    assert data["summary"] == [
        "Schedule hourly issued the production report for 2026-11-23T13:00:00Z.",
        "Policy personal-data-outbound version 1 failed: 0 failed, 2 unknown and 2 passed.",
        "Since the previous report, 1 new, 0 changed and 0 withdrawn findings.",
        "1 run missed and 0 late since the previous report."]
    assert len(body) < 20_000

    listed = deliveries(service)
    assert [(item["runAt"][11:16], item["status"], len(item["attempts"])) for item in listed] == [
        ("13:00", "delivered", 3), ("11:00", "delivered", 1)]
    assert [attempt["status"] for attempt in listed[0]["attempts"]] == [503, 503, 204]
    assert listed[0]["deliveryId"] == headers["webhook-id"]


def test_a_rotating_target_gets_both_signatures_and_either_secret_verifies(service, receiver, tmp_path):
    new, old = configure(service, tmp_path, receiver.url, rotating=True)
    until(service, "11:05")
    service.sender.deliver_due()
    headers, body = receiver.requests[0]
    assert len(headers["webhook-signature"].split(" ")) == 2
    assert verify(new, headers, body, service.time) and verify(old, headers, body, service.time)
    assert not verify("whsec_" + b64encode(os.urandom(32)).decode(), headers, body, service.time)


def _attempted(service, receiver, answer):
    receiver.answers = [answer]
    service.sender.deliver_due()
    return deliveries(service)[0]


def test_retries_follow_the_schedule_a_receiver_can_ask_to_wait_and_410_ends_the_delivery(service, receiver, tmp_path):
    configure(service, tmp_path, receiver.url)
    until(service, "11:05")
    started = service.time
    item = _attempted(service, receiver, (500, {}, 0))
    assert (item["status"], item["nextAttemptAt"]) == ("pending", "2026-11-23T11:05:05Z")
    service.time = started + timedelta(seconds=5)
    item = _attempted(service, receiver, (503, {"Retry-After": "120"}, 0))
    # A receiver that asks to wait less than the schedule's next step, 300 s, waits the step.
    assert item["nextAttemptAt"] == "2026-11-23T11:10:05Z"
    service.time = started + timedelta(seconds=305)
    item = _attempted(service, receiver, (429, {"Retry-After": "7200"}, 0))
    # A receiver that asks to wait longer than the next step, 30 minutes, waits as it asks, up to a day.
    assert item["nextAttemptAt"] == "2026-11-23T13:10:05Z"
    service.time = started + timedelta(seconds=305 + 7200)
    item = _attempted(service, receiver, (410, {}, 0))
    assert (item["status"], [attempt["status"] for attempt in item["attempts"]]) == ("gone", [500, 503, 429, 410])
    assert "nextAttemptAt" not in item and item["completedAt"]
    service.time += timedelta(days=4)
    assert service.sender.deliver_due() == 0 and len(receiver.requests) == 4


def test_a_delivery_fails_once_about_three_days_of_retries_run_out(service, receiver, tmp_path):
    configure(service, tmp_path, receiver.url)
    until(service, "11:05")
    receiver.answers = [(500, {}, 0)] * (len(RETRIES) + 1)
    for step in (0, *RETRIES):
        service.time += timedelta(seconds=step)
        assert service.sender.deliver_due() == 1
    item = deliveries(service)[0]
    assert (item["status"], len(item["attempts"])) == ("failed", len(RETRIES) + 1)
    assert sum(RETRIES) / 86_400 == pytest.approx(3.15, abs=0.01)


def test_a_receiver_that_times_out_or_can_t_be_reached_is_retried(service, receiver, tmp_path):
    configure(service, tmp_path, receiver.url, timeout=0.3)
    until(service, "11:05")
    receiver.answers = [(204, {}, 1)]
    service.sender.deliver_due()
    item = deliveries(service)[0]
    assert item["status"] == "pending" and item["attempts"][0]["error"]["code"] == "timeout"

    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    service.sender.targets["governance"].url = f"http://127.0.0.1:{port}/glineage"
    service.time += timedelta(seconds=5)
    service.sender.deliver_due()
    assert deliveries(service)[0]["attempts"][1]["error"] == {"code": "connection_failed",
                                                              "message": "The target could not be reached"}


def test_redirects_are_not_followed(service, receiver, tmp_path):
    elsewhere = Receiver()
    try:
        configure(service, tmp_path, receiver.url)
        until(service, "11:05")
        receiver.answers = [(307, {"Location": elsewhere.url}, 0)]
        service.sender.deliver_due()
        item = deliveries(service)[0]
        assert (item["status"], item["attempts"][0]["status"]) == ("pending", 307)
        assert elsewhere.requests == []
    finally:
        elsewhere.close()


def test_a_target_the_configuration_lacks_gives_a_failed_delivery_that_says_so(service, receiver, tmp_path):
    configure(service, tmp_path, receiver.url, notify=("governance", "security"))
    until(service, "11:05")
    service.sender.deliver_due()
    by_target = {item["target"]: item for item in deliveries(service)}
    assert by_target["governance"]["status"] == "delivered"
    assert (by_target["security"]["status"], by_target["security"]["attempts"][0]["error"]["code"]) == (
        "failed", "target_not_configured")
    assert [item["target"] for item in deliveries(service, status="failed")] == ["security"]
    assert len(receiver.requests) == 1


def test_two_senders_deliver_each_webhook_once(service, receiver, tmp_path):
    configure(service, tmp_path, receiver.url)
    until(service, "11:05")
    barrier = Barrier(3)
    senders = [Sender(service.store, service.sender.targets, timeout=1, jitter=lambda: 1) for _ in range(3)]

    def deliver(sender):
        barrier.wait()
        return sender.deliver_due()

    with ThreadPoolExecutor(max_workers=3) as workers:
        assert sum(workers.map(deliver, senders)) == 1
    assert len(receiver.requests) == 1


def test_no_secret_or_url_reaches_the_ledger_a_record_a_response_or_a_log(service, receiver, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    secrets = configure(service, tmp_path, receiver.url, rotating=True)
    until(service, "11:05")
    receiver.answers = [(500, {}, 0)]
    service.sender.deliver_due()
    forbidden = [*(item.strip() for item in secrets), *(item.strip()[6:] for item in secrets), receiver.url,
                 receiver.url.split("//")[1]]
    with psycopg.connect(service.dsn) as connection:
        stored = "\n".join(row[0] for table in ("ledger_entry", "receipt", "schedule_run", "webhook_delivery",
                                                "issued_report")
                           for row in connection.execute(f"SELECT row_to_json(t)::text FROM {table} t"))
    responses = "\n".join(service.request("GET", path, actor).text for path, actor in (
        (DELIVERIES, "watcher"), ("/api/v1/schedules", "reader"), ("/api/v1/schedules/hourly/runs", "reader")))
    logged = "\n".join(record.getMessage() for record in caplog.records)
    for text in forbidden:
        assert text not in stored and text not in responses and text not in logged
    assert repr(service.sender.targets["governance"]) == "Target('governance')"


def test_deliveries_need_operator_read_and_page_newest_first(service, receiver, tmp_path, monkeypatch):
    from glineage import webhooks
    configure(service, tmp_path, receiver.url)
    for clock in ("11:05", "12:05", "13:05"):
        until(service, clock)
    monkeypatch.setattr(webhooks, "_PAGE", 2)
    first = service.request("GET", DELIVERIES, "watcher").json()
    assert [item["runAt"][11:16] for item in first["items"]] == ["13:00", "12:00"]
    second = service.request("GET", DELIVERIES, "watcher", params={"cursor": first["cursor"]}).json()
    assert [item["runAt"][11:16] for item in second["items"]] == ["11:00"] and "cursor" not in second
    assert deliveries(service, scheduleId="other") == []
    assert service.request("GET", DELIVERIES, "reader").status_code == 403
    assert service.request("GET", DELIVERIES, "watcher", params={"cursor": "nonsense"}).status_code == 422


def test_the_cli_shows_schedules_their_runs_and_deliveries(service, receiver, tmp_path, monkeypatch, capsys):
    configure(service, tmp_path, receiver.url, notify=("governance", "security"))
    until(service, "11:05")
    service.sender.deliver_due()
    until(service, "13:06", run=False)
    service.runner.run_due()
    receiver.answers = [(503, {}, 0)]
    service.sender.deliver_due()

    def request(url, bearer, method, path, raw, wait, *, local_auth):
        response = service.client.request(method, path, content=raw, headers={
            "Authorization": f"Bearer {bearer}", "Content-Type": "application/json"})
        return response.status_code, response.json()

    monkeypatch.setattr(cli, "_call", request)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("reader"))
    assert cli.main(["schedule", "show", "hourly"]) == 0
    shown = capsys.readouterr().out.splitlines()
    report = service.request("GET", "/api/v1/schedules/hourly/runs").json()["items"][0]["reportId"]
    assert shown == [
        "hourly revision 2: production, every 1 hour from 2026-11-23T11:00:00Z, reading the 1 hour before each run",
        "  policies personal-data-outbound; notifies governance, security",
        "  next run 2026-11-23T14:00:00Z",
        f"  last run: 2026-11-23T13:00:00Z  issued  report {report}, 60 s after it fell due  personal-data-outbound fail  "
        "1 new, 0 changed, 0 withdrawn",
        "  1 missed, 0 failed, 0 late"]
    assert cli.main(["schedule", "show", "absent"]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "schedule_not_found"
    assert cli.main(["schedule", "runs", "hourly"]) == 0
    assert [line[11:16] + " " + line.split("  ")[1] for line in capsys.readouterr().out.splitlines()] == [
        "13:00 issued", "12:00 missed", "11:00 issued"]
    assert cli.main(["--json", "schedule", "runs", "hourly"]) == 0
    assert json.loads(capsys.readouterr().out) == service.request("GET", "/api/v1/schedules/hourly/runs").json()

    # Deliveries are an operator's, so a reader is refused them.
    assert cli.main(["operator", "deliveries"]) == 1
    capsys.readouterr()
    monkeypatch.setenv("GLINEAGE_TOKEN", token("watcher"))
    assert cli.main(["operator", "deliveries", "--status", "failed"]) == 0
    failed = capsys.readouterr().out.splitlines()
    assert len(failed) == 2 and all("  security  failed  1 attempt, last The service's configuration has no such target"
                                    in line for line in failed)
    assert cli.main(["operator", "deliveries", "--status", "pending", "--schedule", "hourly"]) == 0
    pending = capsys.readouterr().out.splitlines()
    assert pending[0].endswith("  governance  pending  1 attempt, last HTTP 503")
    assert pending[1] == "  next attempt at 2026-11-23T13:06:05Z"


# Startup

@pytest.mark.parametrize("change, message", [
    (lambda folder, target: {"targets": [target, target]}, "Each target name may appear once"),
    (lambda folder, target: {"targets": [{**target, "url": "http://hooks.example.com/x"}]}, "must use HTTPS"),
    (lambda folder, target: {"targets": [{**target, "url": "https://user:pass@hooks.example.com/x"}]}, "credentials"),
    (lambda folder, target: {"targets": [{**target, "url": "ftp://hooks.example.com/x"}]}, "HTTPS URL"),
    (lambda folder, target: {"targets": [{**target, "secretFile": str(folder / "absent")}]}, "Cannot read"),
    (lambda folder, target: {"targets": [{**target, "secretFile": str(_write(folder, "plain", "c2VjcmV0"))}]},
     "whsec_ followed by Base64"),
    (lambda folder, target: {"targets": [{**target, "secretFile": str(secret_file(folder, "short", 16))}]},
     "24 to 64 bytes"),
    (lambda folder, target: {"targets": [{**target, "secret": "inline"}]}, "Extra inputs"),
    (lambda folder, target: [target], "Invalid webhooks file"),
])
def test_startup_refuses_a_bad_webhooks_file_without_showing_a_secret(tmp_path, monkeypatch, change, message):
    secret = secret_file(tmp_path, "good.secret")
    target = {"name": "governance", "url": "https://hooks.example.com/glineage", "secretFile": str(secret)}
    path = tmp_path / "webhooks.json"
    path.write_text(json.dumps(change(tmp_path, target)), encoding="utf-8")
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"mode": "development", "principals": {"reader": {"permissions": ["graph:read"]}},
                                "tokens": {token("reader"): "reader"}}), encoding="utf-8")
    monkeypatch.setenv("GLINEAGE_DSN", "postgresql://unused")
    monkeypatch.setenv("GLINEAGE_AUTH_FILE", str(auth))
    monkeypatch.setenv("GLINEAGE_ENABLE_DEV_TOKENS", "1")
    monkeypatch.setenv("GLINEAGE_WEBHOOKS_FILE", str(path))
    with pytest.raises(SystemExit) as stopped:
        api.from_env()
    assert str(stopped.value).startswith("glineage: GLINEAGE_WEBHOOKS_FILE: ") and message in str(stopped.value)
    for candidate in tmp_path.glob("*.secret"):
        assert candidate.read_text(encoding="ascii").strip()[6:] not in str(stopped.value)


def _write(folder, name, text):
    path = folder / name
    path.write_text(text, encoding="ascii")
    return path


def test_https_and_loopback_targets_load(tmp_path):
    secret = secret_file(tmp_path, "good.secret")
    path = _write(tmp_path, "webhooks.json", json.dumps({"targets": [
        {"name": "governance", "url": "https://hooks.example.com/glineage", "secretFile": str(secret)},
        {"name": "local", "url": "http://localhost:9000/hook", "secretFile": str(secret)}]}))
    assert sorted(load_targets(path)) == ["governance", "local"]
