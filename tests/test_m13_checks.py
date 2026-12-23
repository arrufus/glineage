"""M13 step 1: checking registry commands without recording them.

A check runs the registry's own code in a transaction that is rolled back, so each command gets the outcome sending
it would get. Each accepted command shows what it would change: the edges it concerns, each with its findings in the
newest issued report that holds it.
"""

from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest
import yaml

from conftest import OPENAPI_PATH
from glineage import checks
from glineage.cli_onboarding import build, command_id
from test_api_and_conformance import _component_validator
from test_m1_service import REGISTRY, Harness, authentication, endpoint, mapping, register_source
from test_m2_service import CONSUMER, CUSTOMER, NAMESPACE, PROVIDER, START, command, flow, issue, proposal, transition


pytestmark = pytest.mark.integration
CHECKS = "/api/v1/registry/checks"
_CONTRACT = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
_REQUEST = _component_validator(_CONTRACT, "RegistryCheck")
_RESULT = _component_validator(_CONTRACT, "RegistryCheckResult")
_ERROR = _component_validator(_CONTRACT, "Error")
# The tables a registry command writes, and the ledger it appends to.
TABLES = ("ledger_head", "ledger_entry", "receipt", "raw_submission", "registry_command", "registry_endpoint",
          "registry_source", "registry_mapping", "endpoint_alias", "coverage_scope", "coverage_scope_end",
          "agreement_revision_state", "contract_supersession", "contract_document", "imported_document")
# Effects show what graph:read reads, so the stewards here hold it. CI's principals, with writes alone, don't.
PRINCIPALS = {
    "operator": {"permissions": ["registry:write", "diagnostics:read", "graph:read"]},
    "provider": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
    "consumer": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["billing-team"]},
    "unrelated": {"permissions": ["agreement:write"], "partyIds": ["other-team"]},
    "classifier": {"permissions": ["classification:write", "graph:read"]},
    "issuer": {"permissions": ["report:issue"]},
    "ci": {"permissions": ["registry:write", "agreement:write"], "partyIds": ["billing-team"]},
    "mapper": {"permissions": ["registry:write", "graph:read"]},
}


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
        harness.register("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team"))
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
        harness.register("register_mapping", mapping("job", "glineage-m0-airflow", "glineage_m0.read_customers", CONSUMER))
        register_source(harness)
        harness.advance()
        yield harness


def state(service):
    with psycopg.connect(service.dsn) as connection:
        return {table: connection.execute(f"SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), ''))"
                                          f" FROM {table} t").fetchone() for table in TABLES}


def check(service, commands, actor="operator", expected=200, valid=True, **body):
    """Check commands. A request that is not valid, on purpose, is checked against the interface only in its result."""
    request = {"commands": commands, **body}
    if valid:
        _REQUEST.validate(request)
    response = service.request("POST", CHECKS, actor, json=request)
    assert response.status_code == expected, response.text
    (_RESULT if expected == 200 else _ERROR).validate(response.json())
    return response.json()


def item(kind, data, **extra):
    return {"kind": kind, "data": data, **extra}


def send(service, document, actor="operator"):
    return service.request("POST", REGISTRY, actor, json=document)


def outcome(service, kind, data, actor="operator", **extra):
    before = state(service)
    result = check(service, [item(kind, data, **extra)], actor)
    assert state(service) == before
    return result["outcomes"][0]


def same_as_sending(service, kind, data, actor="operator"):
    """Check a command, then send the document the check returned, and compare what each gave."""
    checked = outcome(service, kind, data, actor)
    response = send(service, checked["command"], actor)
    if checked["outcome"] == "accepted":
        assert response.status_code == 201, response.text
    elif checked["outcome"] == "already_recorded":
        assert response.status_code == 200 and response.json() == checked["receipt"]
    else:
        refusal = checked["refusal"]
        assert (response.status_code, response.json()) == (refusal["status"], {k: v for k, v in refusal.items() if k != "status"})
    return checked


