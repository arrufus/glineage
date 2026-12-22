"""M14 step 1: edges and observations filtered by provider, consumer, dataset and contract.

The helpers here set up the graph the M14 tests share: two providers, two consumers and three datasets.
"""

import json

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage import query
from test_m1_service import REGISTRY, Harness, authentication, endpoint, mapping, register_source
from test_m2_service import command
from test_m3_service import JOBS, NAMESPACE, data, event, ingest, rebuild
from test_m10_read_apis import validate


pytestmark = pytest.mark.integration
PROVIDER = "store://crm"
LEDGER = "store://ledger"
BILLING = "app://billing"
REPORTING = "app://reporting"
LEGACY = "store://crm-legacy"
CUSTOMER = "crm.customer"
ORDER = "crm.order"
ENTRY = "ledger.entry"
EDGES = "/api/v1/edges"
OBSERVATIONS = "/api/v1/observations"
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "consumer": {"permissions": ["agreement:write"], "partyIds": ["billing-team"]},
    "issuer": {"permissions": ["report:issue"]},
    "maintainer": {"permissions": ["projection:rebuild"]},
}


def configure(harness):
    for endpoint_id, kind, party in ((PROVIDER, "data_store", "crm-team"), (LEDGER, "data_store", "ledger-team"),
                                     (BILLING, "application", "billing-team"),
                                     (REPORTING, "application", "reporting-team")):
        harness.register("register_endpoint", endpoint(endpoint_id, kind, partyId=party))
    harness.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
    harness.register("register_mapping", mapping("dataset", NAMESPACE, "ledger.*", LEDGER))
    harness.register("register_mapping", mapping("job", JOBS, "billing", BILLING))
    harness.register("register_mapping", mapping("job", JOBS, "reporting", REPORTING))
    register_source(harness)


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        configure(harness)
        harness.advance()
        yield harness


def read_by(service, job, dataset, at, **changes):
    """A job's completed run that read one dataset."""
    return ingest(service, event(at, job=job, inputs=[data(dataset, **changes)]))


def observe_graph(service):
    """Four edges: billing reads customers and orders, reporting reads customers and ledger entries."""
    read_by(service, "billing", CUSTOMER, "10:00")
    read_by(service, "billing", CUSTOMER, "11:00")
    read_by(service, "billing", ORDER, "10:30")
    read_by(service, "reporting", CUSTOMER, "10:15")
    read_by(service, "reporting", ENTRY, "10:45")
    service.advance()


def send(service, kind, data, actor="provider"):
    response = service.request("POST", REGISTRY, actor, json=command(kind, data))
    assert response.status_code == 201, response.text
    return response.json()


def contract_document(contract_id, version, datasets):
    """A GLINEAGE-TEST contract document. Each dataset is (name, OpenLineage identity or None, properties)."""
    return json.dumps({"format": "glineage-test-contract/1", "id": contract_id, "version": version, "datasets": [
        {"name": name, **({"openLineage": identity} if identity else {}), "properties": list(properties)}
        for name, identity, properties in datasets]}, indent=2) + "\n"


def register_contract(service, contract_id, version, datasets, provider=PROVIDER):
    receipt = send(service, "register_contract", {
        "providerId": provider, "type": "GLINEAGE-TEST", "id": contract_id, "version": version,
        "mediaType": "application/json", "document": contract_document(contract_id, version, datasets)})
    service.advance()
    return receipt


def identity(name):
    return {"namespace": NAMESPACE, "name": name}


def agree(service, agreement_id, consumer, names, *, at="2026-11-23T09:00:00Z", activate=True, actor="provider",
          **terms):
    """Propose an agreement from the provider to a consumer, and activate it unless told not to."""
    send(service, "propose_agreement", {
        "agreementId": agreement_id, "revisionId": "v1", "providerId": terms.pop("providerId", PROVIDER),
        "consumerId": consumer, "purpose": terms.pop("purpose", "reporting"),
        "selectors": [{"namespace": NAMESPACE, "name": name} for name in names], "validFrom": at, **terms}, actor)
    if activate:
        send(service, "activate_agreement", {"agreementId": agreement_id, "revisionId": "v1", "effectiveAt": at})


def read(service, path, expect=200, actor="reader", **params):
    response = service.request("GET", path, actor, params=params)
    assert response.status_code == expect, response.text
    return response.json()


def edges(service, **params):
    page = read(service, EDGES, **params)
    return sorted((item["providerId"], item["consumerId"], item["dataset"]["name"]) for item in page["items"])


