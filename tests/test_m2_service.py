from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from conftest import CONFORMANCE
from test_api_and_conformance import _component_validator
from test_m1_service import END, REGISTRY, REPORT, Harness, authentication, endpoint, mapping, register_source


pytestmark = pytest.mark.integration
ISSUE = "/api/v1/reports"
PROVIDER = "store://crm"
CONSUMER = "app://billing"
NAMESPACE = "postgresql://warehouse"
CUSTOMER = "crm.public.customer"
START = "2026-11-23T10:00:00Z"
LATE = "2026-11-23T12:30:00Z"


@pytest.fixture
def service(empty_schema):
    auth = authentication({
        "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
        "consumer": {"permissions": ["agreement:write"], "partyIds": ["billing-team"]},
        "unrelated": {"permissions": ["agreement:write"], "partyIds": ["other-team"]},
        "issuer": {"permissions": ["report:issue"]},
    })
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
        harness.register("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team"))
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
        harness.register("register_mapping", mapping("job", "glineage-m0-airflow", "glineage_m0.read_customers", CONSUMER))
        register_source(harness)
        harness.advance()
        yield harness


def command(kind, data, command_id=None):
    return {"version": 1, "commandId": command_id or str(uuid4()), "kind": kind, "data": data}


def submit(service, kind, data, actor="provider"):
    response = service.request("POST", REGISTRY, actor, json=command(kind, data))
    assert response.status_code == 201, response.text
    return response.json()


def proposal(agreement_id="agreement", revision_id="v1", names=(CUSTOMER,), **overrides):
    return {
        "agreementId": agreement_id, "revisionId": revision_id,
        "providerId": PROVIDER, "consumerId": CONSUMER, "purpose": "invoicing",
        "selectors": [{"namespace": NAMESPACE, "name": name} for name in names],
        "validFrom": START, **overrides,
    }


def transition(agreement_id="agreement", revision_id="v1", at=START, **overrides):
    return {"agreementId": agreement_id, "revisionId": revision_id, "effectiveAt": at, **overrides}


def declare(service, agreement_id="agreement", revision_id="v1", at=START, **overrides):
    submit(service, "propose_agreement", proposal(agreement_id, revision_id, **overrides))
    return submit(service, "activate_agreement", transition(agreement_id, revision_id, at))


def flow(service, fixture, at, dataset=CUSTOMER, *, claim=None, final_claim=None):
    updates = deepcopy(fixture)
    run = str(uuid4())
    for event in updates:
        event["run"]["runId"] = run
        event["eventTime"] = at
    updates[0]["inputs"][0]["name"] = dataset
    for event, agreement in zip(updates, (claim, final_claim), strict=True):
        if agreement is not None:
            facet = next(item["valid"] for item in json.loads(CONFORMANCE.joinpath("facet-examples.json").read_text())
                         if item["className"] == "GlineageAgreementInputDatasetFacet")
            values = {"_producer": facet["_producer"], "_schemaURL": facet["_schemaURL"], **agreement}
            if not event["inputs"]:
                event["inputs"] = [{"namespace": NAMESPACE, "name": dataset}]
            event["inputs"][0]["inputFacets"] = {"glineage_agreement": values}
    receipts = []
    for event in updates:
        response = service.ingest(event)
        assert response.status_code == 201, response.text
        receipts.append(response.json())
    return updates, receipts


def issue(service, **values):
    result = service.request("POST", ISSUE, "issuer", json={"reportEnd": END, **values})
    assert result.status_code in (200, 201), result.text
    return result.json()


def get_report(service, receipt, **params):
    result = service.request("GET", f"{ISSUE}/{receipt['reportId']}", params=params)
    assert result.status_code == 200, result.text
    return result.json()


def history(service, finding_id):
    result = service.request("GET", f"/api/v1/findings/{finding_id}")
    assert result.status_code == 200, result.text
    return result.json()