# Outcomes


def test_a_check_gives_each_command_the_outcome_sending_it_gives_and_records_nothing(service):
    other = "store://ledger"
    cases = [
        ("operator", "register_endpoint", endpoint(other), "accepted", None),
        ("operator", "register_endpoint", endpoint(other, "application"), "refused", "endpoint_conflict"),
        ("operator", "register_mapping", mapping("dataset", NAMESPACE, "ledger.*", "store://missing"), "refused",
         "unknown_endpoint"),
        ("operator", "register_mapping", mapping("dataset", NAMESPACE, "ledger.*", other), "accepted", None),
        ("operator", "set_alias", {"fromEndpointId": PROVIDER, "toEndpointId": PROVIDER}, "refused", "alias_cycle"),
        ("operator", "register_source", {"sourceId": "other-source", "environment": "production", "jobScopes": [],
                                         "jobEndpointIds": ["app://missing"]}, "refused", "unknown_endpoint"),
        ("operator", "close_scope", {"scopeId": "missing", "effectiveTo": START}, "refused", "scope_not_found"),
        ("operator", "register_scope", {"scopeId": "share", "sourceId": "missing", "endpointId": PROVIDER,
                                        "direction": "outbound", "dataset": {"namespace": NAMESPACE, "name": CUSTOMER},
                                        "allCounterparties": True, "effectiveFrom": START}, "refused", "unknown_source"),
        ("operator", "unknown_kind", {}, "refused", "unsupported_command"),
        ("operator", "register_endpoint", {"endpointId": other}, "refused", "invalid_request"),
        ("operator", "propose_agreement", proposal(), "refused", "forbidden"),
        ("unrelated", "propose_agreement", proposal(), "refused", "agreement_party_forbidden"),
        ("consumer", "propose_agreement", proposal(providerId="store://missing"), "refused", "unknown_endpoint"),
        ("consumer", "propose_agreement", proposal(), "accepted", None),
        ("consumer", "activate_agreement", transition(), "refused", "agreement_party_forbidden"),
        ("provider", "activate_agreement", transition(at="2026-11-24T00:00:00Z"), "refused", "future_effective_time"),
        ("provider", "suspend_agreement", transition(), "refused", "agreement_not_activated"),
        ("provider", "activate_agreement", transition(), "accepted", None),
        # Repeating a command rebuilds its ID, and replays. Changed data reaches the registry's refusal.
        ("provider", "activate_agreement", transition(), "already_recorded", None),
        ("provider", "activate_agreement", transition(at="2026-11-23T10:30:00Z"), "refused", "agreement_already_activated"),
        ("consumer", "propose_agreement", proposal(revision_id="v2"), "accepted", None),
        ("provider", "amend_agreement", transition(revision_id="v2", expectedPredecessorRevisionId="v0"), "refused",
         "stale_predecessor"),
        ("provider", "propose_agreement", proposal("overlap", "v1", providerId=PROVIDER), "accepted", None),
        ("provider", "activate_agreement", transition("overlap"), "refused", "agreement_overlap"),
        ("provider", "terminate_agreement", transition(at="2026-11-23T11:00:00Z"), "accepted", None),
        ("provider", "terminate_agreement", transition(at="2026-11-23T11:30:00Z"), "refused", "agreement_already_closed"),
        ("provider", "supersede_contract_version", {"providerId": PROVIDER, "type": "ODCS", "id": "crm-customer",
                                                    "version": "2.0.0"}, "accepted", None),
        ("provider", "supersede_contract_version", {"providerId": PROVIDER, "type": "ODCS", "id": "crm-customer",
                                                    "version": "2.0.0", "effectiveAt": START}, "refused",
         "contract_already_superseded"),
        ("provider", "register_contract", {"providerId": PROVIDER, "type": "UNKNOWN", "id": "c", "version": "1",
                                           "mediaType": "application/yaml", "document": "x"}, "refused",
         "unsupported_contract_type"),
        ("classifier", "set_dataset_classification", {"namespace": NAMESPACE, "name": CUSTOMER, "classification": None,
                                                      "reason": "none set"}, "refused", "classification_override_not_found"),
        ("classifier", "set_classification_scale", {"labels": ["public", "internal"], "reason": "the list"}, "accepted",
         None),
    ]
    for actor, kind, body, expected, code in cases:
        checked = same_as_sending(service, kind, body, actor)
        assert checked["outcome"] == expected, (kind, checked)
        assert checked.get("refusal", {}).get("code") == code, (kind, checked)


