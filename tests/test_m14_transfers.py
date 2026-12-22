"""M14 step 4: the external transfer register, with the boundary fixture."""

import json

import pytest

from glineage import query
from test_m1_service import END, endpoint, mapping, token
from test_m2_service import ISSUE
from test_m3_service import JOBS, NAMESPACE
from test_m10_read_apis import validate
from test_m14_consumers import service
from test_m14_filtered_reads import (
    BILLING, CUSTOMER, ORDER, PROVIDER, agree, identity, read, read_by, register_contract,
)


pytestmark = pytest.mark.integration
TRANSFERS = "/api/v1/transfers"
GATEWAY = "boundary://acme-sftp"
PARTNER = "boundary://partner-api"
LANDING = "boundary://vendor-landing"
ARCHIVE = "boundary://archive-vault"
FEED = "vendor.feed"
DSA = {"type": "custom", "id": "dsa-7", "version": "2026-03", "location": "https://example.com/agreements/dsa-7",
       "digest": "sha256:" + "b" * 64}
_ = service


def boundary(endpoint_id, direction, name, kind):
    return endpoint(endpoint_id, "boundary", partyId="platform-team", direction=direction,
                    counterparty={"name": name, "type": kind})


def configure_boundaries(service):
    """An outbound gateway to a bank and to a processor, an archive that leaves the enterprise, and an inbound landing
    zone from a vendor."""
    for item in (boundary(GATEWAY, "outbound", "Acme Bank", "bank"),
                 boundary(PARTNER, "outbound", "Partner Co", "processor"),
                 boundary(ARCHIVE, "outbound", "Vault Ltd", "archive"),
                 boundary(LANDING, "inbound", "Vendor Ltd", "vendor")):
        service.register("register_endpoint", item)
    for job, target in (("export-acme", GATEWAY), ("export-partner", PARTNER), ("export-archive", ARCHIVE)):
        service.register("register_mapping", mapping("job", JOBS, job, target))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "vendor.*", LANDING))


def boundary_flows(service):
    """The fixture: a classified dataset leaves for the bank with no agreement, orders leave for the processor under
    a data sharing agreement cited by reference and a registered contract, and the vendor's feed lands."""
    configure_boundaries(service)
    register_contract(service, "crm-customer", "1.0.0", [("customers", identity(CUSTOMER), [
        {"name": "email", "classification": "confidential"}])])
    register_contract(service, "crm-orders", "1.0.0", [("orders", identity(ORDER), [])])
    agree(service, "partner-orders", PARTNER, [ORDER], purpose="fulfilment",
          contractRefs=[DSA, {"type": "GLINEAGE-TEST", "id": "crm-orders", "version": "1.0.0"}])
    read_by(service, "export-acme", CUSTOMER, "10:00")
    read_by(service, "export-partner", ORDER, "10:30")
    read_by(service, "export-archive", ORDER, "10:15")
    read_by(service, "billing", FEED, "11:30")
    service.advance()


def transfers(service, expect=200, **params):
    service.advance()
    return read(service, TRANSFERS, expect, **params)