def test_backdated_activation_changes_reissue_with_immutable_original_and_pending_guard(service, airflow_events, openapi_contract):
    _, receipts = flow(service, airflow_events, "2026-11-23T11:00:00Z")
    service.advance()
    first = issue(service, minCheckpoint=receipts[-1]["checkpoint"])
    original = get_report(service, first)
    assert original["rows"][0]["primary"] == "undeclared_flow"
    assert service.request("GET", f"{ISSUE}/{first['reportId']}", "issuer").status_code == 403
    assert service.request("POST", ISSUE, json={"reportEnd": END}).status_code == 403

    proposed = submit(service, "propose_agreement", proposal(cadenceSeconds=3600, cadenceTolerance=0.2), "consumer")
    payload = command("activate_agreement", transition())
    forbidden = service.request("POST", REGISTRY, "consumer", json=payload)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "agreement_party_forbidden"
    activated = service.request("POST", REGISTRY, "provider", json=payload)
    assert activated.status_code == 201, activated.text
    received = activated.json()
    assert received["revisionId"] == "v1"
    retry = service.request("POST", REGISTRY, "provider", json=payload)
    assert (retry.status_code, retry.json()) == (200, received)
    assert service.request("POST", REGISTRY, "consumer", json=payload).status_code == 403
    pending = service.request("POST", ISSUE, "issuer", json={"reportEnd": END, "minCheckpoint": received["checkpoint"]})
    assert pending.status_code == 202
    assert pending.headers["retry-after"] == "1"
    assert service.report()["rows"][0]["primary"] == "undeclared_flow"
    assert service.request("GET", "/api/v1/agreements/agreement", params={"minCheckpoint": proposed["checkpoint"]}).status_code == 202

    service.advance()
    second = issue(service, minCheckpoint=received["checkpoint"])
    assert second["reportId"] != first["reportId"]
    governed = get_report(service, second)
    _component_validator(openapi_contract, "Report").validate(governed)
    assert governed["rows"][0]["primary"] == "governed_flow"
    assert governed["rows"][0]["window"]["start"] == "2026-11-23T10:48:00Z"
    row = governed["rows"][0]
    assert row["activeAgreement"]["activationReceiptId"] == received["receiptId"]
    assert row["observations"][0]["eventTime"] == "2026-11-23T11:00:00Z"
    assert row["observations"][0]["authority"] == "covered"
    assert row["observations"][0]["evidenceReceipts"] == [part["receiptId"] for part in receipts]

    assert get_report(service, first) == original
    old_finding = original["rows"][0]["findingDetails"][0]["id"]
    revisions = history(service, old_finding)
    for revision in revisions:
        _component_validator(openapi_contract, "FindingRevision").validate(revision)
    assert [item["status"] for item in revisions] == ["issued", "withdrawn"]
    assert revisions[-1]["supersedesId"] == old_finding
    assert revisions[-1]["reportId"] == second["reportId"]
    assert issue(service) == second

    state = service.request("GET", "/api/v1/agreements/agreement").json()["revisions"][0]
    assert state["proposal"]["partyIds"] == ["billing-team"]
    assert state["activation"]["partyIds"] == ["crm-team"]
    assert state["activation"]["effectiveAt"] == START
    assert state["activation"]["receivedAt"] == received["receivedAt"]
    assert state["status"] == "active"


@pytest.mark.parametrize("closure", ["expiry", "suspend_agreement", "terminate_agreement"])
def test_event_time_boundary_distinguishes_covered_and_lapsed_observations(service, airflow_events, closure):
    options = {"validTo": END} if closure == "expiry" else {}
    declare(service, **options)
    if closure != "expiry":
        submit(service, closure, transition(at=END))
    service.time = datetime.fromisoformat(LATE)
    flow(service, airflow_events, "2026-11-23T11:59:59.999999999Z")
    flow(service, airflow_events, END)
    service.advance()

    report = service.report(reportEnd=LATE)
    row = report["rows"][0]
    assert row["activeRevisionId"] is None
    assert row["primary"] == "expired_but_flowing"
    older, later = row["observations"]
    assert older["authority"] == "covered"
    assert later["authority"] == "lapsed"
    assert later["agreement"]["lapsedAt"] == END
    reasons = {"expiry": "expired", "suspend_agreement": "suspended", "terminate_agreement": "terminated"}
    assert later["agreement"]["lapseReason"] == reasons[closure]
    assert row["findingDetails"][0]["observations"] == [later]