def test_an_overlap_names_the_agreement_it_overlaps(service):
    for actor, kind, body in (("consumer", "propose_agreement", proposal()), ("provider", "activate_agreement", transition()),
                              ("provider", "propose_agreement", proposal("overlap"))):
        assert send(service, command(kind, body), actor).status_code == 201
    refusal = outcome(service, "activate_agreement", transition("overlap"), "provider")["refusal"]
    assert refusal == {"status": 409, "code": "agreement_overlap", "message": refusal["message"],
                       "conflictingAgreementId": "agreement", "conflictingRevisionId": "v1"}


def test_commands_are_checked_in_order_as_if_those_before_them_were_accepted(service):
    target = "store://ledger"
    group = [item("register_endpoint", endpoint(target)),
             item("register_mapping", mapping("dataset", NAMESPACE, "ledger.*", target)),
             item("set_alias", {"fromEndpointId": "urn:glineage:unregistered:x", "toEndpointId": target})]
    alone = check(service, group[1:2])["outcomes"]
    assert [entry["outcome"] for entry in alone] == ["refused"]
    before = state(service)
    result = check(service, group)
    assert state(service) == before
    assert [entry["outcome"] for entry in result["outcomes"]] == ["accepted", "accepted", "refused"]
    assert result["outcomes"][2]["refusal"]["code"] == "unknown_endpoint"

    # The first refusal ends the check: later commands are not checked, as the CLI stops at its first refusal.
    result = check(service, [group[1], group[0], group[0]])
    assert [entry["outcome"] for entry in result["outcomes"]] == ["refused", "not_checked", "not_checked"]
    assert "refusal" not in result["outcomes"][1]
    assert result["outcomes"][1]["command"] == build("register_endpoint", endpoint(target))

    # A refusal in preparation, before the registry runs, ends it in the same way.
    result = check(service, [group[0], item("register_endpoint", {"endpointId": target}), group[1]])
    assert [entry["outcome"] for entry in result["outcomes"]] == ["accepted", "refused", "not_checked"]
    assert result["outcomes"][1]["refusal"]["path"] == "/data/endpointType"
    with psycopg.connect(service.dsn) as connection:
        head = connection.execute("SELECT position FROM ledger_head").fetchone()[0]
    assert result["ledgerHead"] == head and isinstance(result["checkpoint"], int)


def test_a_command_already_recorded_repeats_its_receipt_and_a_conflicting_one_is_refused(service):
    document = build("register_endpoint", endpoint("store://ledger"))
    receipt = send(service, document).json()
    checked = outcome(service, "register_endpoint", endpoint("store://ledger"))
    assert checked == {"command": document, "outcome": "already_recorded", "receipt": receipt}
    conflicting = {**document, "data": endpoint("store://ledger", "application")}
    result = check(service, [conflicting])["outcomes"][0]
    assert result["refusal"]["code"] == "command_conflict"


