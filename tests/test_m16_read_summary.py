"""M16 step 6: ReadSummary, which counts an application's reads and sends each period as one RUNNING event (AC-39).

The unit tests give the helper a clock they move and a sender that keeps what it is given. The integration test sends
through a sender that ingests into the test service, and the drop tests through a real AsyncSender.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import socket
import time
from threading import Lock
from uuid import UUID

import pytest

from glineage.contracts import ContractError, FACET_SCHEMA_URL, validate_run_event
from glineage.sdk import AsyncSender, DeliveryResult, DeliveryTicket, ReadSummary
from test_m1_service import OBSERVATIONS
from test_m3_service import CONSUMER, CUSTOMER, NAMESPACE, PRODUCER, configure, service  # noqa: F401


JOB = {"namespace": "glineage-m0-airflow", "name": "billing"}
ORDERS = "crm.orders"


class Clock:
    def __init__(self, time="10:00:00"):
        self.now = self.at(time)
        self.lock = Lock()

    @staticmethod
    def at(time):
        return datetime.fromisoformat(f"2026-11-23T{time}+00:00")

    def __call__(self):
        with self.lock:
            return self.now

    def set(self, time):
        with self.lock:
            self.now = self.at(time)


class Kept:
    """A sender that keeps each event and resolves its ticket at once, as delivered or with a failure code."""

    def __init__(self, failure=None):
        self.events = []
        self.failure = failure

    def submit(self, event):
        validate_run_event(event)
        self.events.append(event)
        ticket = DeliveryTicket()
        ticket._future.set_result(DeliveryResult(failure_code=self.failure) if self.failure else DeliveryResult(
            receipt=object()))
        return ticket


def summary(sender=None, clock=None, **values):
    return ReadSummary(sender or Kept(), producer=PRODUCER, job=JOB, clock=clock or Clock(), background=False, **values)


def inputs(event):
    return {item["name"]: item for item in event["inputs"]}


def test_a_period_s_reads_go_as_one_running_event_of_the_long_running_run():
    sender, clock = Kept(), Clock("10:00:00")
    reads = summary(sender, clock)
    for second in range(0, 3600, 360):
        clock.set(f"10:{second // 60:02d}:{second % 60:02d}")
        reads.read(NAMESPACE, CUSTOMER, columns=("id",), rows=2)
    reads.read(NAMESPACE, CUSTOMER, columns=("segment", "id"), rows=5)
    reads.read(NAMESPACE, ORDERS)
    assert sender.events == []
    clock.set("11:00:00")
    reads.rollover()
    event, = sender.events
    assert (event["eventType"], event["eventTime"], event["run"]["runId"]) == ("RUNNING", "2026-11-23T10:00:00Z",
                                                                                reads.run_id)
    UUID(reads.run_id)
    job_type = event["job"]["facets"]["jobType"]
    assert (job_type["processingType"], job_type["integration"]) == ("SERVICE", "GLINEAGE_SDK")
    customer, orders = inputs(event)[CUSTOMER], inputs(event)[ORDERS]
    share = customer["inputFacets"]["glineage_share"]
    assert share["_schemaURL"].startswith(FACET_SCHEMA_URL)
    assert share["period"] == {"start": "2026-11-23T10:00:00Z", "end": "2026-11-23T11:00:00Z"}
    assert share["readCount"] == 11
    assert [field["name"] for field in customer["facets"]["schema"]["fields"]] == ["id", "segment"]
    assert customer["inputFacets"]["inputStatistics"]["rowCount"] == 25
    # A read that gave no columns or rows leaves the schema and the statistics out, rather than understating them.
    assert orders["inputFacets"]["glineage_share"]["readCount"] == 1
    assert "facets" not in orders and "inputStatistics" not in orders["inputFacets"]
    assert (reads.sent, reads.delivered, reads.dropped) == (1, 1, 0)


def test_rows_appear_only_when_every_read_in_the_period_gave_them():
    sender = Kept()
    reads = summary(sender)
    reads.read(NAMESPACE, CUSTOMER, rows=3)
    reads.read(NAMESPACE, CUSTOMER)
    reads.read(NAMESPACE, CUSTOMER, rows=4)
    reads.close()
    assert "inputStatistics" not in inputs(sender.events[0])[CUSTOMER]["inputFacets"]


def test_a_period_that_ends_during_a_burst_is_sent_by_the_first_read_after_it():
    sender, clock = Kept(), Clock("10:59:59.999999")
    reads = summary(sender, clock)
    reads.read(NAMESPACE, CUSTOMER)
    clock.set("11:00:00")
    reads.read(NAMESPACE, CUSTOMER)
    reads.read(NAMESPACE, CUSTOMER)
    event, = sender.events
    assert event["eventTime"] == "2026-11-23T10:00:00Z"
    assert inputs(event)[CUSTOMER]["inputFacets"]["glineage_share"]["readCount"] == 1
    clock.set("12:00:00")
    reads.rollover()
    assert [inputs(event)[CUSTOMER]["inputFacets"]["glineage_share"]["readCount"] for event in sender.events] == [1, 2]
    assert [event["eventTime"] for event in sender.events] == ["2026-11-23T10:00:00Z", "2026-11-23T11:00:00Z"]


def test_a_quiet_period_sends_nothing_and_a_clock_that_steps_back_counts_after_what_was_sent():
    sender, clock = Kept(), Clock("10:10:00")
    reads = summary(sender, clock)
    reads.read(NAMESPACE, CUSTOMER)
    clock.set("12:30:00")
    reads.rollover()
    assert len(sender.events) == 1
    clock.set("10:20:00")
    reads.read(NAMESPACE, CUSTOMER)
    clock.set("12:31:00")
    reads.close()
    # The read stamped 10:20, after 10:00 to 11:00 was sent, counts in the first period still open, from 11:00.
    assert [event["eventTime"] for event in sender.events] == ["2026-11-23T10:00:00Z", "2026-11-23T11:00:00Z"]


def test_close_sends_the_open_period_ending_now_and_drops_later_reads():
    sender, clock = Kept(), Clock("10:00:00")
    reads = summary(sender, clock)
    reads.read(NAMESPACE, CUSTOMER)
    clock.set("10:24:30")
    reads.close()
    reads.close()
    event, = sender.events
    assert inputs(event)[CUSTOMER]["inputFacets"]["glineage_share"]["period"] == {
        "start": "2026-11-23T10:00:00Z", "end": "2026-11-23T10:24:30Z"}
    reads.read(NAMESPACE, CUSTOMER)
    assert reads.dropped_reads == 1 and len(sender.events) == 1


def test_reads_from_many_threads_are_each_counted_once():
    sender, clock = Kept(), Clock("10:00:00")
    reads = summary(sender, clock)

    def work(thread):
        for index in range(1000):
            reads.read(NAMESPACE, CUSTOMER if index % 2 else ORDERS, columns=(f"c{thread}",), rows=1)
    with ThreadPoolExecutor(max_workers=10) as workers:
        list(workers.map(work, range(10)))
    clock.set("11:00:00")
    reads.rollover()
    event, = sender.events
    counts = {name: item["inputFacets"]["glineage_share"]["readCount"] for name, item in inputs(event).items()}
    assert counts == {CUSTOMER: 5000, ORDERS: 5000}
    assert inputs(event)[CUSTOMER]["inputFacets"]["inputStatistics"]["rowCount"] == 5000
    assert len(inputs(event)[CUSTOMER]["facets"]["schema"]["fields"]) == 10


def test_a_dropped_summary_is_counted_and_never_raised():
    reads = summary(Kept(failure="queue_full"))
    for _ in range(3):
        reads.read(NAMESPACE, CUSTOMER)
    reads.close()
    assert (reads.sent, reads.delivered, reads.dropped, reads.dropped_reads) == (1, 0, 1, 3)
    assert reads.failures == {"queue_full": 1}

    class Raising:
        def submit(self, event):
            raise RuntimeError("the sender broke")
    broken = summary(Raising())
    broken.read(NAMESPACE, CUSTOMER)
    broken.close()
    assert (broken.sent, broken.dropped, broken.failures) == (0, 1, {"transport_error": 1})


def test_reads_past_the_dataset_limit_are_dropped_and_counted():
    sender = Kept()
    reads = summary(sender, max_datasets=2)
    for name in ("a", "b", "c", "a", "c"):
        reads.read(NAMESPACE, name)
    reads.close()
    assert sorted(inputs(sender.events[0])) == ["a", "b"]
    assert reads.dropped_reads == 2 and reads.failures == {"too_many_datasets": 2}


def test_a_closed_or_unreachable_sender_drops_the_summary():
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        target = f"http://127.0.0.1:{offline.getsockname()[1]}"
        sender = AsyncSender(target, "local-test-bearer-token", request_timeout=0.2, max_attempts=1, retry_delay=0)
        reads = summary(sender)
        reads.read(NAMESPACE, CUSTOMER)
        reads.close()
        assert sender.flush(timeout=5)
        assert reads.failures == {"transport_unavailable": 1} and reads.dropped_reads == 1
        sender.close()
        closed = summary(sender)
        closed.read(NAMESPACE, CUSTOMER)
        closed.close()
        assert closed.failures == {"sender_closed": 1}


def test_the_background_thread_sends_a_period_when_it_ends():
    sender, clock = Kept(), Clock("10:59:59.900000")
    reads = ReadSummary(sender, producer=PRODUCER, job=JOB, clock=clock)
    try:
        reads.read(NAMESPACE, CUSTOMER)
        clock.set("11:00:00.100000")
        deadline = time.monotonic() + 5
        while not sender.events and time.monotonic() < deadline:
            time.sleep(0.05)
        assert len(sender.events) == 1
    finally:
        reads.close(timeout=5)
    assert not reads._worker.is_alive()


@pytest.mark.parametrize("values, message", [
    ({"period_seconds": 30}, "60 to 86,400"),
    ({"period_seconds": 7000}, "divides a day"),
    ({"period_seconds": 3600.0}, "60 to 86,400"),
    ({"max_datasets": 0}, "dataset limit"),
    ({"job": {"namespace": "pricing"}}, "namespace and a name"),
    ({"run_id": "not a uuid"}, "badly formed"),
])
def test_settings_are_checked_when_the_helper_is_made(values, message):
    arguments = {"producer": PRODUCER, "job": JOB, "background": False, **values}
    with pytest.raises(ValueError, match=message):
        ReadSummary(Kept(), **arguments)


def test_a_bad_producer_fails_when_the_helper_is_made_and_bad_reads_raise_at_once():
    with pytest.raises(ContractError):
        ReadSummary(Kept(), producer="not a uri", job=JOB, background=False)
    reads = summary()
    for arguments, values in ((("", CUSTOMER), {}), ((NAMESPACE, CUSTOMER), {"columns": ("",)}),
                              ((NAMESPACE, CUSTOMER), {"rows": -1}), ((NAMESPACE, CUSTOMER), {"rows": 1.5})):
        with pytest.raises(ValueError):
            reads.read(*arguments, **values)


class Ingesting:
    """A sender that ingests each event into the test service, as the producer, and resolves its ticket."""

    def __init__(self, service):
        self.service = service

    def submit(self, event):
        response = self.service.ingest(event, "producer")
        ticket = DeliveryTicket()
        ticket._future.set_result(DeliveryResult(receipt=object()) if response.status_code in (200, 201)
                                  else DeliveryResult(failure_code=response.json().get("code"),
                                                      http_status=response.status_code))
        return ticket


@pytest.mark.integration
def test_ac39_ten_thousand_reads_in_an_hour_give_one_observation_and_one_delivery(service):
    configure(service)
    clock = Clock("10:00:00")
    reads = summary(Ingesting(service), clock)

    def work(thread):
        # Each thread moves the shared clock through its own six minutes of the hour as it reads.
        for index in range(1000):
            with clock.lock:
                clock.now = Clock.at("10:00:00") + timedelta(seconds=360 * thread + index * 9 // 25)
            reads.read(NAMESPACE, CUSTOMER, columns=("id", "segment") if index % 2 else ("id",))
    # Ten threads, a thousand reads each, through the hour.
    with ThreadPoolExecutor(max_workers=10) as workers:
        list(workers.map(work, range(10)))
    clock.set("11:00:00")
    reads.rollover()
    assert (reads.sent, reads.delivered, reads.dropped) == (1, 1, 0)
    service.time = datetime(2026, 11, 23, 11, 5, tzinfo=timezone.utc)
    service.advance()
    observations = [item for item in service.request("GET", OBSERVATIONS).json()["items"]
                    if item["edge"]["dataset"]["name"] == CUSTOMER]
    observation, = observations
    assert observation["edge"]["consumerId"] == CONSUMER
    assert (observation["eventTime"], observation["readCount"]) == ("2026-11-23T10:00:00Z", 10_000)
    register = service.request("GET", f"/api/v1/consumers?namespace={NAMESPACE}&name={CUSTOMER}"
                                      "&at=2026-11-23T11:05:00Z&since=2026-11-23T09:00:00Z").json()
    row, = [row for row in register["items"] if row["consumer"]["endpointId"] == CONSUMER]
    assert row["movement"]["observations"] == 1 and row["movement"]["cadence"]["deliveries"] == 1
