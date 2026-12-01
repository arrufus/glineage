"""M7 step 3: projected contracts, their reads, and replay after raw reduction (the contract part of AC-21)."""

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage import db, projection, query
from glineage.agreements import contract_key
from test_api_and_conformance import _component_validator
from test_m1_service import Harness, authentication, endpoint, mapping, register_source
from test_m2_service import CONSUMER, NAMESPACE, PROVIDER, declare, flow
from test_m7_registration import DOCUMENT, PARSED, digest, post, registration, revised
from test_migrations import MIGRATIONS


pytestmark = pytest.mark.integration
CONTRACTS = "/api/v1/contracts"
DOCUMENTS = "/api/v1/operator/contract-documents"
LATER = "2026-11-24T00:00:00Z"
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain"]},
}


def _configure(harness):
    harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
    harness.register("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team"))
    harness.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
    harness.register("register_mapping", mapping("job", "glineage-m0-airflow", "glineage_m0.read_customers", CONSUMER))
    register_source(harness)


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        _configure(harness)
        harness.advance()
        yield harness


def register(service, data=None, **changes):
    response = post(service, data or registration(**changes), actor="provider")
    assert response.status_code == 201, response.text
    return response.json()


def contracts(service, actor="reader", **params):
    return service.request("GET", CONTRACTS, actor, params=params)


def document(service, actor="operator", **identity):
    params = {"providerId": PROVIDER, "type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0", **identity}
    return service.request("GET", DOCUMENTS, actor, params=params)


def projected(service):
    with psycopg.connect(service.dsn) as connection:
        return connection.execute(
            "SELECT contract_key, dataset_name, server, namespace, name FROM projection_contract_dataset ORDER BY 1, 2"
        ).fetchall()