def test_each_command_needs_the_permission_sending_it_needs(service):
    result = check(service, [item("propose_agreement", proposal()), item("register_endpoint", endpoint("store://x"))],
                   "consumer")
    assert [entry["outcome"] for entry in result["outcomes"]] == ["accepted", "refused"]
    assert result["outcomes"][1]["refusal"] == {"status": 403, "code": "forbidden",
                                                "message": "The principal lacks the required command permission"}
    for actor in ("reader", "producer"):
        assert check(service, [item("register_endpoint", endpoint("store://x"))], actor, 403)["code"] == "forbidden"
    # Since M15 an issuer registers schedules, so it may check commands, and a command it may not send is refused.
    refused = check(service, [item("register_endpoint", endpoint("store://x"))], "issuer")["outcomes"][0]
    assert (refused["outcome"], refused["refusal"]["code"]) == ("refused", "forbidden")
    response = service.client.post(CHECKS, json={"commands": [item("register_endpoint", endpoint("store://x"))]})
    assert response.status_code == 401


@pytest.mark.parametrize(("body", "path"), [
    ({"commands": []}, "/commands"),
    ({"commands": [item("register_endpoint", {})] * 51}, "/commands"),
    ({"commands": ["register_endpoint"]}, "/commands/0"),
    ({"commands": [{"data": {}}]}, "/commands/0/kind"),
    ({"commands": [item("register_endpoint", [])]}, "/commands/0/data"),
    ({"commands": [item("register_endpoint", {}, basis=True)]}, "/commands/0/basis"),
    ({"commands": [item("register_endpoint", {}, extra=1)]}, "/commands/0/extra"),
    ({"commands": [item("register_endpoint", {})], "other": 1}, "/other"),
    ({"commands": [item("register_endpoint", {})], "reportId": "not-a-report"}, "/reportId"),
])
def test_a_malformed_check_is_refused_whole(service, body, path):
    response = service.request("POST", CHECKS, "operator", json=body)
    assert response.status_code == 422, response.text
    assert response.json()["path"] == path


def test_a_report_the_write_names_must_exist(service):
    body = check(service, [item("register_endpoint", endpoint("store://x"))], expected=404,
                 reportId=str(uuid4()))
    assert body["code"] == "report_not_found"


def test_a_file_s_command_is_checked_as_sending_it_is(service):
    """A document with a command ID is checked as it stands, so a folder of command files checks as it sends."""
    document = command("register_endpoint", endpoint("store://ledger"))
    checked = check(service, [document])["outcomes"][0]
    assert checked["command"] == document and checked["outcome"] == "accepted"
    for broken, code, path in (({**document, "version": 2}, "invalid_request", "/version"),
                               ({**document, "basis": 1}, "invalid_request", "/basis")):
        refusal = check(service, [broken], valid=False)["outcomes"][0]["refusal"]
        sent = send(service, broken).json()
        assert (refusal["code"], refusal["path"]) == (code, path) == (sent["code"], sent["path"])


def test_each_command_keeps_the_size_sending_allows(empty_schema):
    harness = Harness(empty_schema, max_event_bytes=1024)
    with TestClient(harness.app) as client:
        harness.client = client

        def rule(namespace):
            return item("register_mapping", mapping("dataset", namespace, "*", "store://small"))

        result = check(harness, [item("register_endpoint", endpoint("store://small")), rule("n" * 1100)])
        assert [entry["outcome"] for entry in result["outcomes"]] == ["accepted", "refused"]
        refusal = result["outcomes"][1]["refusal"]
        sent = send(harness, result["outcomes"][1]["command"])
        assert (refusal["status"], refusal["code"]) == (sent.status_code, sent.json()["code"]) == (413, "payload_too_large")
        # The check's own body may hold several commands of nearly that size.
        commands = [item("register_endpoint", endpoint("store://small")), *(rule(f"{n}" * 780) for n in range(6))]
        outcomes = check(harness, commands)["outcomes"]
        assert {entry["outcome"] for entry in outcomes} == {"accepted"}, outcomes


# Command IDs


