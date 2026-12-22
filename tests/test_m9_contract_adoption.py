"""M9 step 5: the contract adoption view, at a time and over a period, and its agreement with version lag."""

import json

from fastapi.testclient import TestClient
import pytest

from glineage import cli
from test_api_and_conformance import _component_validator
from test_m1_service import Harness, authentication, endpoint
from test_m2_service import CUSTOMER, NAMESPACE, PROVIDER, flow, proposal, submit, transition
from test_m7_projection import _configure
from test_m7_registration import post, registration


pytestmark = pytest.mark.integration
BILLING, MARKETING, FINANCE = "app://billing", "app://marketing", "app://finance"
WAREHOUSE = "store://crm-warehouse"
ADOPTION = "/api/v1/contracts/adoption"
PRINCIPALS = {"provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]}}


def at(clock):
    return f"2026-11-23T{clock}:00Z"


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        _configure(harness)
        for consumer, party in ((MARKETING, "marketing-team"), (FINANCE, "finance-team")):
            harness.register("register_endpoint", endpoint(consumer, "application", partyId=party))
        harness.register("register_endpoint", endpoint(WAREHOUSE, partyId="crm-team"))
        harness.advance()
        yield harness


def register(service, version):
    document = json.dumps({"format": "glineage-test-contract/1", "id": "crm-customer", "version": version, "datasets": [
        {"name": "customers", "properties": [{"name": "customer_id"}]}]}) + "\n"
    response = post(service, registration(document, version=version), actor="provider")
    assert response.status_code == 201, response.text
    return response.json()


def pin(version=None, **constraint):
    return {"type": "GLINEAGE-TEST", "id": "crm-customer", **({"version": version} if version else constraint)}


def agree(service, agreement_id, consumer, reference, start="10:00"):
    submit(service, "propose_agreement", proposal(agreement_id, consumerId=consumer, validFrom=at(start), contractRefs=[reference]))
    return submit(service, "activate_agreement", transition(agreement_id, at=at(start)))


def amend(service, agreement_id, revision_id, consumer, reference, when):
    submit(service, "propose_agreement", proposal(agreement_id, revision_id, consumerId=consumer, validFrom=at("10:00"),
                                                  contractRefs=[reference]))
    previous = f"v{int(revision_id[1:]) - 1}"
    submit(service, "amend_agreement", transition(agreement_id, revision_id, at(when), expectedPredecessorRevisionId=previous))


def supersede(service, version, when):
    return submit(service, "supersede_contract_version", {"providerId": PROVIDER, "type": "GLINEAGE-TEST",
                                                          "id": "crm-customer", "version": version, "effectiveAt": at(when)})


def adoption(service, provider=PROVIDER, **params):
    service.advance()
    response = service.request("GET", ADOPTION, params={"providerId": provider, "type": "GLINEAGE-TEST", "id": "crm-customer",
                                                        **params})
    assert response.status_code == 200, response.text
    return response.json()


def lagging_in_report(service, end):
    service.advance()
    response = service.request("POST", "/api/v1/reports/preview", json={"reportEnd": end})
    assert response.status_code == 200, response.text
    report = response.json()
    rows = {row["activeAgreement"]["agreementId"] for row in report["rows"]
            if row["activeAgreement"] and "version_lag" in row["findings"]}
    return rows | {item["agreement"]["agreementId"] for item in report["agreementFindings"] if "version_lag" in item["findings"]}


def summary(view):
    return [(item["consumerId"], item["agreement"]["revisionId"], item["status"], item["versionLag"]) for item in view["consumers"]]


def test_ac20_the_view_lists_the_consumers_left_on_a_superseded_version_and_when_each_changed(service, airflow_events,
                                                                                            openapi_contract):
    register(service, "2.0.0")
    register(service, "2.1.0")
    for agreement_id, consumer in (("billing", BILLING), ("marketing", MARKETING), ("finance", FINANCE)):
        agree(service, agreement_id, consumer, pin("2.0.0"))
    amend(service, "marketing", "v2", MARKETING, pin("2.1.0"), "10:30")
    superseded = supersede(service, "2.0.0", "11:00")
    # Billing's run says which version it reads.
    flow(service, airflow_events, at("11:15"),
         claim={"agreementId": "billing", "contract": pin("2.0.0")})

    view = adoption(service, at=at("12:00"), since=at("09:00"))
    _component_validator(openapi_contract, "ContractAdoption").validate(view)
    assert (view["registeredVersions"], [item["version"] for item in view["supersededVersions"]]) == (["2.1.0", "2.0.0"],
                                                                                                    ["2.0.0"])
    assert summary(view) == [(BILLING, "v1", "superseded", True), (FINANCE, "v1", "superseded", True),
                             (MARKETING, "v2", "current", False)]
    billing = view["consumers"][0]
    assert billing["supersession"] == {"effectiveAt": at("11:00"), "receiptId": superseded["receiptId"]}
    assert billing["movement"] == {"observations": 1, "claimedVersions": ["2.0.0"], "latestEventTime": at("11:15")}
    assert view["consumers"][1]["movement"] == {"observations": 0, "claimedVersions": []}
    assert [(item["at"], item["change"], item.get("consumerId"), item.get("version")) for item in view["changes"]] == [
        (at("10:00"), "started", BILLING, None), (at("10:00"), "started", FINANCE, None),
        (at("10:00"), "started", MARKETING, None), (at("10:30"), "amended", MARKETING, None),
        (at("11:00"), "superseded", None, "2.0.0"),
    ]
    moved = view["changes"][3]
    assert (moved["previous"], moved["pins"]) == ({"revisionId": "v1", "pins": [{"version": "2.0.0"}]}, [{"version": "2.1.0"}])
    assert {item["consumerId"] for item in view["consumers"] if item["versionLag"]} == {BILLING, FINANCE}
    assert lagging_in_report(service, at("12:00")) == {"billing", "finance"}


def test_the_view_and_version_lag_agree_at_every_time_in_a_sequence_of_changes(service):
    register(service, "2.0.0")
    register(service, "2.1.0")
    agree(service, "billing", BILLING, pin("2.0.0"))
    agree(service, "finance", FINANCE, pin("2.0.0"))
    agree(service, "marketing", MARKETING, pin(versionRange={"min": "2.0.0", "max": "2.9.0"}))
    supersede(service, "2.0.0", "11:00")
    amend(service, "finance", "v2", FINANCE, pin("2.1.0"), "11:30")
    supersede(service, "2.1.0", "12:30")
    submit(service, "terminate_agreement", transition("billing", at=at("12:45")))

    expected = {"09:30": set(), "10:15": set(), "11:15": {"billing", "finance"}, "11:45": {"billing"},
                "12:40": {"billing", "finance"}, "13:00": {"finance"}}
    for clock, lagging in expected.items():
        view = adoption(service, at=at(clock))
        assert {item["agreement"]["agreementId"] for item in view["consumers"] if item["versionLag"]} == lagging, clock
        assert lagging_in_report(service, at(clock)) == lagging, clock
    # A range never lags, but names the superseded versions it covers.
    marketing = adoption(service, at=at("13:00"))["consumers"][-1]
    assert (marketing["status"], marketing["registeredVersions"], marketing["supersededVersions"]) == (
        "range", ["2.1.0", "2.0.0"], ["2.0.0", "2.1.0"])


def test_an_unregistered_pin_an_ended_agreement_and_an_unchanged_amendment(service):
    register(service, "2.0.0")
    agree(service, "billing", BILLING, pin("3.0.0"))
    agree(service, "finance", FINANCE, pin("2.0.0"))
    # An amendment that keeps the pin changes nothing a consumer adopted.
    amend(service, "finance", "v2", FINANCE, pin("2.0.0"), "10:30")
    agree(service, "marketing", MARKETING, pin("2.0.0"))
    submit(service, "terminate_agreement", transition("marketing", at=at("11:00")))

    view = adoption(service, at=at("12:00"), since=at("10:00"))
    assert summary(view) == [(BILLING, "v1", "unregistered", False), (FINANCE, "v2", "current", False)]
    # The period starts after 10:00, so the agreements that started then aren't changes in it.
    ended, = view["changes"]
    assert (ended["at"], ended["change"], ended["consumerId"], ended["agreement"]["lapseReason"]) == (
        at("11:00"), "ended", MARKETING, "terminated")
    # A change at the end of the period is in it.
    assert [item["change"] for item in adoption(service, at=at("11:00"), since=at("10:30"))["changes"]] == ["ended"]


def test_the_view_follows_the_provider_through_an_alias(service):
    register(service, "2.0.0")
    agree(service, "billing", BILLING, pin("2.0.0"))
    supersede(service, "2.0.0", "11:00")
    service.register("set_alias", {"fromEndpointId": PROVIDER, "toEndpointId": WAREHOUSE})
    for provider in (PROVIDER, WAREHOUSE):
        view = adoption(service, provider, at=at("12:00"))
        assert view["contract"]["providerId"] == WAREHOUSE
        # The party that can supersede: the canonical provider's, which a page shows the action to.
        assert view["contract"]["providerPartyId"] == "crm-team"
        assert summary(view) == [(BILLING, "v1", "superseded", True)] and view["registeredVersions"] == ["2.0.0"]


@pytest.mark.parametrize("params,path", [({"at": "noon"}, "/at"), ({"since": "2026-11-23"}, "/since"),
                                         ({"at": at("10:00"), "since": at("10:00")}, "/since")])
def test_a_period_that_is_not_one_is_refused(service, params, path):
    response = service.request("GET", ADOPTION, params={"providerId": PROVIDER, "type": "GLINEAGE-TEST",
                                                        "id": "crm-customer", **params})
    assert (response.status_code, response.json()["code"], response.json()["path"]) == (422, "invalid_adoption_period", path)


def test_the_cli_asks_for_the_view_and_prints_it(monkeypatch, capsys, tmp_path, service):
    register(service, "2.0.0")
    register(service, "2.1.0")
    agree(service, "billing", BILLING, pin("2.0.0"))
    agree(service, "marketing", MARKETING, pin("2.0.0"))
    amend(service, "marketing", "v2", MARKETING, pin("2.1.0"), "10:30")
    supersede(service, "2.0.0", "11:00")
    view = adoption(service, at=at("12:00"), since=at("09:00"))
    sent = []

    def request(url, token, method, path, raw, wait, *, local_auth):
        sent.append((method, path))
        return 200, view

    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"mode": "development", "principals": {"reader": {}},
                                "tokens": {"test-reader-token-for-cli-only": "reader"}}))
    monkeypatch.setattr(cli, "_call", request)
    assert cli.main(["--url", "http://127.0.0.1:8000", "--auth-file", str(auth), "--principal", "reader", "contract",
                     "adoption", "--provider", PROVIDER, "--type", "GLINEAGE-TEST", "--id", "crm-customer",
                     "--at", at("12:00"), "--since", at("09:00")]) == 0
    assert sent == [("GET", "/api/v1/contracts/adoption?providerId=store%3A%2F%2Fcrm&type=GLINEAGE-TEST&id=crm-customer"
                            "&at=2026-11-23T12%3A00%3A00Z&since=2026-11-23T09%3A00%3A00Z")]
    lines = capsys.readouterr().out.splitlines()
    assert lines[1:4] == [
        "Registered 2.1.0, 2.0.0 · superseded 2.0.0 from 2026-11-23T11:00:00Z",
        "  app://billing  billing v1  pins 2.0.0  superseded · version lag · 0 observations",
        "  app://marketing  marketing v2  pins 2.1.0  current · 0 observations",
    ]
    assert lines[-2:] == ["  2026-11-23T10:30:00Z  app://marketing moved from 2.0.0 to 2.1.0 (marketing v2)",
                          "  2026-11-23T11:00:00Z  2.0.0 superseded"]