def test_ac35_every_external_transfer_lists_with_its_authority_outbound_and_most_sensitive_first(service,
                                                                                                 openapi_contract):
    boundary_flows(service)
    # A report issued before the vendor's feed landed holds every outbound flow, and not the feed.
    issued = service.request("POST", ISSUE, "issuer", json={"reportEnd": "2026-11-23T11:00:00Z"})
    assert issued.status_code == 201, issued.text
    register = transfers(service)
    validate(openapi_contract, TRANSFERS, register)
    assert register["count"] == 4
    # Outbound first. The confidential customer table first among them, then, of the unclassified, the one with no
    # active agreement, then the one with authority.
    assert [(item["direction"], item["counterparty"]["name"], item["edge"]["dataset"]["name"]) for item in
            register["items"]] == [("outbound", "Acme Bank", CUSTOMER), ("outbound", "Vault Ltd", ORDER),
                                   ("outbound", "Partner Co", ORDER), ("inbound", "Vendor Ltd", FEED)]
    acme, archive, partner, vendor = register["items"]
    assert acme["classification"]["label"] == "confidential" and acme["authority"]["agreement"] is None
    assert (acme["boundary"]["endpointId"], acme["internal"]["endpointId"]) == (GATEWAY, PROVIDER)
    assert (vendor["boundary"]["endpointId"], vendor["internal"]["endpointId"]) == (LANDING, BILLING)
    authority = partner["authority"]
    assert (authority["agreement"]["status"], authority["agreement"]["purpose"]) == ("active", "fulfilment")
    assert authority["contractReferences"] == [
        {**DSA, "status": "by_reference", "registeredVersions": []},
        {"type": "GLINEAGE-TEST", "id": "crm-orders", "version": "1.0.0", "status": "current",
         "registeredVersions": ["1.0.0"]}]
    assert partner["movement"]["lastEventTime"] == "2026-11-23T10:30:00Z"
    # Findings come from the newest issued report that holds each edge. The feed is in none.
    report_id = issued.json()["reportId"]
    assert (acme["finding"]["report"]["reportId"], acme["finding"]["primary"]) == (report_id, "undeclared_flow")
    assert partner["finding"]["primary"] == "governed_flow"
    assert acme["finding"]["report"]["reportEnd"] == "2026-11-23T11:00:00Z"
    assert vendor["finding"] == {"report": None}


def test_ties_list_the_most_recent_movement_first_and_a_direction_filters(service):
    boundary_flows(service)
    read_by(service, "export-archive", CUSTOMER, "11:45")
    read_by(service, "export-acme", ORDER, "11:50")
    rows = transfers(service)["items"]
    # Both customer flows are confidential and unagreed, so the newer comes first.
    assert [(item["boundary"]["endpointId"], item["edge"]["dataset"]["name"]) for item in rows[:2]] == [
        (ARCHIVE, CUSTOMER), (GATEWAY, CUSTOMER)]
    assert [item["counterparty"]["name"] for item in transfers(service, direction="inbound")["items"]] == ["Vendor Ltd"]
    assert transfers(service, direction="outbound")["count"] == 5


def test_pages_continue_in_the_register_s_order(service, monkeypatch):
    boundary_flows(service)
    whole = transfers(service)["items"]
    monkeypatch.setattr(query, "_PAGE_SIZE", 1)
    pages, cursor = [], None
    while True:
        page = transfers(service, **({"cursor": cursor} if cursor else {}))
        pages.extend(page["items"])
        if "cursor" not in page:
            break
        cursor = page["cursor"]
    assert pages == whole
    first = transfers(service)
    assert transfers(service, 422, direction="inbound", cursor=first["cursor"])["code"] == "invalid_cursor"
    assert transfers(service, 422, direction="sideways")["code"] == "invalid_request"


def test_the_cli_lists_the_same_transfers(service, monkeypatch, capsys):
    from glineage import cli

    boundary_flows(service)

    def request(url, bearer, method, path, raw, wait, *, local_auth):
        response = service.client.request(method, path, headers={"Authorization": f"Bearer {bearer}"})
        return response.status_code, response.json()

    monkeypatch.setattr(cli, "_call", request)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("reader"))
    assert cli.main(["--json", "transfers", "--at", END]) == 0
    assert json.loads(capsys.readouterr().out) == transfers(service, at=END)
    assert cli.main(["transfers", "--direction", "outbound", "--at", END]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Outbound transfers at 2026-11-23T12:00:00Z")
    assert lines[1] == (f"outbound to Acme Bank (bank) via {GATEWAY}  {PROVIDER} · {NAMESPACE} / {CUSTOMER}  "
                        "confidential · no agreement · last moved 2026-11-23T10:00:00Z · no issued report")
    assert lines[3].endswith("· agreement partner-orders active, fulfilment · last moved 2026-11-23T10:30:00Z · "
                             "no issued report")
    assert lines[4] == "  Cites custom dsa-7 2026-03 by reference at https://example.com/agreements/dsa-7; " \
                       "GLINEAGE-TEST crm-orders 1.0.0 current"