def test_built_commands_carry_the_ids_the_cli_gives_them(service):
    data = proposal(cadenceSeconds=3600, cadenceTolerance=0.1,
                    volumeLimits={"unit": "rows", "basis": "delivery", "min": 1, "max": 10})
    first = check(service, [item("propose_agreement", data)], "consumer")["outcomes"][0]
    assert first["outcome"] == "accepted", first
    assert first["command"] == build("propose_agreement", data)
    assert first["command"]["commandId"] == command_id("propose_agreement", data)
    with_basis = check(service, [item("register_endpoint", endpoint("store://x"), basis=17)])["outcomes"][0]
    assert with_basis["command"]["commandId"] == command_id("register_endpoint", endpoint("store://x"), 17)
    timed = check(service, [item("register_endpoint", endpoint("store://x"), basis="2026-12-21T10:00:00Z")])
    assert timed["outcomes"][0]["command"]["commandId"] == command_id("register_endpoint", endpoint("store://x"),
                                                                      "2026-12-21T10:00:00Z")

    # Sending what the check returned records it. The CLI's flag form of the same write then replays to its receipt.
    receipt = send(service, first["command"], "consumer").json()
    replay = send(service, build("propose_agreement", data), "consumer")
    assert replay.status_code == 200 and replay.json() == receipt


# Effects


EDGE = {"providerId": PROVIDER, "consumerId": CONSUMER, "dataset": {"namespace": NAMESPACE, "name": CUSTOMER},
        "providerEnvironment": "production", "consumerEnvironment": "production"}


def observed(service, airflow_events, dataset=CUSTOMER, at="2026-11-23T10:30:00Z"):
    flow(service, airflow_events, at, dataset)
    service.advance()


def effect(service, kind, data, actor="operator", **body):
    result = check(service, [item(kind, data)], actor, **body)["outcomes"][0]
    assert result["outcome"] == "accepted", result
    return result["effect"]


def test_an_agreement_command_shows_the_edges_it_concerns_with_their_current_findings(service, airflow_events):
    observed(service, airflow_events)
    observed(service, airflow_events, "crm.public.orders")
    unreported = effect(service, "propose_agreement", proposal(), "consumer")
    assert unreported == {"revision": {"agreementId": "agreement", "revisionId": "v1", "status": "proposed"},
                          "closes": [], "edges": [{"edge": EDGE, "report": None}], "edgeCount": 1}

    report = issue(service)
    proposed = effect(service, "propose_agreement", proposal(), "consumer")
    [edge] = proposed["edges"]
    assert edge["edge"] == EDGE and edge["report"]["reportId"] == report["reportId"]
    assert edge["report"]["reportEnd"] == "2026-11-23T12:00:00Z" and edge["report"]["issuedAt"]
    assert (edge["primary"], edge["findings"], edge["activeAgreement"]) == ("undeclared_flow", ["undeclared_flow"], None)
    wide = effect(service, "propose_agreement", proposal(names=("crm.public.*",)), "consumer")
    assert [item["edge"]["dataset"]["name"] for item in wide["edges"]] == ["crm.public.customer", "crm.public.orders"]
    assert effect(service, "propose_agreement", proposal(names=("crm.audit.*",)), "consumer")["edges"] == []

    assert send(service, build("propose_agreement", proposal()), "consumer").status_code == 201
    activated = effect(service, "activate_agreement", transition(), "provider")
    assert activated["revision"] == {"agreementId": "agreement", "revisionId": "v1", "status": "active",
                                     "effectiveFrom": START}
    # The findings are the report's, issued before the proposal: an issued report is a fixed record.
    assert activated["closes"] == [] and activated["edges"][0]["findings"] == ["undeclared_flow"]
    assert "pendingProposals" not in activated["edges"][0]
    assert send(service, build("activate_agreement", transition()), "provider").status_code == 201

    # A command closes revisions: an amendment supersedes its predecessor, and a suspension closes its own revision.
    assert send(service, build("propose_agreement", proposal(revision_id="v2")), "consumer").status_code == 201
    amended = effect(service, "amend_agreement", transition(revision_id="v2", at="2026-11-23T11:00:00Z",
                                                            expectedPredecessorRevisionId="v1"), "provider")
    assert amended["revision"]["status"] == "active"
    assert amended["closes"] == [{"agreementId": "agreement", "revisionId": "v1", "status": "superseded",
                                  "effectiveAt": "2026-11-23T11:00:00Z"}]
    suspended = effect(service, "suspend_agreement", transition(at="2026-11-23T11:30:00Z"), "provider")
    assert suspended["revision"]["status"] == "suspended"
    assert suspended["closes"] == [{"agreementId": "agreement", "revisionId": "v1", "status": "suspended",
                                    "effectiveAt": "2026-11-23T11:30:00Z"}]