def test_a_registered_contract_is_listed_with_its_parsed_record_once_projected(service, openapi_contract):
    receipt = register(service)
    pending = contracts(service, minCheckpoint=receipt["checkpoint"])
    assert pending.status_code == 202 and pending.json()["minCheckpoint"] == receipt["checkpoint"]

    service.advance()
    response = contracts(service, minCheckpoint=receipt["checkpoint"])
    assert response.status_code == 200, response.text
    page = response.json()
    _component_validator(openapi_contract, "Page").validate(page)
    [item] = page["items"]
    _component_validator(openapi_contract, "RegisteredContract").validate(item)
    assert page["checkpoint"] == receipt["checkpoint"] and "cursor" not in page
    assert item == {
        "providerId": PROVIDER, "type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0",
        "mediaType": "application/json", "digest": digest(DOCUMENT),
        "receipt": {key: receipt[key] for key in ("receiptId", "checkpoint", "receivedAt")}, "parsed": PARSED,
    }
    key = contract_key(PROVIDER, {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"})
    # Only the dataset with an OpenLineage identity is joinable. The other waits for an agreement mapping in M8.
    assert projected(service) == [(key, "customers", None, "postgres://crm-db:5432", "crm.public.customers")]


def test_filters_select_versions_and_cursors_continue_with_the_same_filters(service, monkeypatch):
    register(service)
    register(service, registration(revised(version="2.2.0"), version="2.2.0"))
    register(service, registration(revised(id="crm-invoice"), id="crm-invoice"))
    service.advance()

    def listed(**params):
        response = contracts(service, **params)
        assert response.status_code == 200, response.text
        return [(item["id"], item["version"]) for item in response.json()["items"]]

    everything = [("crm-customer", "2.1.0"), ("crm-customer", "2.2.0"), ("crm-invoice", "2.1.0")]
    assert listed() == listed(providerId=PROVIDER) == listed(type="GLINEAGE-TEST") == everything
    assert listed(id="crm-customer") == everything[:2]
    assert listed(version="2.1.0") == [everything[0], everything[2]]
    assert listed(id="crm-customer", version="2.2.0") == [everything[1]]
    assert listed(type="ODCS") == listed(providerId="store://other") == []

    monkeypatch.setattr(query, "_PAGE_SIZE", 2)
    first = contracts(service).json()
    second = contracts(service, cursor=first["cursor"]).json()
    assert [item["version"] for item in first["items"]] == ["2.1.0", "2.2.0"]
    assert [item["id"] for item in second["items"]] == ["crm-invoice"] and "cursor" not in second
    stale = contracts(service, id="crm-customer", cursor=first["cursor"])
    assert (stale.status_code, stale.json()["code"]) == (422, "invalid_cursor")


def test_readers_list_contracts_and_only_operators_read_documents(service, openapi_contract):
    receipt = register(service)
    service.advance()
    assert contracts(service, "producer").status_code == 403
    assert document(service, "reader").status_code == 403

    response = document(service)
    assert response.status_code == 200, response.text
    body = response.json()
    _component_validator(openapi_contract, "ContractIdentity").validate(body)
    assert body["document"] == DOCUMENT and body["receipt"]["receiptId"] == receipt["receiptId"]

    missing = document(service, version="9.9.9")
    assert (missing.status_code, missing.json()["code"]) == (404, "contract_not_found")
    incomplete = service.request("GET", DOCUMENTS, "operator", params={"providerId": PROVIDER})
    assert (incomplete.status_code, incomplete.json()["code"]) == (422, "invalid_request")


def test_ac21_parsed_contracts_and_documents_survive_raw_reduction_and_rebuild(service, airflow_events):
    declare(service)
    flow(service, airflow_events, "2026-11-23T11:00:00Z")
    register(service)
    register(service, registration(revised(version="2.2.0"), version="2.2.0"))
    service.advance()
    listed, kept, joins = contracts(service).json(), document(service).json(), projected(service)

    reduced = service.request("POST", "/api/v1/operator/evidence/reduce-raw", "maintainer", params={"before": LATER})
    assert reduced.status_code == 200 and reduced.json()["removed"] > 0
    with psycopg.connect(service.dsn) as connection:
        assert connection.execute("SELECT count(*) FROM raw_submission").fetchone() == (0,)

    rebuilt = service.request("POST", "/api/v1/operator/projection/rebuild", "maintainer")
    assert rebuilt.status_code == 200 and rebuilt.json()["matchesActive"] is True
    assert contracts(service).json() == listed
    assert document(service).json() == kept
    assert projected(service) == joins


def test_incremental_projection_matches_a_rebuild(service):
    for index in range(3):
        register(service, registration(revised(version=f"3.{index}.0"), version=f"3.{index}.0"))
        service.register("register_endpoint", endpoint(f"store://extra-{index}", partyId="crm-team"))
    service.advance(batch_size=1)
    before = contracts(service).json()
    assert len(before["items"]) == 3 and len(projected(service)) == 3
    assert projection.rebuild_projection(service.store)["matchesActive"] is True
    assert contracts(service).json() == before


def _findings(report):
    """A report's content without the checkpoint a registration advances, or the schema checks it informs (M8)."""
    rows = [{key: value for key, value in row.items() if key != "schemaChecks"} for row in report["rows"]]
    return {**{key: value for key, value in report.items() if key != "checkpoint"}, "rows": rows}


def test_registering_a_contract_changes_no_finding(service, airflow_events):
    declare(service, contractRefs=[{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0"}])
    flow(service, airflow_events, "2026-11-23T11:00:00Z")
    service.advance()
    before = service.report()
    register(service)
    service.advance()
    after = service.report()
    assert after["checkpoint"] > before["checkpoint"]
    assert _findings(after) == _findings(before)
    # The schema check stays unknown. The registered contract derives another identity, and the agreement maps none.
    assert [[check["reasonCode"] for check in report["rows"][0]["schemaChecks"]] for report in (before, after)] == [
        ["contract_not_registered"], ["dataset_not_joined"],
    ]


def test_migrations_upgrade_a_database_written_before_m7(empty_schema, airflow_events, tmp_path, monkeypatch):
    earlier = [name for name in MIGRATIONS if name < "0007"]
    for name in earlier:
        tmp_path.joinpath(name).write_bytes(db._MIGRATIONS.joinpath(name).read_bytes())
    auth = authentication(PRINCIPALS)
    with monkeypatch.context() as patch:
        # The M6 schema and projection: no contract tables existed.
        patch.setattr(db, "_MIGRATIONS", tmp_path)
        patch.setattr(projection, "_TABLES", projection._TABLES[:-2])
        harness = Harness(empty_schema, auth)
        with TestClient(harness.app) as client:
            harness.client = client
            _configure(harness)
            declare(harness)
            flow(harness, airflow_events, "2026-11-23T11:00:00Z")
            harness.advance()
            edges = harness.request("GET", "/api/v1/edges", params={"environment": "production"}).json()
    with psycopg.connect(empty_schema) as connection:
        assert [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")] == earlier

    upgraded = Harness(empty_schema, auth, contract_adapters=("GLINEAGE-TEST",))
    with TestClient(upgraded.app) as client:
        upgraded.client = client
        assert upgraded.request("GET", "/api/v1/edges", params={"environment": "production"}).json() == edges
        register(upgraded)
        upgraded.advance()
        assert [item["version"] for item in contracts(upgraded).json()["items"]] == ["2.1.0"]
        assert projection.rebuild_projection(upgraded.store)["matchesActive"] is True
    with psycopg.connect(empty_schema) as connection:
        assert [row[0] for row in connection.execute("SELECT name FROM schema_migrations ORDER BY name")] == MIGRATIONS