def test_amendment_retains_old_authority_and_records_lapse_for_removed_dataset(service, airflow_events):
    removed = "crm.public.removed"
    declare(service, names=(CUSTOMER, removed))
    submit(service, "propose_agreement", proposal(revision_id="v2"), "consumer")
    boundary = "2026-11-23T11:30:00Z"
    submit(service, "amend_agreement", transition(revision_id="v2", at=boundary, expectedPredecessorRevisionId="v1"))
    for name in (CUSTOMER, removed):
        flow(service, airflow_events, "2026-11-23T11:29:59Z", name)
        flow(service, airflow_events, boundary, name)
    service.advance()

    rows = {row["edge"]["dataset"]["name"]: row for row in service.report()["rows"]}
    kept = rows[CUSTOMER]
    assert kept["activeRevisionId"] == "v2"
    assert kept["primary"] == "governed_flow"
    assert [item["agreement"]["revisionId"] for item in kept["observations"]] == ["v1", "v2"]
    lost = rows[removed]
    assert lost["primary"] == "expired_but_flowing"
    assert lost["observations"][-1]["agreement"]["lapseReason"] == "superseded"
    assert lost["activeRevisionId"] is None


def test_scheduled_validity_controls_start_even_when_activation_is_backdated(service, airflow_events):
    boundary = "2026-11-23T11:30:00Z"
    declare(service, validFrom=boundary)
    flow(service, airflow_events, "2026-11-23T11:29:59Z")
    flow(service, airflow_events, boundary)
    service.advance()
    older, later = service.report()["rows"][0]["observations"]
    assert (older["authority"], later["authority"]) == ("undeclared", "covered")


def test_predecessor_can_be_suspended_before_a_scheduled_successor(service, airflow_events):
    declare(service)
    submit(service, "propose_agreement", proposal(revision_id="v2"))
    successor_start = "2026-11-23T11:30:00Z"
    submit(service, "amend_agreement", transition(revision_id="v2", at=successor_start, expectedPredecessorRevisionId="v1"))
    submit(service, "suspend_agreement", transition(at="2026-11-23T11:00:00Z"))
    flow(service, airflow_events, "2026-11-23T11:15:00Z")
    flow(service, airflow_events, successor_start)
    service.advance()
    first, second = service.report()["rows"][0]["observations"]
    assert first["authority"] == "lapsed"
    assert first["agreement"]["lapseReason"] == "suspended"
    assert second["authority"] == "covered"
    assert second["agreement"]["revisionId"] == "v2"


def test_claim_mismatch_keeps_independent_matched_agreement_and_latest_whole_facet(service, airflow_events):
    declare(service)
    _, wrong = flow(service, airflow_events, "2026-11-23T11:10:00Z", claim={"agreementId": "different"})
    _, corrected = flow(service, airflow_events, "2026-11-23T11:20:00Z",
                        claim={"agreementId": "different", "contract": {"type": "ODCS", "id": "misread", "version": "1.0.0"}},
                        final_claim={"agreementId": "agreement"})
    service.advance()

    row = service.report()["rows"][0]
    assert row["primary"] == "claim_mismatch"
    first, second = row["observations"]
    assert first["authority"] == "covered"
    assert first["agreement"]["agreementId"] == "agreement"
    assert first["claim"]["receiptId"] == wrong[0]["receiptId"]
    assert first["claimStatus"] == "mismatch"
    assert second["claimStatus"] == "matched"
    assert second["claim"] == {"agreementId": "agreement", "receiptId": corrected[1]["receiptId"]}
    evidence = service.request("GET", f"/api/v1/evidence/{first['claim']['receiptId']}").json()
    assert evidence["normalized"]["inputs"][0]["inputFacets"]["glineage_agreement"]["agreementId"] == "different"


def test_version_range_uses_semver_and_literal_pins_keep_build_metadata(service, airflow_events):
    declare(service, contractRefs=[
        {"type": "ODCS", "id": "ranged", "versionRange": {"min": "2.1.0-rc.1", "max": "2.1.0"}},
        {"type": "ODCS", "id": "pinned", "version": "1.4.0+build.27"},
    ])
    for index, contract_id, version in ((1, "ranged", "2.1.0+new"), (2, "ranged", "2.1.0-alpha"),
                                        (3, "ranged", "02.1.0"), (4, "pinned", "1.4.0+build.27"), (5, "pinned", "1.4.0")):
        flow(service, airflow_events, f"2026-11-23T11:0{index}:00Z",
             claim={"agreementId": "agreement", "contract": {"type": "ODCS", "id": contract_id, "version": version}})
    service.advance()
    matches = [item["claimStatus"] for item in service.report()["rows"][0]["observations"]]
    assert matches == ["matched", "mismatch", "mismatch", "matched", "mismatch"]