@pytest.mark.parametrize("names,found", [
    ((CUSTOMER,), [CUSTOMER]),
    ((CUSTOMER, "crm.public.missing"), [CUSTOMER]),
    ((CUSTOMER, "crm.public.ord*"), [CUSTOMER, "crm.public.orders"]),
])
def test_an_exact_selector_s_edges_are_looked_up_and_match_what_a_scan_finds(service, airflow_events, monkeypatch,
                                                                             names, found):
    observed(service, airflow_events)
    observed(service, airflow_events, "crm.public.orders")
    # The provider's runs resolve through an alias, so the lookup tries every endpoint that resolves to the provider.
    service.register("register_endpoint", endpoint("store://warehouse", partyId="crm-team"))
    service.register("set_alias", {"fromEndpointId": PROVIDER, "toEndpointId": "store://warehouse"})
    service.advance()
    data = proposal(names=names, providerId="store://warehouse")
    looked_up = effect(service, "propose_agreement", data, "consumer")
    assert [entry["edge"]["dataset"]["name"] for entry in looked_up["edges"]] == found
    assert {entry["edge"]["providerId"] for entry in looked_up["edges"]} == {"store://warehouse"}
    # Past the lookup's limit, the observations are scanned instead, with the same result.
    monkeypatch.setattr(checks, "MAX_PROBED", 0)
    assert effect(service, "propose_agreement", data, "consumer") == looked_up


def test_a_command_s_effect_follows_the_commands_checked_before_it(service, airflow_events):
    observed(service, airflow_events)
    result = check(service, [item("propose_agreement", proposal()), item("activate_agreement", transition())], "provider")
    assert [entry["effect"]["revision"]["status"] for entry in result["outcomes"]] == ["proposed", "active"]


def test_findings_come_from_the_newest_report_or_the_one_the_write_started_from(service, airflow_events):
    observed(service, airflow_events)
    earlier = issue(service, reportEnd="2026-11-23T11:00:00Z")
    service.time += timedelta(minutes=5)
    later = issue(service)
    [newest] = effect(service, "propose_agreement", proposal(), "consumer")["edges"]
    assert newest["report"]["reportId"] == later["reportId"]
    [named] = effect(service, "propose_agreement", proposal(), "consumer", reportId=earlier["reportId"])["edges"]
    assert named["report"] == {"reportId": earlier["reportId"], "reportEnd": "2026-11-23T11:00:00Z",
                               "issuedAt": "2026-11-23T12:00:00Z"}
    # A report from another environment holds none of these edges.
    staging = issue(service, environment="staging")
    [fallback] = effect(service, "propose_agreement", proposal(), "consumer", reportId=staging["reportId"])["edges"]
    assert fallback["report"]["reportId"] == later["reportId"]


def test_a_supersession_names_the_revisions_that_pin_the_version(service):
    pinned = [{"type": "ODCS", "id": "crm-customer", "version": "2.1.0"}]
    for agreement_id, references in (("active", pinned), ("proposed", pinned), ("ranged", [
            {"type": "ODCS", "id": "crm-customer", "versionRange": {"min": "2.0.0", "max": "3.0.0"}}]),
            ("other", [{"type": "ODCS", "id": "crm-customer", "version": "2.0.0"}])):
        data = proposal(agreement_id, names=(f"crm.{agreement_id}",), contractRefs=references)
        assert send(service, command("propose_agreement", data), "provider").status_code == 201
    assert send(service, command("activate_agreement", transition("active")), "provider").status_code == 201
    supersession = {"providerId": PROVIDER, "type": "ODCS", "id": "crm-customer", "version": "2.1.0"}
    assert effect(service, "supersede_contract_version", supersession, "provider") == {"pinnedBy": [
        {"agreementId": "active", "revisionId": "v1", "status": "active"},
        {"agreementId": "proposed", "revisionId": "v1", "status": "proposed"},
    ]}


