from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import socket
from threading import Event, Thread
from uuid import uuid4

import pytest

from conftest import CONFORMANCE
from glineage.contracts import ContractError, parse_run_event
from glineage.sdk import AsyncSender, agreement_facet, endpoint_facet, run_event, share_facet


PRODUCER = "https://example.org/glineage/test"
TOKEN = "local-test-bearer-token"
EXAMPLES = json.loads(CONFORMANCE.joinpath("facet-examples.json").read_text())
ROWS = [{"namespace": "warehouse://example", "name": "customer"}]


def payload():
    return run_event(PRODUCER, event_type="COMPLETE", event_time="2026-11-23T11:00:00Z", run_id=uuid4(),
                     job={"namespace": "example", "name": "ingest"}, inputs=ROWS)


@pytest.mark.parametrize("case", EXAMPLES, ids=lambda case: case["className"])
def test_all_facet_builders_match_the_wire_contract(case):
    example = case["valid"]
    direction = "input" if case["location"][0] == "inputs" else "output"
    if case["key"] == "glineage_endpoint":
        result = endpoint_facet(PRODUCER, "job" if case["location"][0] == "job" else "dataset",
                                endpoint_id=example["endpointId"], endpoint_type=example["endpointType"],
                                environment=example["environment"])
    elif case["key"] == "glineage_agreement":
        result = agreement_facet(PRODUCER, direction, agreement_id=example["agreementId"], contract=example["contract"])
    else:
        result = share_facet(PRODUCER, direction, purpose=example["purpose"], mechanism=example["mechanism"],
                             delivery_id=example["deliveryId"])
    assert result == example
    event = payload()
    event["outputs"] = deepcopy(ROWS)
    entity = event
    for part in case["location"][:-1]:
        entity = entity[part]
    entity[case["location"][-1]] = {case["key"]: result}
    assert parse_run_event(json.dumps(event).encode()) == event


def test_builder_rejects_invalid_values_and_detaches_mutable_facets():
    counterparty = {"name": "External customer", "type": "organization"}
    boundary = endpoint_facet(PRODUCER, "dataset", endpoint_id="api://transfer", endpoint_type="boundary",
                              environment="production", direction="outbound", counterparty=counterparty)
    counterparty["name"] = "changed"
    assert boundary["counterparty"]["name"] == "External customer"
    with pytest.raises(ContractError):
        endpoint_facet(PRODUCER, "dataset", endpoint_id="api://transfer", endpoint_type="boundary", environment="production")
    with pytest.raises(ContractError):
        share_facet(PRODUCER, "input", delivery_id="")
    with pytest.raises(ValueError):
        agreement_facet(PRODUCER, "job", agreement_id="agr-billing")
    job = {"namespace": "example", "name": "billing", "facets": {"custom": {
        "_producer": PRODUCER, "_schemaURL": "https://example.org/schema", "items": ["original"],
    }}}
    event = run_event(PRODUCER, event_type="START", event_time="2026-11-23T11:00:00Z", run_id=uuid4(), job=job)
    job["facets"]["custom"]["items"].append("changed")
    assert event["job"]["facets"]["custom"]["items"] == ["original"]
    with pytest.raises(ContractError):
        run_event(PRODUCER, event_type="START", event_time="yesterday", run_id=uuid4(), job=job)


def receipt():
    return {"receiptId": str(uuid4()), "checkpoint": 42, "receivedAt": datetime.now(timezone.utc).isoformat()}


@contextmanager
def receiver(handle):
    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            value = self.rfile.read(int(self.headers["Content-Length"]))
            status, document, headers = handle(self.path, self.headers, value)
            body = json.dumps(document).encode()
            self.send_response(status)
            for key, val in headers.items():
                self.send_header(key, val)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join(timeout=5)


