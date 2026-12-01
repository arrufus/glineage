"""M9 step 6: the classification (AC-19) and contract adoption (AC-20) conformance cases, run through HTTP.

The cases state what case format 1 can: statuses, checkpoints and each row's primary finding, in rank order. The runner
also checks the classifications, the claim and the adoption view, and that OpenAPI declares every field they carry.
"""

from fastapi.testclient import TestClient
import pytest

from test_api_and_conformance import _component_validator
from test_m1_service import Harness, authentication
from test_m8_conformance import run
from test_m8_schema_checks import documented


pytestmark = pytest.mark.integration
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "classifier": {"permissions": ["classification:write"]},
}
CRM_DB = "postgres://crm-db:5432"


@pytest.fixture
def service(empty_schema):
    # ODCS is the only adapter enabled by default.
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def declared(openapi_contract, report):
    """OpenAPI declares every field of the report, its rows and its inferred candidates."""
    schemas = openapi_contract["components"]["schemas"]
    assert set(report) <= set(schemas["Report"]["properties"])
    row_fields = set(schemas["Report"]["properties"]["rows"]["items"]["properties"])
    for row in report["rows"]:
        assert set(row) <= row_fields, set(row) - row_fields
    for candidate in report.get("inferredCandidates", []):
        assert set(candidate) <= set(schemas["Observation"]["properties"])


def test_ac19_classification_case(service, openapi_contract):
    report, = run(service, "classification", openapi_contract)
    declared(openapi_contract, report)
    classifications = {row["edge"]["dataset"]["name"]: row["classification"] for row in report["rows"]}
    documented(openapi_contract, "Classification", *classifications.values())
    assert {name: (item.get("label"), item["source"]) for name, item in classifications.items()} == {
        "crm.public.orders": ("restricted", "override"), "crm.public.customer": ("confidential", "override"),
        "crm.public.invoices": ("internal", "contract"), "crm.public.notes": (None, "none"),
    }
    customer = classifications["crm.public.customer"]
    # The override applies with its provenance. The contract still says restricted.
    assert (customer["override"]["subject"], customer["override"]["reason"]) == ("classifier", "Emails are hashed")
    assert [(item["dataset"], item["label"]) for item in customer["contracts"]] == [("customers", "restricted")]
    # The event's claim is recorded and checked, and leaves the classification as it was.
    claim, = report["rows"][1]["classificationClaims"]
    documented(openapi_contract, "ClassificationClaim", claim)
    assert (claim["label"], claim["source"], claim["status"], claim["classification"]) == (
        "public", "INTEGRATION", "differs", "confidential")
    assert report["classificationScale"]["labels"] == ["public", "internal", "confidential", "restricted"]
    assert "offListLabels" not in report


def test_ac20_contract_adoption_case(service, openapi_contract):
    report, = run(service, "contract-adoption", openapi_contract)
    declared(openapi_contract, report)
    response = service.request("GET", "/api/v1/contracts/adoption", params={
        "providerId": "store://crm", "type": "ODCS", "id": "crm-customer", "at": report["reportEnd"],
        "since": "2026-11-23T09:00:00Z", "minCheckpoint": report["checkpoint"]})
    assert response.status_code == 200, response.text
    view = response.json()
    documented(openapi_contract, "ContractAdoption", view)

    # The two consumers left on the superseded version, and the one that moved past it.
    assert [(item["consumerId"], item["pin"], item["status"], item["versionLag"]) for item in view["consumers"]] == [
        ("app://billing", {"version": "2.1.0"}, "superseded", True),
        ("app://finance", {"version": "2.1.0"}, "superseded", True),
        ("app://marketing", {"version": "2.2.0"}, "current", False),
    ]
    assert [(item["at"], item["change"], item.get("consumerId")) for item in view["changes"]] == [
        ("2026-11-23T10:00:00Z", "started", "app://billing"), ("2026-11-23T10:00:00Z", "started", "app://finance"),
        ("2026-11-23T10:00:00Z", "started", "app://marketing"), ("2026-11-23T10:30:00Z", "amended", "app://marketing"),
        ("2026-11-23T11:00:00Z", "superseded", None),
    ]
    # The view agrees with the report's version-lag findings.
    lagging = {row["activeAgreement"]["agreementId"] for row in report["rows"] if "version_lag" in row["findings"]}
    assert lagging == {item["agreement"]["agreementId"] for item in view["consumers"] if item["versionLag"]} == {
        "crm-billing", "crm-finance"}
    _component_validator(openapi_contract, "Report").validate(report)