def test_a_classification_override_shows_the_dataset_before_and_after(service, airflow_events):
    observed(service, airflow_events)
    scale = command("set_classification_scale", {"labels": ["public", "internal", "confidential"], "reason": "policy"})
    assert send(service, scale, "classifier").status_code == 201
    service.advance()
    report = issue(service)
    override = {"namespace": NAMESPACE, "name": CUSTOMER, "classification": "confidential", "reason": "customer data"}
    result = effect(service, "set_dataset_classification", override, "classifier")
    assert result["dataset"] == {"namespace": NAMESPACE, "name": CUSTOMER}
    assert result["override"] == {"before": None, "after": "confidential"}
    [edge] = result["edges"]
    assert edge["edge"] == EDGE and edge["report"]["reportId"] == report["reportId"]
    assert edge["classification"] == {"before": {"rank": 0, "source": "none"},
                                      "after": {"label": "confidential", "rank": 3, "onList": True, "source": "override"}}
    assert send(service, build("set_dataset_classification", override), "classifier").status_code == 201
    service.advance()
    cleared = effect(service, "set_dataset_classification", {**override, "classification": None, "reason": "wrong"},
                     "classifier")
    assert cleared["override"] == {"before": "confidential", "after": None}
    assert cleared["edges"][0]["classification"]["after"] == {"rank": 0, "source": "none"}


def test_discovery_commands_show_the_unregistered_endpoints_they_resolve(service, airflow_events):
    observed(service, airflow_events, "ledger.entries")
    response = service.request("GET", "/api/v1/discovery/endpoints")
    [group] = [group for group in response.json()["groups"] if group["namespace"] == NAMESPACE]
    [member] = group["members"]
    commands = [item(entry["kind"], {**entry["data"], "partyId": "test-team"} if entry["kind"] == "register_endpoint"
                     else entry["data"], basis=response.json()["checkpoint"]) for entry in group["commands"]]
    target = group["endpoint"]["endpointId"]
    before = state(service)
    outcomes = check(service, commands)["outcomes"]
    assert state(service) == before
    assert [entry["outcome"] for entry in outcomes] == ["accepted"] * 3
    edge = {"providerId": member["endpointId"], "consumerId": CONSUMER,
            "dataset": {"namespace": NAMESPACE, "name": "ledger.entries"},
            "providerEnvironment": "production", "consumerEnvironment": "production"}
    assert "effect" not in outcomes[0]
    assert outcomes[1]["effect"] == {
        "endpoints": [{"endpointId": member["endpointId"], "change": "mapped", "toEndpointId": target}],
        "endpointCount": 1, "edges": [{"edge": edge, "report": None}], "edgeCount": 1}
    assert outcomes[2]["effect"] == {
        "endpoints": [{"endpointId": member["endpointId"], "change": "relinked", "toEndpointId": target}],
        "edges": [{"edge": edge, "report": None}], "edgeCount": 1}
    assert [entry["command"]["commandId"] for entry in outcomes] == [
        command_id(entry["kind"], entry["data"], response.json()["checkpoint"]) for entry in commands]