def test_each_filter_alone_and_combined_lists_the_matching_edges(service, openapi_contract):
    observe_graph(service)
    every = edges(service)
    assert len(every) == 4
    assert edges(service, providerId=PROVIDER) == [(PROVIDER, BILLING, CUSTOMER), (PROVIDER, BILLING, ORDER),
                                                   (PROVIDER, REPORTING, CUSTOMER)]
    assert edges(service, consumerId=REPORTING) == [(PROVIDER, REPORTING, CUSTOMER), (LEDGER, REPORTING, ENTRY)]
    assert edges(service, namespace=NAMESPACE, name=CUSTOMER) == [(PROVIDER, BILLING, CUSTOMER),
                                                                  (PROVIDER, REPORTING, CUSTOMER)]
    assert edges(service, providerId=PROVIDER, consumerId=REPORTING) == [(PROVIDER, REPORTING, CUSTOMER)]
    assert edges(service, consumerId=BILLING, namespace=NAMESPACE, name=ORDER) == [(PROVIDER, BILLING, ORDER)]
    assert edges(service, providerId=LEDGER, namespace=NAMESPACE, name=CUSTOMER) == []
    # Filters combine with the environment.
    assert edges(service, providerId=PROVIDER, environment="staging") == []
    validate(openapi_contract, EDGES, read(service, EDGES, providerId=PROVIDER))

    observations = read(service, OBSERVATIONS, namespace=NAMESPACE, name=CUSTOMER)
    validate(openapi_contract, OBSERVATIONS, observations)
    assert [(item["edge"]["consumerId"], item["eventTime"]) for item in observations["items"]] == [
        (BILLING, "2026-11-23T10:00:00Z"), (REPORTING, "2026-11-23T10:15:00Z"), (BILLING, "2026-11-23T11:00:00Z")]
    assert [item["eventTime"] for item in read(service, OBSERVATIONS, consumerId=REPORTING)["items"]] == [
        "2026-11-23T10:15:00Z", "2026-11-23T10:45:00Z"]


def test_endpoint_filters_follow_aliases(service):
    service.register("register_endpoint", endpoint(LEGACY, partyId="crm-team"))
    observe_graph(service)
    service.register("set_alias", {"fromEndpointId": LEGACY, "toEndpointId": PROVIDER})
    service.advance()
    assert edges(service, providerId=LEGACY) == edges(service, providerId=PROVIDER)
    assert len(edges(service, providerId=LEGACY)) == 3
    assert len(read(service, OBSERVATIONS, providerId=LEGACY)["items"]) == 4


def test_a_cursor_continues_only_the_query_it_was_issued_for(service, monkeypatch):
    observe_graph(service)
    monkeypatch.setattr(query, "_PAGE_SIZE", 2)
    first = read(service, EDGES, providerId=PROVIDER)
    second = read(service, EDGES, providerId=PROVIDER, cursor=first["cursor"])
    assert len(first["items"]) + len(second["items"]) == 3 and "cursor" not in second
    for params in ({"providerId": LEDGER}, {"providerId": PROVIDER, "consumerId": BILLING}, {},
                   {"providerId": PROVIDER, "environment": "staging"}):
        refused = read(service, EDGES, expect=422, cursor=first["cursor"], **params)
        assert refused["code"] == "invalid_cursor"
    # An unfiltered cursor keeps the form earlier releases issued, and continues no filtered read.
    unfiltered = read(service, EDGES)
    assert read(service, EDGES, cursor=unfiltered["cursor"])["items"]
    assert read(service, EDGES, expect=422, cursor=unfiltered["cursor"], providerId=PROVIDER)["code"] == "invalid_cursor"

    pages, cursor = [], None
    while True:
        page = read(service, OBSERVATIONS, **({"cursor": cursor} if cursor else {}), namespace=NAMESPACE, name=CUSTOMER)
        pages.extend(page["items"])
        if "cursor" not in page:
            break
        cursor = page["cursor"]
    assert len(pages) == 3
    refused = read(service, OBSERVATIONS, expect=422, cursor=read(service, OBSERVATIONS, namespace=NAMESPACE,
                                                                     name=CUSTOMER)["cursor"], namespace=NAMESPACE,
                   name=ORDER)
    assert refused["code"] == "invalid_cursor"


def test_the_contract_filter_lists_the_edges_of_datasets_a_registered_version_describes(service):
    observe_graph(service)
    # Version 1 derives the customer table. Version 2 also derives the order table.
    register_contract(service, "crm-customer", "1.0.0", [("customers", identity(CUSTOMER), [])])
    contract = {"contractProviderId": PROVIDER, "contractType": "GLINEAGE-TEST", "contractId": "crm-customer"}
    assert edges(service, **contract) == [(PROVIDER, BILLING, CUSTOMER), (PROVIDER, REPORTING, CUSTOMER)]
    register_contract(service, "crm-customer", "2.0.0", [("customers", identity(CUSTOMER), []),
                                                         ("orders", identity(ORDER), [])])
    assert edges(service, **contract) == [(PROVIDER, BILLING, CUSTOMER), (PROVIDER, BILLING, ORDER),
                                          (PROVIDER, REPORTING, CUSTOMER)]
    assert edges(service, **contract, consumerId=REPORTING) == [(PROVIDER, REPORTING, CUSTOMER)]
    # The provider follows aliases.
    service.register("register_endpoint", endpoint(LEGACY, partyId="crm-team"))
    service.register("set_alias", {"fromEndpointId": LEGACY, "toEndpointId": PROVIDER})
    service.advance()
    assert len(edges(service, **{**contract, "contractProviderId": LEGACY})) == 3
    # Another provider's edges for the same dataset are not the contract's, nor is a contract nobody registered.
    assert edges(service, **{**contract, "contractProviderId": LEDGER}) == []
    assert edges(service, **{**contract, "contractId": "missing"}) == []


