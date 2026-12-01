"""M11 step 1: transit legs link by delivery ID, so a change re-derives only the runs it can reach.

Seeded random hand-off histories mix writers with and without delivery IDs, readers whose IDs match, differ or are
missing, late writers, repeated IDs, withdrawals and replacements, under a monitored scope with checkpoints. Live
projection in small batches, a rebuild, and a rebuild in which every run is in every transit scope must all agree,
coverage notices included.
"""

from collections import defaultdict
from datetime import datetime, timedelta
import random
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from glineage import passages, projection, transit
from glineage.projection import project_batch
from glineage.sdk import run_event, share_facet
from test_m1_service import Harness, authentication, endpoint, mapping, register_source


pytestmark = pytest.mark.integration
PRODUCER = "https://glineage.example/m11-transit"
SOURCE = "airflow-fixture"
HUB, WRITER, READER = "store://hub", "app://writer", "app://reader"
NAMESPACE, JOBS = "warehouse", "glineage-m11"
START = datetime.fromisoformat("2026-11-20T00:00:00+00:00")
TABLES = ("graph_observation", "projection_diagnostic", "projection_coverage_notice", "projection_transit_leg")


@pytest.fixture
def service(empty_schema):
    auth = authentication({"monitor": {"permissions": ["coverage:write"], "sourceId": SOURCE},
                           "maintainer": {"permissions": ["evidence:correct", "projection:rebuild"]}})
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def stamp(at):
    return at.isoformat().replace("+00:00", "Z")


def handoff(direction, identifier):
    """The hub dataset, with a share facet naming `identifier`, a share facet without one (""), or none (None)."""
    item = {"namespace": NAMESPACE, "name": "handoff.daily"}
    if identifier is not None:
        container = "inputFacets" if direction == "input" else "outputFacets"
        # A share facet needs a property, so one without a delivery ID names a purpose.
        item[container] = {"glineage_share": share_facet(PRODUCER, direction, delivery_id=identifier)
                           if identifier else share_facet(PRODUCER, direction, purpose="reporting")}
    return item


def snapshot(service):
    with service.store.connect() as connection:
        return {table: sorted(map(repr, connection.execute(f"SELECT * FROM {table}").fetchall())) for table in TABLES}


def history(service, seed):
    """Send a random hand-off history, projecting in batches of random size as it goes."""
    chance = random.Random(seed)
    for identity, kind, transit in ((HUB, "data_store", True), (WRITER, "application", False), (READER, "application", False)):
        service.register("register_endpoint", endpoint(identity, kind, transit=transit))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "handoff.*", HUB))
    for job, identity in (("writer", WRITER), ("reader", READER)):
        service.register("register_mapping", mapping("job", JOBS, job, identity))
    register_source(service, SOURCE, jobScopes=[{"namespace": JOBS, "name": "*"}])
    service.register("register_scope", {
        "scopeId": "handoffs", "sourceId": SOURCE, "endpointId": WRITER, "direction": "outbound",
        "dataset": {"namespace": NAMESPACE, "name": "handoff.daily"}, "counterpartyEndpointIds": [READER],
        "effectiveFrom": stamp(START)})

    at, written, receipts, future = START, [], [], []

    def send(*events):
        for event in events:
            service.time = max(service.time, datetime.fromisoformat(event["eventTime"].replace("Z", "+00:00"))
                               + timedelta(seconds=30))
            response = service.request("POST", "/api/v1/lineage", "producer", json=event)
            assert response.status_code in (200, 201), response.text
            receipts.append((event, response.json()))
        if chance.random() < 0.6:
            project_batch(service.store, chance.randint(1, 5))

    for step in range(45):
        at += timedelta(hours=chance.uniform(0, 7))
        # Some events report times well before the latest, as late deliveries do.
        when = at - timedelta(hours=chance.uniform(2, 30)) if chance.random() < 0.15 else at
        action = chance.random()
        job = {"namespace": JOBS, "name": "writer"}
        if action < 0.40:
            choice = chance.random()
            identifier = (future.pop(0) if future and choice < 0.2 else chance.choice(written) if written and choice < 0.3
                          else None if choice < 0.45 else "" if choice < 0.5 else f"d{step}")
            run = uuid4()
            if identifier and chance.random() < 0.2:
                # A START that lists the dataset without the facet, then a COMPLETE that names the delivery.
                send(run_event(PRODUCER, event_type="START", event_time=stamp(when), run_id=run, job=job,
                               outputs=[handoff("output", None)]),
                     run_event(PRODUCER, event_type="COMPLETE", event_time=stamp(when + timedelta(minutes=5)), run_id=run,
                               job=job, outputs=[handoff("output", identifier)]))
            else:
                send(run_event(PRODUCER, event_type="COMPLETE", event_time=stamp(when), run_id=run, job=job,
                               outputs=[handoff("output", identifier)]))
            if identifier:
                written.append(identifier)
        elif action < 0.80:
            choice = chance.random()
            if choice < 0.45 and written:
                identifier = chance.choice(written)
            elif choice < 0.6:
                identifier = f"late{step}"
                future.append(identifier)
            else:
                identifier = None if choice < 0.8 else "" if choice < 0.85 else f"other{step}"
            send(run_event(PRODUCER, event_type="COMPLETE", event_time=stamp(when), run_id=uuid4(),
                           job={"namespace": JOBS, "name": "reader"}, inputs=[handoff("input", identifier)]))
        elif action < 0.88 and receipts:
            event, receipt = chance.choice(receipts)
            command = {"commandId": str(uuid4()), "supersedesReceiptId": receipt["receiptId"], "reason": "Test correction"}
            if event["inputs"] and chance.random() < 0.6:
                replacement = {**event, "inputs": [handoff("input", chance.choice([None, f"swap{step}", *written[-3:]]))]}
                command.update(action="replace", replacement=replacement)
            else:
                command["action"] = "withdraw"
            response = service.request("POST", "/api/v1/operator/event-corrections", "maintainer", json=command)
            # Correcting an already corrected receipt is refused, which this history may try.
            assert response.status_code in (200, 201, 409), response.text
        else:
            service.time = max(service.time, at + timedelta(minutes=1))
            body = {"commandId": str(uuid4()), "kind": "checkpoint", "scopeId": "handoffs",
                    "interval": {"start": stamp(at - timedelta(hours=chance.uniform(4, 24))), "end": stamp(at)}}
            response = service.request("POST", "/api/v1/coverage/commands", "monitor", json=body)
            assert response.status_code == 201, response.text
    service.advance()


