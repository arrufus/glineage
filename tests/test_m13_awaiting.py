"""M13 step 2: each agreement's parties, and what awaits a set of parties."""

import json

from fastapi.testclient import TestClient
import pytest
import yaml

from conftest import OPENAPI_PATH
from glineage import cli
from test_api_and_conformance import _component_validator
from test_m1_service import Harness, authentication, endpoint, token
from test_m2_service import CONSUMER, PROVIDER, command, proposal, transition


pytestmark = pytest.mark.integration
AWAITING = "/api/v1/awaiting"
_CONTRACT = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
_AWAITING = _component_validator(_CONTRACT, "Awaiting")
# The harness's clock reads 2026-11-23T12:00:00Z, so the default window ends at 2026-12-23T12:00:00Z.
WINDOW_END = "2026-12-23T12:00:00Z"


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication({
        "provider": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["crm-team"]},
        "consumer": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["billing-team"]},
        "other": {"permissions": ["agreement:write"], "partyIds": ["other-team"]},
    }))
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
        harness.register("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team"))
        harness.register("register_endpoint", endpoint("store://ledger", partyId="other-team"))
        harness.advance()
        yield harness


def send(service, kind, data, actor):
    response = service.request("POST", "/api/v1/registry/commands", actor, json=command(kind, data))
    assert response.status_code == 201, response.text
    service.advance()
    return response.json()


def waiting(service, *parties, **params):
    response = service.request("GET", AWAITING, params={"partyId": list(parties), **params})
    assert response.status_code == 200, response.text
    _AWAITING.validate(response.json())
    return response.json()


def ids(items):
    return [(item["agreementId"], item["revisionId"]) for item in items]


def test_agreement_reads_name_each_endpoint_s_party(service):
    send(service, "propose_agreement", proposal(), "consumer")
    [item] = service.request("GET", "/api/v1/agreements").json()["items"]
    assert (item["providerPartyId"], item["consumerPartyId"]) == ("crm-team", "billing-team")
    history = service.request("GET", "/api/v1/agreements/agreement").json()
    assert (history["providerPartyId"], history["consumerPartyId"]) == ("crm-team", "billing-team")


def test_after_an_alias_the_party_that_authorizes_stays_the_agreement_s_own(service):
    """An alias moves the endpoint reports show, but the provider's party, which authorizes, is the agreement's."""
    send(service, "propose_agreement", proposal(), "consumer")
    service.register("set_alias", {"fromEndpointId": PROVIDER, "toEndpointId": "store://ledger"})
    service.advance()
    [item] = service.request("GET", "/api/v1/agreements").json()["items"]
    assert (item["providerId"], item["providerPartyId"]) == ("store://ledger", "crm-team")
    refused = service.request("POST", "/api/v1/registry/commands", "other", json=command("activate_agreement", transition()))
    assert refused.json()["code"] == "agreement_party_forbidden"
    assert ids(waiting(service, "crm-team")["toActivate"]) == [("agreement", "v1")]
    assert waiting(service, "other-team")["toActivate"] == []


def test_proposals_await_the_provider_s_party_oldest_first(service):
    first = send(service, "propose_agreement", proposal("first"), "consumer")
    send(service, "propose_agreement", proposal("second", names=("crm.public.orders",)), "provider")
    provider = waiting(service, "crm-team")
    assert ids(provider["toActivate"]) == [("first", "v1"), ("second", "v1")]
    assert provider["awaitingProvider"] == [] and provider["lapsing"] == []
    entry = provider["toActivate"][0]
    assert entry == {"agreementId": "first", "revisionId": "v1", "providerId": PROVIDER, "consumerId": CONSUMER,
                     "providerPartyId": "crm-team", "consumerPartyId": "billing-team", "purpose": "invoicing",
                     "proposedAt": first["receivedAt"], "proposedBy": "consumer", "proposalPartyIds": ["billing-team"],
                     "proposalReceiptId": first["receiptId"]}
    # The consumer's own proposal awaits another party's provider. The provider's doesn't concern it.
    consumer = waiting(service, "billing-team")
    assert consumer["toActivate"] == [] and ids(consumer["awaitingProvider"]) == [("first", "v1")]
    both = waiting(service, "billing-team", "crm-team")
    assert both["partyIds"] == ["billing-team", "crm-team"] and len(both["toActivate"]) == 2
    assert both["awaitingProvider"] == []

    # A proposed successor of an active agreement awaits activation too.
    send(service, "activate_agreement", transition("first"), "provider")
    send(service, "propose_agreement", proposal("first", "v2"), "consumer")
    assert ids(waiting(service, "crm-team")["toActivate"]) == [("second", "v1"), ("first", "v2")]