def test_version_lag_is_provider_scoped_and_effective_with_no_observations(service):
    ref = {"type": "ODCS", "id": "billing", "version": "legacy"}
    declare(service, contractRefs=[ref])
    service.register("register_endpoint", endpoint("store://other", partyId="other-team"))
    other = {"providerId": "store://other", **ref, "effectiveAt": START}
    submit(service, "supersede_contract_version", other, "unrelated")
    service.advance()
    assert service.report()["rows"][0]["findings"] == ["unverified_agreement"]
    pending = {"providerId": PROVIDER, **ref, "effectiveAt": "2026-11-23T11:30:00Z"}
    forbidden = service.request("POST", REGISTRY, "consumer", json=command("supersede_contract_version", pending))
    assert forbidden.status_code == 403
    marked = submit(service, "supersede_contract_version", pending)
    service.advance()
    assert service.report(reportEnd="2026-11-23T11:29:59Z")["rows"][0]["primary"] == "unverified_agreement"
    row = service.report()["rows"][0]
    assert row["findings"] == ["version_lag", "unverified_agreement"]
    assert row["findingDetails"][0]["supersededContracts"][0]["receiptId"] == marked["receiptId"]


def test_concurrent_exact_prefix_activations_reserve_one_nonoverlapping_interval(service):
    submit(service, "propose_agreement", proposal("exact"))
    submit(service, "propose_agreement", proposal("prefix", names=("crm.public.*",)))

    def activate(agreement_id):
        payload = command("activate_agreement", transition(agreement_id))
        return service.request("POST", REGISTRY, "provider", json=payload)

    with ThreadPoolExecutor(max_workers=2) as workers:
        answers = list(workers.map(activate, ["exact", "prefix"]))
    assert sorted(item.status_code for item in answers) == [201, 409]
    winner = next(item for item in answers if item.status_code == 201).json()
    conflict = next(item for item in answers if item.status_code == 409).json()
    assert conflict["code"] == "agreement_overlap"
    assert conflict["conflictingAgreementId"] == winner["resourceId"]
    with psycopg.connect(service.dsn) as connection:
        assert connection.execute("SELECT position FROM ledger_head").fetchone() == (winner["checkpoint"],)


def test_adjacent_intervals_succeed_and_unmatched_prefixes_are_separate(service):
    boundary = "2026-11-23T11:00:00Z"
    declare(service, "earlier", validTo=boundary)
    declare(service, "later", at=boundary, names=("crm.public.*",))
    service.advance()
    report = service.report()
    assert report["rows"] == []
    assert report["coverage"]["edges"]["total"] == 0
    assert report["unmatchedSelectors"][0]["agreementId"] == "later"
    assert report["unmatchedSelectors"][0]["selector"]["name"] == "crm.public.*"


def test_concurrent_amendments_with_disjoint_successors_reject_stale_predecessor(service):
    declare(service)
    submit(service, "propose_agreement", proposal(revision_id="v2", names=("crm.first",)))
    submit(service, "propose_agreement", proposal(revision_id="v3", names=("crm.second",)))

    def amend(revision_id):
        payload = command("amend_agreement", transition(revision_id=revision_id, at=END, expectedPredecessorRevisionId="v1"))
        return service.request("POST", REGISTRY, "provider", json=payload)

    with ThreadPoolExecutor(max_workers=2) as workers:
        answers = list(workers.map(amend, ["v2", "v3"]))
    assert sorted(item.status_code for item in answers) == [201, 409]
    assert next(item for item in answers if item.status_code == 409).json()["code"] == "stale_predecessor"
    service.advance()
    revisions = service.request("GET", "/api/v1/agreements/agreement").json()["revisions"]
    assert sum(item["status"] == "active" for item in revisions) == 1
    assert sum(item["status"] == "superseded" for item in revisions) == 1