def every_run(cursor, table, runs, window):
    """A transit scope that holds every run, as an oracle for the scoped derivation."""
    everything = {row["run_key"] for row in cursor.execute("SELECT run_key FROM run_identity")} | set(runs)
    return everything, everything


# Seeds 8 and 17 found a reader that a withdrawal left pairing with an earlier writer, whose diagnostic live projection
# kept. Sweeps of 400 seeds pass.
@pytest.mark.parametrize("seed", [*range(9), 17])
def test_scoped_transit_derivation_matches_deriving_every_run(service, monkeypatch, seed):
    history(service, seed)
    live = snapshot(service)
    assert live["projection_transit_leg"], "the history has transit legs"
    rebuilt = service.request("POST", "/api/v1/operator/projection/rebuild", "maintainer").json()
    # The rebuild derives every observation at once, and live projection derived them run by run in its scopes.
    assert rebuilt["matchesActive"], "live projection differs from a rebuild"
    assert snapshot(service) == live
    # Coverage notices derive each entry's runs in its transit scope. Deriving every run must give the same notices.
    monkeypatch.setattr(projection, "transit_scope", every_run)
    oracle = service.request("POST", "/api/v1/operator/projection/rebuild", "maintainer").json()
    assert oracle["matchesActive"], "notices differ when every run is in every scope"
    assert snapshot(service) == live