def test_the_contract_filter_follows_an_activated_agreements_mapping(service):
    observe_graph(service)
    # The contract dataset has no OpenLineage identity, so only a mapping joins it to the order table.
    register_contract(service, "crm-orders", "1.0.0", [("orders", None, [])])
    contract = {"contractProviderId": PROVIDER, "contractType": "GLINEAGE-TEST", "contractId": "crm-orders"}
    reference = {"type": "GLINEAGE-TEST", "id": "crm-orders", "version": "1.0.0",
                 "datasets": [{"contractDataset": "orders", "namespace": NAMESPACE, "name": ORDER}]}
    # A proposal's mapping counts only once the provider's party activates it.
    agree(service, "billing-orders", BILLING, [ORDER], contractRefs=[reference], activate=False)
    service.advance()
    assert edges(service, **contract) == []
    send(service, "activate_agreement", {"agreementId": "billing-orders", "revisionId": "v1",
                                         "effectiveAt": "2026-11-23T09:00:00Z"})
    service.advance()
    assert edges(service, **contract) == [(PROVIDER, BILLING, ORDER)]


@pytest.mark.parametrize("params,path", [
    ({"namespace": NAMESPACE}, "/name"),
    ({"name": CUSTOMER}, "/namespace"),
    ({"contractProviderId": PROVIDER, "contractType": "GLINEAGE-TEST"}, "/contractId"),
    ({"contractId": "crm-customer"}, "/contractProviderId"),
])
def test_a_dataset_or_contract_named_in_part_is_refused(service, params, path):
    refused = read(service, EDGES, expect=422, **params)
    assert (refused["code"], refused["path"]) == ("invalid_filter", path)
    assert read(service, OBSERVATIONS, expect=422, **params)["code"] == "invalid_filter"


def test_endpoints_and_diagnostics_take_no_filters(service):
    with pytest.raises(ValueError):
        query.graph_page(service.store, "endpoints", "production", filters={"providerId": PROVIDER})


def test_migration_0014_indexes_each_subject_with_strength_and_edge(service):
    with psycopg.connect(service.dsn) as connection:
        indexes = dict(connection.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'graph_observation'").fetchall())
    assert {name: indexes[name].split(" USING btree ")[1] for name in (
        "graph_observation_provider_edge", "graph_observation_consumer_edge", "graph_observation_dataset_edge")} == {
        "graph_observation_provider_edge": "(provider_id, strength, edge_key)",
        "graph_observation_consumer_edge": "(consumer_id, strength, edge_key)",
        "graph_observation_dataset_edge": "(dataset_namespace, dataset_name, strength, edge_key)",
    }


def test_a_rebuild_keeps_the_filtered_reads(service):
    observe_graph(service)
    before = {name: edges(service, **params) for name, params in (
        ("provider", {"providerId": PROVIDER}), ("consumer", {"consumerId": REPORTING}),
        ("dataset", {"namespace": NAMESPACE, "name": CUSTOMER}))}
    rebuild(service)
    assert {name: edges(service, **params) for name, params in (
        ("provider", {"providerId": PROVIDER}), ("consumer", {"consumerId": REPORTING}),
        ("dataset", {"namespace": NAMESPACE, "name": CUSTOMER}))} == before



def test_the_cli_sends_each_filter(service, monkeypatch, capsys):
    from glineage import cli
    from test_m1_service import token

    observe_graph(service)
    sent = []

    def request(url, bearer, method, path, raw, wait, *, local_auth):
        sent.append(path)
        response = service.client.request(method, path, headers={"Authorization": f"Bearer {bearer}"})
        return response.status_code, response.json()

    monkeypatch.setattr(cli, "_call", request)
    monkeypatch.setenv("GLINEAGE_TOKEN", token("reader"))
    assert cli.main(["--json", "graph", "edges", "--provider", PROVIDER, "--consumer", REPORTING]) == 0
    assert [item["dataset"]["name"] for item in json.loads(capsys.readouterr().out)["items"]] == [CUSTOMER]
    assert cli.main(["--json", "graph", "observations", "--namespace", NAMESPACE, "--name", ORDER]) == 0
    assert len(json.loads(capsys.readouterr().out)["items"]) == 1
    assert cli.main(["--json", "graph", "edges", "--contract-provider", PROVIDER, "--contract-type", "GLINEAGE-TEST",
                     "--contract-id", "crm-customer", "--environment", "production"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] == []
    assert cli.main(["graph", "edges", "--namespace", NAMESPACE]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "invalid_filter"
    assert sent == [
        "/api/v1/edges?providerId=store%3A%2F%2Fcrm&consumerId=app%3A%2F%2Freporting",
        "/api/v1/observations?namespace=warehouse&name=crm.order",
        "/api/v1/edges?environment=production&contractProviderId=store%3A%2F%2Fcrm&contractType=GLINEAGE-TEST"
        "&contractId=crm-customer",
        "/api/v1/edges?namespace=warehouse",
    ]
