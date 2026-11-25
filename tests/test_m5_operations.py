from fastapi.testclient import TestClient
import pytest

from glineage.contracts import FACET_SCHEMAS, OPENLINEAGE_SCHEMA, SCHEMAS
from test_api_and_conformance import _component_validator
from test_m1_service import Harness, authentication, configure, register_source
from test_m4_service import record


pytestmark = pytest.mark.integration


def test_readiness_and_packaged_schemas(empty_schema):
    bed = Harness(empty_schema)
    with TestClient(bed.app) as client:
        bed.client = client
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503
        bed.advance()
        assert client.get("/readyz").json() == {"status": "ready"}
        served = [(f"/spec/facets/{version}/GLineageFacets.json", SCHEMAS.joinpath(f"GLineageFacets-{version}.json"),
                   document["$id"]) for version, document in FACET_SCHEMAS.items()]
        served.append(("/spec/2-0-2/OpenLineage.json", SCHEMAS.joinpath("vendor", "OpenLineage-2-0-2.json"),
                       OPENLINEAGE_SCHEMA["$id"]))
        for path, resource, schema_url in served:
            response = client.get(path)
            assert response.content == resource.read_bytes()
            assert response.json()["$id"] == schema_url
            assert response.headers["content-type"] == "application/schema+json"
            assert "immutable" in response.headers["cache-control"]


def test_operator_status_exposes_projector_lag_ingest_counts_and_scope_freshness(empty_schema, airflow_events, openapi_contract):
    auth = authentication({"operations": {"permissions": ["operator:read"]}})
    service = Harness(empty_schema, auth)
    with TestClient(service.app) as client:
        service.client = client
        configure(service)
        register_source(service, "monitor-source", jobScopes=[])
        service.register("register_scope", {
            "scopeId": "monitored", "sourceId": "monitor-source", "endpointId": "store://crm",
            "direction": "outbound", "dataset": {"namespace": "postgresql://warehouse", "name": "crm.*"},
            "counterpartyEndpointIds": ["app://billing"], "effectiveFrom": "2026-11-23T07:00:00Z",
        })
        path = "/api/v1/operator/status"
        assert client.get(path).status_code == 401
        assert service.request("GET", path, "reader").status_code == 403
        assert service.request("GET", path, "producer").status_code == 403
        service.ingest(airflow_events[0]).raise_for_status()
        assert service.ingest(airflow_events[0]).status_code == 200
        assert service.request("POST", "/api/v1/lineage", "producer", content=b"invalid JSON").status_code == 400
        heartbeat = record(service, "heartbeat", "monitored")
        pending = service.request("GET", path, "operations").raise_for_status().json()
        assert pending["projectionLag"] == pending["ledgerCheckpoint"] - pending["projectedCheckpoint"] > 0
        assert pending["ingest"] == {"accepted": 1, "rejected": 1}
        service.advance()
        result = service.request("GET", path, "operations").raise_for_status().json()
        _component_validator(openapi_contract, "OperatorStatus").validate(result)
        assert result["projectionLag"] == 0 and result["projectedCheckpoint"] == heartbeat["checkpoint"]
        assert result["monitoring"][0]["status"] == "live"
        assert result["monitoring"][0]["latestSignal"] == heartbeat["receivedAt"].replace(".000000", "")
