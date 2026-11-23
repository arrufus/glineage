"""Build OpenLineage run events and optionally deliver them asynchronously."""

from collections import deque
from concurrent.futures import Future
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
import json
from math import isfinite
from threading import Condition, Thread
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from .contracts import ContractError, FACET_SCHEMA_URL, RUN_SCHEMA_URL, parse_run_event, validate_facet, validate_run_event


def _facet(name, producer, **values):
    result = {"_producer": producer, "_schemaURL": f"{FACET_SCHEMA_URL}#/$defs/{name}",
              **deepcopy({key: value for key, value in values.items() if value is not None})}
    validate_facet(name, result)
    return result


def endpoint_facet(producer, placement, *, endpoint_id, endpoint_type, environment, direction=None, counterparty=None):
    """Return a glineage_endpoint facet for a job or dataset's facets object."""
    if placement not in ("job", "dataset"):
        raise ValueError("Endpoint placement must be job or dataset")
    return _facet(f"GlineageEndpoint{placement.title()}Facet", producer, endpointId=endpoint_id, endpointType=endpoint_type,
                  environment=environment, direction=direction, counterparty=counterparty)


def _dataset_facet(kind, producer, direction, **values):
    if direction not in ("input", "output"):
        raise ValueError("Dataset direction must be input or output")
    return _facet(f"Glineage{kind}{direction.title()}DatasetFacet", producer, **values)


def agreement_facet(producer, direction, *, agreement_id, contract=None):
    """Return a glineage_agreement facet for inputFacets or outputFacets."""
    return _dataset_facet("Agreement", producer, direction, agreementId=agreement_id, contract=contract)


def share_facet(producer, direction, *, purpose=None, mechanism=None, counterpart_endpoint_id=None, period=None, delivery_id=None):
    """Return a glineage_share facet for inputFacets or outputFacets."""
    return _dataset_facet("Share", producer, direction, purpose=purpose, mechanism=mechanism,
                          counterpartEndpointId=counterpart_endpoint_id, period=period, deliveryId=delivery_id)


def run_event(producer, *, event_type, event_time, run_id, job, inputs=(), outputs=(), run_facets=None):
    """Build an ordinary OpenLineage RunEvent using JSON-compatible job and dataset objects."""
    run = {"runId": str(run_id)}
    if run_facets is not None:
        run["facets"] = run_facets
    result = deepcopy({"producer": producer, "schemaURL": RUN_SCHEMA_URL, "eventType": event_type,
                       "eventTime": event_time, "run": run, "job": job, "inputs": list(inputs), "outputs": list(outputs)})
    validate_run_event(result)
    return result


@dataclass(frozen=True)
class DeliveryReceipt:
    receipt_id: str
    checkpoint: int
    received_at: str


@dataclass(frozen=True)
class DeliveryResult:
    receipt: DeliveryReceipt | None = None
    failure_code: str | None = None
    http_status: int | None = None
    diagnostic_receipt_id: str | None = None

    @property
    def delivered(self):
        return self.receipt is not None