def test_lapsing_lists_ends_within_the_window_soonest_first(service):
    for agreement_id, valid_to in (("edge", WINDOW_END), ("beyond", "2026-12-23T12:00:01Z"), ("open", None)):
        data = proposal(agreement_id, names=(f"crm.{agreement_id}",),
                        **({"validTo": valid_to} if valid_to else {}))
        send(service, "propose_agreement", data, "provider")
        send(service, "activate_agreement", transition(agreement_id), "provider")
    send(service, "propose_agreement", proposal("closing", names=("crm.closing",)), "provider")
    send(service, "activate_agreement", transition("closing"), "provider")
    suspension = send(service, "suspend_agreement", transition("closing", at="2026-11-30T00:00:00Z"), "provider")

    lapsing = waiting(service, "billing-team")["lapsing"]
    assert [(item["agreementId"], item["endsAt"], item["reason"]) for item in lapsing] == [
        ("closing", "2026-11-30T00:00:00Z", "suspended"), ("edge", WINDOW_END, "expired")]
    assert lapsing[0]["closureReceiptId"] == suspension["receiptId"] and "closureReceiptId" not in lapsing[1]
    wider = waiting(service, "crm-team", lapsingWithin=31)["lapsing"]
    assert [item["agreementId"] for item in wider] == ["closing", "edge", "beyond"]
    assert waiting(service, "other-team")["lapsing"] == []


def test_a_revision_its_successor_supersedes_does_not_lapse(service):
    send(service, "propose_agreement", proposal(), "provider")
    send(service, "activate_agreement", transition(), "provider")
    send(service, "propose_agreement", proposal(revision_id="v2", validFrom="2026-12-01T00:00:00Z"), "provider")
    send(service, "amend_agreement", transition(revision_id="v2", at="2026-11-23T11:00:00Z",
                                                expectedPredecessorRevisionId="v1"), "provider")
    assert waiting(service, "crm-team")["lapsing"] == []


@pytest.mark.parametrize(("params", "path"), [
    ({}, "/query/partyId"),
    ({"partyId": "crm-team", "lapsingWithin": 0}, "/query/lapsingWithin"),
    ({"partyId": "crm-team", "lapsingWithin": 367}, "/query/lapsingWithin"),
    ({"partyId": ["crm-team"] * 51}, "/query/partyId"),
])
def test_the_read_takes_parties_and_a_window(service, params, path):
    response = service.request("GET", AWAITING, params=params)
    assert response.status_code == 422 and response.json()["path"] == path, response.text


def test_the_read_needs_graph_read(service):
    response = service.request("GET", AWAITING, "other", params={"partyId": "crm-team"})
    assert response.status_code == 403


def test_agreement_awaiting_prints_the_three_lists(service, capsys, monkeypatch):
    def request(url, bearer, method, path, raw, wait, *, local_auth):
        response = service.client.request(method, path, content=raw, headers={"Authorization": f"Bearer {bearer}"})
        return response.status_code, response.json()

    monkeypatch.setattr(cli, "_call", request)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("provider"))
    proposed = send(service, "propose_agreement", proposal(), "consumer")
    assert cli.main(["agreement", "awaiting", "--party", "crm-team", "--party", "billing-team"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Awaiting billing-team, crm-team at 2026-11-23T12:00:00Z")
    assert lines[1:] == [
        "To activate: 1",
        f"  agreement revision v1  {PROVIDER} → {CONSUMER}  proposed {proposed['receivedAt']} by consumer for billing-team",
        "Awaiting the provider: none",
        "Lapsing within 30 days: none",
    ]
    assert cli.main(["--json", "agreement", "awaiting", "--party", "crm-team", "--lapsing-within", "7"]) == 0
    assert json.loads(capsys.readouterr().out)["lapsingWithin"] == 7
