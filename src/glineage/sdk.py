"""Build OpenLineage run events and optionally deliver them asynchronously."""

from collections import Counter, deque
from concurrent.futures import Future
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
import json
from math import isfinite
from threading import Condition, Thread
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

from .contracts import (
    COMPATIBLE_FACET_SCHEMA_URL, ContractError, FACET_SCHEMA_URL, RUN_SCHEMA_URL, parse_run_event, validate_facet,
    validate_run_event,
)


def _facet(name, producer, **values):
    # Only a read count needs facet schema 0-3-0. Anything else stays at 0-2-0, which 0.2.x services accept.
    schema = FACET_SCHEMA_URL if values.get("readCount") is not None else COMPATIBLE_FACET_SCHEMA_URL
    result = {"_producer": producer, "_schemaURL": f"{schema}#/$defs/{name}",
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


def share_facet(producer, direction, *, purpose=None, mechanism=None, counterpart_endpoint_id=None, period=None,
                delivery_id=None, read_count=None):
    """Return a glineage_share facet for inputFacets or outputFacets.

    A read count says how many reads a summary of the period stands for. It needs facet schema 0-3-0.
    """
    return _dataset_facet("Share", producer, direction, purpose=purpose, mechanism=mechanism,
                          counterpartEndpointId=counterpart_endpoint_id, period=period, deliveryId=delivery_id,
                          readCount=read_count)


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

    def add_done_callback(self, callback):
        """Call callback with the DeliveryResult once the ticket resolves, at once if it already has."""
        self._future.add_done_callback(lambda future: callback(future.result()))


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


SCHEMA_FACET_URL = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet"
INPUT_STATISTICS_FACET_URL = ("https://openlineage.io/spec/facets/1-0-2/InputStatisticsInputDatasetFacet.json"
                              "#/$defs/InputStatisticsInputDatasetFacet")
JOB_TYPE_FACET_URL = "https://openlineage.io/spec/facets/2-0-4/JobTypeJobFacet.json#/$defs/JobTypeJobFacet"


def _instant(moment):
    moment = moment.astimezone(timezone.utc)
    return moment.isoformat(timespec="microseconds" if moment.microsecond else "seconds").replace("+00:00", "Z")


class ReadSummary:
    """Count an application's reads by dataset and period, and send each period's counts as one RUNNING event.

    The events belong to one long-running run, the application's, so each period gives one delivery and one
    observation for each dataset read in it. A dataset's input carries the period and the read count in
    glineage_share, the columns read in its schema facet, and the rows in inputStatistics when every read in the
    period gave them. The source's inputSchemaShowsColumnsRead says the schema facet lists the columns read.

    read() takes a lock and counts, so it is cheap from any number of threads. A period's event is sent when the period
    ends, by a background thread, or by the next read or rollover() after it. Sending goes through an AsyncSender,
    so a full queue, a closed sender or an unreachable service drops that period's summary. `dropped` counts the
    summaries dropped and `dropped_reads` the reads in them, and `failures` each drop's code. A read of a dataset past
    the period's dataset limit is dropped too, as too_many_datasets. Nothing about sending blocks the application or
    raises into it.
    close() sends the open period, ending at the time of the call. It doesn't close the sender.
    """

    def __init__(self, sender, *, producer, job, period_seconds=3600, run_id=None, max_datasets=500, clock=None,
                 background=True):
        if type(period_seconds) is not int or not 60 <= period_seconds <= 86400 or 86400 % period_seconds:
            raise ValueError("A period is 60 to 86,400 seconds and divides a day, such as 900 or 3600")
        if type(max_datasets) is not int or max_datasets <= 0:
            raise ValueError("The dataset limit must be a positive integer")
        if not isinstance(job, dict) or not all(isinstance(job.get(key), str) and job[key] for key in ("namespace", "name")):
            raise ValueError("A job needs a namespace and a name")
        self.run_id = str(UUID(str(run_id))) if run_id is not None else str(uuid4())
        self._sender = sender
        self._producer = producer
        self._job = deepcopy(job)
        # SERVICE makes the run long-running, so each period's event is a delivery of its own.
        self._job.setdefault("facets", {})["jobType"] = {
            "_producer": producer, "_schemaURL": JOB_TYPE_FACET_URL, "processingType": "SERVICE",
            "integration": "GLINEAGE_SDK"}
        self._period = timedelta(seconds=period_seconds)
        self._max_datasets = max_datasets
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        # A first event, built and checked now, so a bad producer or job fails here and not in a period's send.
        run_event(producer, event_type="RUNNING", event_time=_instant(self._clock()), run_id=self.run_id, job=self._job)
        self._lock = Condition()
        # Each open period's start, with each dataset's read count, columns, and rows (None once a read gave none).
        self._open = {}
        # The end of the last period sent. A read stamped before it, by a clock that stepped back, counts after it.
        self._floor = None
        self._closed = False
        self.sent = 0
        self.delivered = 0
        self.dropped = 0
        self.dropped_reads = 0
        self.failures = Counter()
        self._worker = None
        if background:
            self._worker = Thread(target=self._run, name="glineage-read-summary", daemon=True)
            self._worker.start()

    def _start(self, moment):
        seconds = int(self._period.total_seconds())
        return datetime.fromtimestamp(int(moment.timestamp()) // seconds * seconds, timezone.utc)

    def read(self, namespace, name, *, columns=(), rows=None):
        """Count one read of a dataset, with the columns it read and, if known, its rows."""
        if not isinstance(namespace, str) or not namespace or not isinstance(name, str) or not name:
            raise ValueError("A dataset needs a namespace and a name")
        columns = tuple(columns)
        if not all(isinstance(column, str) and column for column in columns):
            raise ValueError("Columns must be nonempty strings")
        if rows is not None and (type(rows) is not int or rows < 0):
            raise ValueError("Rows must be a nonnegative integer")
        with self._lock:
            if self._closed:
                self.dropped_reads += 1
                return
            now = self._clock()
            if self._floor is not None and now < self._floor:
                now = self._floor
            datasets = self._open.setdefault(self._start(now), {})
            entry = datasets.get((namespace, name))
            if entry is None and len(datasets) >= self._max_datasets:
                # The limit bounds both the memory a period holds and its event's size.
                self.dropped_reads += 1
                self.failures["too_many_datasets"] += 1
            else:
                if entry is None:
                    entry = datasets[namespace, name] = [0, set(), 0]
                entry[0] += 1
                entry[1].update(columns)
                entry[2] = None if rows is None or entry[2] is None else entry[2] + rows
            due = self._due(now)
        for item in due:
            self._send(*item)

    def rollover(self):
        """Send every period that has ended. The background thread does this as each period ends."""
        with self._lock:
            due = self._due(self._clock())
        for item in due:
            self._send(*item)

    def close(self, timeout=5.0):
        """Send the open periods, the last ending now, and stop the background thread. Later reads are dropped."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            now = self._clock()
            if self._floor is not None and now < self._floor:
                now = self._floor
            due = [(start, min(start + self._period, max(now, start + timedelta(microseconds=1))), datasets)
                   for start, datasets in sorted(self._open.items()) if datasets]
            self._open = {}
            self._lock.notify_all()
        for item in due:
            self._send(*item)
        if self._worker is not None:
            self._worker.join(timeout)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _due(self, now):
        """Take the periods that ended by now. Called with the lock held."""
        due = []
        for start in sorted(self._open):
            end = start + self._period
            if end > now:
                break
            datasets = self._open.pop(start)
            self._floor = max(self._floor or end, end)
            if datasets:
                due.append((start, end, datasets))
        return due

    def _event(self, start, end, datasets):
        period = {"start": _instant(start), "end": _instant(end)}
        inputs = []
        for (namespace, name), (count, columns, rows) in sorted(datasets.items()):
            item = {"namespace": namespace, "name": name}
            if columns:
                item["facets"] = {"schema": {"_producer": self._producer, "_schemaURL": SCHEMA_FACET_URL,
                                             "fields": [{"name": column} for column in sorted(columns)]}}
            facets = {"glineage_share": share_facet(self._producer, "input", period=period, read_count=count)}
            if rows is not None:
                facets["inputStatistics"] = {"_producer": self._producer, "_schemaURL": INPUT_STATISTICS_FACET_URL,
                                             "rowCount": rows}
            item["inputFacets"] = facets
            inputs.append(item)
        # The event's time is the period's start, so a period sent twice is the same event, not a second one.
        return run_event(self._producer, event_type="RUNNING", event_time=period["start"], run_id=self.run_id,
                         job=self._job, inputs=inputs)

    def _send(self, start, end, datasets):
        reads = sum(entry[0] for entry in datasets.values())
        # A summary that can't be built or queued is dropped and counted, never raised into the application.
        try:
            event = self._event(start, end, datasets)
        except ContractError as error:
            self._settle(DeliveryResult(failure_code=error.code), reads)
            return
        try:
            ticket = self._sender.submit(event)
        except Exception:  # noqa: BLE001
            self._settle(DeliveryResult(failure_code="transport_error"), reads)
            return
        with self._lock:
            self.sent += 1
        ticket.add_done_callback(lambda result: self._settle(result, reads))

    def _settle(self, result, reads):
        with self._lock:
            if result.delivered:
                self.delivered += 1
            else:
                self.dropped += 1
                self.dropped_reads += reads
                self.failures[result.failure_code or "transport_error"] += 1

    def _run(self):
        while True:
            with self._lock:
                if self._closed:
                    return
                now = self._clock()
                wait = (self._start(now) + self._period - now).total_seconds()
                # Wake just after the period ends, or on close.
                if self._lock.wait_for(lambda: self._closed, timeout=max(wait, 0) + 0.5):
                    return
                due = self._due(self._clock())
            for item in due:
                self._send(*item)