def test_finding_revision_reused_for_unrelated_writes_and_superseded_for_new_evidence(service, airflow_events):
    updates, _ = flow(service, airflow_events, "2026-11-23T11:00:00Z")
    service.advance()
    first = issue(service)
    initial = get_report(service, first)["rows"][0]["findingDetails"][0]["id"]
    service.register("register_endpoint", endpoint("store://unrelated"))
    service.advance()
    unrelated = issue(service)
    assert unrelated != first
    assert get_report(service, unrelated)["rows"][0]["findingDetails"][0]["id"] == initial
    filtered = get_report(service, unrelated, finding="governed_flow")
    assert filtered["rows"] == []
    assert filtered["coverage"]["edges"]["total"] == 1

    other, _ = flow(service, airflow_events, "2026-11-23T11:05:00Z")
    service.advance()
    second = issue(service)
    revised = get_report(service, second)["rows"][0]["findingDetails"][0]["id"]
    assert revised != initial
    assert [(item["id"], item.get("supersedesId")) for item in history(service, revised)] == [(initial, None), (revised, initial)]

    for run in (updates, other):
        contradictory = {**run[1], "eventType": "ABORT"}
        assert service.ingest(contradictory).status_code == 201
    service.advance()
    gone = issue(service)
    assert get_report(service, gone)["rows"] == []
    assert history(service, initial)[-1]["status"] == "withdrawn"
    assert get_report(service, first)["rows"][0]["findingDetails"][0]["id"] == initial


def test_concurrent_issuance_at_same_checkpoint_returns_one_report(service, airflow_events):
    flow(service, airflow_events, "2026-11-23T11:00:00Z")
    service.advance()

    def issue_once(_):
        return service.request("POST", ISSUE, "issuer", json={"reportEnd": END})

    with ThreadPoolExecutor(max_workers=6) as workers:
        responses = list(workers.map(issue_once, range(6)))
    assert sorted(result.status_code for result in responses) == [200] * 5 + [201]
    assert len({result.json()["reportId"] for result in responses}) == 1
    with psycopg.connect(service.dsn) as connection:
        assert connection.execute("SELECT count(*) FROM finding_revision").fetchone() == (1,)


def test_recent_activity_outside_explicit_movement_window_keeps_declaration_without_primary(service, airflow_events):
    declare(service, cadenceSeconds=3600, cadenceTolerance=0)
    flow(service, airflow_events, "2026-11-23T11:30:00Z")
    service.advance()
    row = service.report(lookbackSeconds=10)["rows"][0]
    assert row["activeRevisionId"] == "v1"
    assert row["primary"] is None
    assert row["observations"] == []
    assert row["activityOutsideWindow"][0]["authority"] == "covered"


def test_unrelated_party_cannot_change_an_existing_agreement_or_reuse_a_command(service):
    document = command("propose_agreement", proposal())
    original = service.request("POST", REGISTRY, "consumer", json=document)
    assert original.status_code == 201
    assert service.request("POST", REGISTRY, "unrelated", json=document).status_code == 403
    assert service.request("POST", REGISTRY, "operator", json=document).status_code == 403
    document["data"]["purpose"] = "another purpose"
    assert service.request("POST", REGISTRY, "consumer", json=document).json()["code"] == "command_conflict"


@pytest.mark.parametrize("overrides", [
    {"selectors": [{"namespace": NAMESPACE, "name": "crm.*.part"}]},
    {"validTo": "2026-11-23T09:59:59Z"},
    {"contractRefs": [{"type": "ODCS", "id": "customer", "versionRange": {"min": "2.0.0", "max": "1.0.0"}}]},
    {"contractRefs": [{"type": "ODCS", "id": "customer", "versionRange": {"min": "invalid", "max": "2.0.0"}}]},
])
def test_invalid_proposal_does_not_add_a_timeline_entry(service, overrides):
    response = service.request("POST", REGISTRY, "provider", json=command("propose_agreement", proposal(**overrides)))
    assert response.status_code == 422
    service.advance()
    assert service.request("GET", "/api/v1/agreements/agreement").status_code == 404