def test_a_source_registration_shows_the_refused_jobs_it_admits(service, airflow_events):
    register_source(service, jobScopes=[])
    refused = service.ingest(airflow_events[0])
    assert refused.status_code == 403 and refused.json()["code"] == "job_out_of_scope"
    job = {"namespace": "glineage-m0-airflow", "name": "glineage_m0.read_customers", "refused": 1,
           "firstRefusedAt": "2026-11-23T12:00:00Z", "lastRefusedAt": "2026-11-23T12:00:00Z"}
    registration = {"sourceId": "airflow-fixture", "environment": "production", "jobScopes": [
        {"namespace": "glineage-m0-airflow", "name": "glineage_m0.*"}]}
    assert effect(service, "register_source", registration) == {"admits": [job], "admitCount": 1}
    # A job its endpoint admits is admitted too, through the rule that names the endpoint.
    through_endpoint = {**registration, "jobScopes": [], "jobEndpointIds": [CONSUMER]}
    assert effect(service, "register_source", through_endpoint)["admits"] == [job]
    # Once a registration admits the job, the next one that keeps admitting it admits nothing new.
    assert send(service, build("register_source", registration, "t1")).status_code == 201
    assert effect(service, "register_source", registration) == {"admits": [], "admitCount": 0}


def test_commands_whose_effect_the_registry_alone_shows_carry_none(service):
    for kind, data in (("register_endpoint", endpoint("store://ledger")),
                       ("register_scope", {"scopeId": "share", "sourceId": "airflow-fixture", "endpointId": PROVIDER,
                                           "direction": "outbound", "dataset": {"namespace": NAMESPACE, "name": CUSTOMER},
                                           "allCounterparties": True, "effectiveFrom": START})):
        assert "effect" not in check(service, [item(kind, data)])["outcomes"][0]


def test_commands_that_carry_documents_check_as_they_send(empty_schema):
    """A contract registration and an import are prepared as sending prepares them, so a CI folder checks whole."""
    import json
    from test_m8_schema_checks import CUSTOMER_ID, OBSERVED, register
    from test_m12_imports import DUAS, text
    from test_m7_registration import registration

    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
        harness.register("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team"))
        harness.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
        register(harness, "2.2.0", CUSTOMER_ID)
        contract = registration(json.dumps({"format": "glineage-test-contract/1", "id": "crm-customer", "version": "2.3.0",
                                            "datasets": [{"name": "customers", "openLineage": OBSERVED,
                                                          "properties": [CUSTOMER_ID]}]}, indent=2) + "\n",
                                version="2.3.0")
        usage = {"format": "DUAS", "consumerId": CONSUMER, "mediaType": "application/json", "document": text(DUAS)}
        for kind, data, actor in (("register_contract", contract, "provider"), ("import_agreements", usage, "consumer")):
            checked = same_as_sending(harness, kind, data, actor)
            assert checked["outcome"] == "accepted", checked
            assert outcome(harness, kind, data, actor)["outcome"] == "already_recorded"
        mismatch = {**contract, "version": "2.4.0", "digest": "sha256:" + "0" * 64}
        refusal = same_as_sending(harness, "register_contract", mismatch, "provider")["refusal"]
        assert refusal["code"] == "digest_mismatch"


def test_effects_need_the_grants_that_read_them(service, airflow_events):
    """A check's outcomes need only the write grants. Its effects show what graph:read reads, and a source's refused
    jobs, which diagnostics:read reads."""
    observed(service, airflow_events)
    for actor, expected in (("ci", False), ("consumer", True)):
        entry = check(service, [item("propose_agreement", proposal())], actor)["outcomes"][0]
        assert entry["outcome"] == "accepted" and ("effect" in entry) is expected
    rule = mapping("dataset", NAMESPACE, "crm.public.*", PROVIDER)
    registration = {"sourceId": "airflow-fixture", "environment": "production", "jobScopes": []}
    for actor, kind, data, expected in (("mapper", "register_mapping", rule, True),
                                        ("mapper", "register_source", registration, False),
                                        ("operator", "register_source", registration, True)):
        entry = check(service, [item(kind, data)], actor)["outcomes"][0]
        assert entry["outcome"] == "accepted" and ("effect" in entry) is expected, (actor, kind)