def test_retries_same_bytes_and_waits_for_durable_acknowledgment():
    calls = []
    acknowledged = receipt()

    def handle(path, headers, value):
        calls.append((path, headers["Authorization"], value))
        return (503, {"code": "storage_unavailable"}, {}) if len(calls) == 1 else (200, acknowledged, {})

    with receiver(handle) as url, AsyncSender(url, TOKEN, retry_delay=0) as sender:
        event = payload()
        ticket = sender.submit(event)
        event["job"]["name"] = "mutated"
        result = ticket.result(timeout=5)
        assert result.delivered and result.receipt.checkpoint == 42
        assert result.receipt.receipt_id == acknowledged["receiptId"]
        assert sender.flush(timeout=0)
    assert len(calls) == 2 and calls[0] == calls[1]
    assert calls[0][:2] == ("/api/v1/lineage", f"Bearer {TOKEN}")
    assert json.loads(calls[0][2])["job"]["name"] == "ingest"


def test_queue_pressure_bounds_outstanding_work_and_close_returns_promptly():
    entered, release = Event(), Event()
    acknowledged = receipt()

    def handle(*_):
        entered.set()
        release.wait(5)
        return 201, acknowledged, {}

    with receiver(handle) as url, AsyncSender(url, TOKEN, capacity=2, request_timeout=5) as sender:
        first = sender.submit(payload())
        assert entered.wait(3) and not first.done()
        try:
            with ThreadPoolExecutor(max_workers=8) as workers:
                tickets = list(workers.map(lambda _: sender.submit(payload()), range(8)))
            queued = [ticket for ticket in tickets if not ticket.done()]
            dropped = [ticket for ticket in tickets if ticket.done()]
            assert len(queued) == 1 and len(dropped) == 7
            assert all(ticket.result().failure_code == "queue_full" for ticket in dropped)
            assert not sender.flush(timeout=0)
            assert not sender.close(timeout=0)
            assert sender.submit(payload()).result().failure_code == "sender_closed"
        finally:
            release.set()
        assert first.result(5).delivered
        assert queued[0].result(5).delivered
        assert sender.close(timeout=5)


def test_service_down_and_invalid_payload_return_failures_to_the_emitter():
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        target = f"http://127.0.0.1:{offline.getsockname()[1]}"
        with AsyncSender(target, TOKEN, request_timeout=0.2, max_attempts=2, retry_delay=0) as sender:
            unavailable = sender.submit(payload()).result(5)
            assert not unavailable.delivered and unavailable.failure_code == "transport_unavailable"
            assert sender.submit({"invalid": True}).result().failure_code == "malformed_event"
            assert sender.submit({"number": math.nan}).result().failure_code == "invalid_event"
        with AsyncSender(target, TOKEN, max_event_bytes=10) as sender:
            assert sender.submit(payload()).result().failure_code == "payload_too_large"


def test_diagnostic_receipt_is_returned_and_permanent_rejection_is_not_retried():
    calls = []
    diagnostic = str(uuid4())

    def handle(*_):
        calls.append(True)
        return 409, {"code": "event_conflict", "receiptId": diagnostic}, {}

    with receiver(handle) as url, AsyncSender(url, TOKEN) as sender:
        result = sender.submit(payload()).result(5)
    assert result.failure_code == "event_conflict" and result.http_status == 409
    assert result.diagnostic_receipt_id == diagnostic and not result.delivered
    assert len(calls) == 1


def test_success_status_without_a_receipt_is_retried_and_fails_open():
    calls = []

    def handle(*_):
        calls.append(True)
        return 201, {"receiptId": "invalid", "checkpoint": 0}, {}

    with receiver(handle) as url, AsyncSender(url, TOKEN, max_attempts=2, retry_delay=0) as sender:
        result = sender.submit(payload()).result(5)
    assert len(calls) == 2 and result.failure_code == "invalid_receipt" and not result.delivered


def test_sender_does_not_forward_credentials_on_redirect():
    unexpected = []

    def destination(*_):
        unexpected.append(True)
        return 201, receipt(), {}

    with receiver(destination) as other:
        with receiver(lambda *_: (307, {}, {"Location": other + "/elsewhere"})) as url:
            with AsyncSender(url, TOKEN) as sender:
                result = sender.submit(payload()).result(5)
    assert result.http_status == 307 and not result.delivered
    assert not unexpected