class DeliveryTicket:
    """A result handle. The emitting job can return immediately after submitting."""

    def __init__(self):
        self._future = Future()

    def done(self):
        return self._future.done()

    def result(self, timeout=None):
        return self._future.result(timeout)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _receipt_id(value):
    try:
        return str(UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def _response_document(response):
    try:
        content = response.read(65_537)
        document = json.loads(content) if len(content) <= 65_536 else None
        return document if isinstance(document, dict) else {}
    except (ValueError, RecursionError, OSError, HTTPException):
        return {}


def _durable_receipt(document):
    receipt_id = _receipt_id(document.get("receiptId"))
    checkpoint = document.get("checkpoint")
    received = document.get("receivedAt")
    if receipt_id and type(checkpoint) is int and checkpoint > 0 and isinstance(received, str):
        try:
            if datetime.fromisoformat(received).utcoffset() is not None:
                return DeliveryReceipt(receipt_id, checkpoint, received)
        except (ValueError, OverflowError):
            pass
    return None


class AsyncSender:
    """Send events using one worker and bounded outstanding capacity, including retries."""

    def __init__(self, base_url, token, *, capacity=128, max_event_bytes=2 * 1024 * 1024,
                 request_timeout=2.0, max_attempts=3, retry_delay=0.1):
        url = urlsplit(base_url)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.query or url.fragment):
            raise ValueError("Expected an HTTP or HTTPS base URL")
        if not token or not token.isascii() or any(char.isspace() for char in token):
            raise ValueError("Expected a nonempty bearer token without whitespace")
        if any(type(value) is not int or value <= 0 for value in (capacity, max_event_bytes, max_attempts)):
            raise ValueError("Capacity, event bytes and attempt limits must be positive integers")
        if not (isfinite(request_timeout) and request_timeout > 0 and isfinite(retry_delay) and retry_delay >= 0):
            raise ValueError("Request timeout must be positive and retry delay must be nonnegative")
        self._endpoint = base_url.rstrip("/") + "/api/v1/lineage"
        self._headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"}
        self._capacity = capacity
        self._max_event_bytes = max_event_bytes
        self._request_timeout = request_timeout
        self._attempts = max_attempts
        self._retry_delay = retry_delay
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())
        self._condition = Condition()
        self._pending = deque()
        self._outstanding = 0
        self._closed = False
        self._worker = Thread(target=self._run, name="glineage-sender", daemon=True)
        self._worker.start()

    def submit(self, event):
        """Return a ticket immediately after local validation and queue admission."""
        ticket = DeliveryTicket()
        with self._condition:
            if self._closed:
                ticket._future.set_result(DeliveryResult(failure_code="sender_closed"))
                return ticket
            if self._outstanding >= self._capacity:
                ticket._future.set_result(DeliveryResult(failure_code="queue_full"))
                return ticket
            self._outstanding += 1

        try:
            body = json.dumps(event, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(body) > self._max_event_bytes:
                self._finish(ticket, DeliveryResult(failure_code="payload_too_large"))
                return ticket
            parse_run_event(body)
        except ContractError as error:
            self._finish(ticket, DeliveryResult(failure_code=error.code))
        except (ValueError, TypeError, OverflowError, RecursionError):
            self._finish(ticket, DeliveryResult(failure_code="invalid_event"))
        else:
            with self._condition:
                self._pending.append((body, ticket))
                self._condition.notify()
        return ticket

    def flush(self, timeout=5.0):
        """Wait up to timeout seconds for all outstanding tickets to resolve."""
        if not isfinite(timeout) or timeout < 0:
            raise ValueError("Flush timeout must be finite and nonnegative")
        with self._condition:
            return self._condition.wait_for(lambda: self._outstanding == 0, timeout)

    def close(self, timeout=5.0):
        """Stop accepting events and wait up to timeout seconds for the worker."""
        if not isfinite(timeout) or timeout < 0:
            raise ValueError("Close timeout must be finite and nonnegative")
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self._worker.join(timeout)
        return not self._worker.is_alive()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _finish(self, ticket, result):
        with self._condition:
            ticket._future.set_result(result)
            self._outstanding -= 1
            self._condition.notify_all()

    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._pending or self._closed and not self._outstanding)
                if not self._pending:
                    return
                body, ticket = self._pending.popleft()
            try:
                result = self._deliver(body)
            except Exception:
                # Resolve the ticket even if the transport raises an unexpected local error.
                result = DeliveryResult(failure_code="transport_error")
            self._finish(ticket, result)

    def _deliver(self, body):
        for attempt in range(self._attempts):
            if attempt and self._retry_delay:
                sleep(self._retry_delay)
            request = Request(self._endpoint, data=body, headers=self._headers, method="POST")
            try:
                with self._opener.open(request, timeout=self._request_timeout) as response:
                    status = response.status
                    receipt = _durable_receipt(_response_document(response))
                    if status in (200, 201) and receipt:
                        return DeliveryResult(receipt=receipt, http_status=status)
                    result = DeliveryResult(failure_code="invalid_receipt", http_status=status)
            except HTTPError as error:
                with error:
                    document = _response_document(error)
                code = document.get("code")
                result = DeliveryResult(failure_code=code if isinstance(code, str) else "http_error", http_status=error.code,
                                        diagnostic_receipt_id=_receipt_id(document.get("receiptId")))
                if error.code not in (408, 425, 429) and error.code < 500:
                    return result
            except (URLError, OSError, HTTPException):
                result = DeliveryResult(failure_code="transport_unavailable")
        return result