def test_keyed_hand_offs_link_by_id_and_an_unsettled_reader_links_by_window(service):
    """With delivery IDs on both sides, a hand-off's scope holds only its own pair."""
    history_events = []
    for identity, kind, transit in ((HUB, "data_store", True), (WRITER, "application", False), (READER, "application", False)):
        service.register("register_endpoint", endpoint(identity, kind, transit=transit))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "handoff.*", HUB))
    for job, identity in (("writer", WRITER), ("reader", READER)):
        service.register("register_mapping", mapping("job", JOBS, job, identity))
    register_source(service, SOURCE, jobScopes=[{"namespace": JOBS, "name": "*"}])
    runs = {}
    for index in range(6):
        at = START + timedelta(minutes=10 * index)
        for name, direction, offset in (("writer", "output", 0), ("reader", "input", 5)):
            run = uuid4()
            runs[(name, index)] = run
            event = run_event(PRODUCER, event_type="COMPLETE", event_time=stamp(at + timedelta(minutes=offset)), run_id=run,
                              job={"namespace": JOBS, "name": name},
                              **{f"{direction}s": [handoff(direction, f"d{index}")]})
            service.time = at + timedelta(minutes=offset, seconds=30)
            assert service.request("POST", "/api/v1/lineage", "producer", json=event).status_code == 201
            history_events.append(event)
    # A reader whose delivery no writer carries.
    service.time = START + timedelta(hours=2)
    stray = run_event(PRODUCER, event_type="COMPLETE", event_time=stamp(START + timedelta(hours=1)), run_id=uuid4(),
                      job={"namespace": JOBS, "name": "reader"}, inputs=[handoff("input", "nobody")])
    assert service.request("POST", "/api/v1/lineage", "producer", json=stray).status_code == 201
    service.advance()

    table = projection._table("projection_transit_leg", False)
    with service.store.connect() as connection, connection.cursor() as cursor:
        def run_key(name, index):
            return cursor.execute("SELECT run_key FROM accepted_event a JOIN ledger_entry e USING (position) "
                                  "WHERE e.payload #>> '{event,run,runId}' = %s", (str(runs[(name, index)]),)).fetchone()["run_key"]

        reader = run_key("reader", 3)
        affected, inputs = passages.transit_scope(cursor, table, [reader], 86_400)
        assert affected == inputs == {reader, run_key("writer", 3)}
        stray_key = cursor.execute("SELECT run_key FROM projection_transit_leg WHERE delivery_keys = ARRAY[%s]",
                                   (passages.stable_key("delivery", "nobody"),)).fetchone()["run_key"]
        # Its reason depends on the writers with other IDs within the window, so its scope holds them.
        _, wide = passages.transit_scope(cursor, table, [stray_key], 86_400)
        assert {run_key("writer", index) for index in range(6)} <= wide
        legs = {row["run_key"]: row for row in cursor.execute("SELECT * FROM projection_transit_leg")}
        assert not legs[reader]["unkeyed"] and legs[run_key("writer", 3)]["certain_keys"] == [
            passages.stable_key("delivery", "d3")]
        assert legs[reader]["settled"] and not legs[stray_key]["settled"]

    # A writer received later but delivered first carries the stray reader's ID. Live projection indexes only the
    # writer's run, and must still record that the reader is now settled, which narrows its scope to the pair.
    late = run_event(PRODUCER, event_type="COMPLETE", event_time=stamp(START + timedelta(minutes=55)), run_id=uuid4(),
                     job={"namespace": JOBS, "name": "writer"}, outputs=[handoff("output", "nobody")])
    service.time = START + timedelta(hours=3)
    assert service.request("POST", "/api/v1/lineage", "producer", json=late).status_code == 201
    service.advance()
    with service.store.connect() as connection, connection.cursor() as cursor:
        assert cursor.execute("SELECT settled FROM projection_transit_leg WHERE run_key = %s",
                              (stray_key,)).fetchone()["settled"]
        affected, inputs = passages.transit_scope(cursor, table, [stray_key], 86_400)
        assert len(affected) == len(inputs) == 2
    assert service.request("POST", "/api/v1/operator/projection/rebuild", "maintainer").json()["matchesActive"]


def scanned(leg, producers, legs, window):
    """Transit correlation as it was before M11: a scan of every writer on the passage. Kept as a reference."""
    instant, earliest, delivery_id = leg.delivery.update.at, leg.delivery.update.at.minus(window), leg.origin.delivery_id
    exact, possible, incompatible = defaultdict(list), defaultdict(list), False
    writers = producers.get(leg.input_passage)
    for index in sorted(index for _, index in writers.all) if writers else ():
        candidate = legs[index]
        at, other_id = candidate.delivery.update.at, candidate.form.delivery_id
        if at > instant or candidate.delivery.update.run_key == leg.delivery.update.run_key:
            continue
        if delivery_id is not None and other_id is not None:
            if delivery_id == other_id:
                exact[candidate.delivery_key].append(index)
            elif at >= earliest:
                incompatible = True
        elif at >= earliest:
            possible[candidate.delivery_key].append(index)
    if len(exact) == 1:
        return next(iter(exact.values())), None
    if exact:
        in_window = [index for group in exact.values() for index in group if legs[index].delivery.update.at >= earliest]
        in_window.extend(index for group in possible.values() for index in group)
        return sorted(in_window), "transit_delivery_ambiguous"
    if possible:
        return sorted(index for group in possible.values() for index in group), "transit_delivery_id_missing"
    return [], "transit_delivery_id_conflict" if incompatible else "transit_handoff_unresolved"


@pytest.mark.parametrize("seed", [3, 8, 17])
def test_indexed_correlation_pairs_exactly_as_scanning_every_writer(service, monkeypatch, seed):
    indexed, calls = transit._correlate, []

    def checked(leg, producers, legs, window):
        result = indexed(leg, producers, legs, window)
        assert result == scanned(leg, producers, legs, window)
        calls.append(result[1])
        return result

    monkeypatch.setattr(transit, "_correlate", checked)
    history(service, seed)
    assert service.request("POST", "/api/v1/operator/projection/rebuild", "maintainer").json()["matchesActive"]
    # Each history pairs exactly and reaches at least one other outcome.
    assert None in calls and len(set(calls)) >= 2
