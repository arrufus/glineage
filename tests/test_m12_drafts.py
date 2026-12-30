"""M12 step 3: agreement drafts from a report's undeclared flows, proposals that cite them, and pending proposals."""

from copy import deepcopy
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
import yaml

from conftest import OPENAPI_PATH
from glineage.contracts import FACET_SCHEMA
from glineage.drafts import _attributes, draft_id
from test_api_and_conformance import _component_validator
from test_m1_service import END, REGISTRY, Harness, authentication, endpoint, register_source
from test_m2_service import CONSUMER, CUSTOMER, NAMESPACE, PROVIDER, command, get_report, issue, transition
from test_m3_service import facet, rebuild
from test_m7_projection import _configure
from test_m8_schema_checks import CUSTOMER_ID, EMAIL, SCHEMA, STATISTICS, field, register, register_other


pytestmark = pytest.mark.integration
DRAFTS = "/api/v1/discovery/agreements"
REPORT = "/api/v1/reports/preview"
LINEAGE = "https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json"
REPORTING = "app://reporting"
OBSERVED = {"namespace": NAMESPACE, "name": CUSTOMER}
EDGE = {"providerId": PROVIDER, "consumerId": CONSUMER, "dataset": OBSERVED}
_CONTRACT = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
_DRAFTS = _component_validator(_CONTRACT, "AgreementDrafts")
_REPORT = _component_validator(_CONTRACT, "Report")
_REVISION = _component_validator(_CONTRACT, "AgreementRevision")
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
    "consumer": {"permissions": ["agreement:write"], "partyIds": ["billing-team"]},
    "issuer": {"permissions": ["report:issue"]},
    "maintainer": {"permissions": ["projection:rebuild"]},
    "outsider": {"permissions": ["diagnostics:read"]},
}


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        _configure(harness)
        # The consumer's job writes invoices on its own endpoint, so their lineage shows what it read.
        harness.register("register_mapping", {"entityKind": "dataset", "namespace": NAMESPACE, "name": "billing.*",
                                              "endpointId": CONSUMER})
        harness.advance()
        yield harness


def deliver(service, airflow_events, hour, *, rows=None, size=None, period=None, lineage=None, schema=None):
    """Ingest one run of the Airflow fixture reading the customer table at an hour of 23 November."""
    updates = deepcopy(airflow_events)
    run = str(uuid4())
    for update in updates:
        update["run"]["runId"] = run
        update["eventTime"] = f"2026-11-23T{hour:02d}:00:00Z"
    item = updates[0]["inputs"][0]
    if schema is not None:
        item["facets"]["schema"] = facet(SCHEMA, fields=list(schema))
    statistics = {key: value for key, value in (("rowCount", rows), ("size", size)) if value is not None}
    if statistics:
        item["inputFacets"] = {"inputStatistics": facet(STATISTICS, **statistics)}
    if period:
        share = facet(f"{FACET_SCHEMA['$id']}#/$defs/GlineageShareInputDatasetFacet", purpose="billing",
                      period={"start": period[0], "end": period[1]})
        item.setdefault("inputFacets", {})["glineage_share"] = share
    if lineage is not None:
        fields = {"total": {"inputFields": [{**OBSERVED, "field": name, "transformations": [{"type": "DIRECT"}]}
                                            for name in lineage]}}
        updates[-1]["outputs"] = [{"namespace": NAMESPACE, "name": "billing.invoice",
                                   "facets": {"columnLineage": facet(LINEAGE, fields=fields, dataset=[])}}]
    receipts = []
    for update in updates:
        response = service.ingest(update)
        assert response.status_code == 201, response.text
        receipts.append(response.json()["receiptId"])
    return receipts


def drafts(service, actor="reader", expected=200, **body):
    service.advance()
    response = service.request("POST", DRAFTS, actor, json=body)
    assert response.status_code == expected, response.text
    result = response.json()
    if expected == 200:
        _DRAFTS.validate(result)
    return result


def only_draft(service, **body):
    result = drafts(service, **body)
    assert len(result["drafts"]) == 1
    return result["drafts"][0]


def preview(service):
    service.advance()
    response = service.request("POST", REPORT, json={"reportEnd": END})
    assert response.status_code == 200, response.text
    _REPORT.validate(response.json())
    return response.json()


def propose(service, data, actor="consumer", expected=201, command_id=None):
    response = service.request("POST", REGISTRY, actor, json=command("propose_agreement", data, command_id))
    assert response.status_code == expected, response.text
    return response.json()


def issued(service):
    service.advance()
    return get_report(service, issue(service))


def from_draft(item, report, purpose="invoicing"):
    return {**item["proposal"], "purpose": purpose,
            "origin": {"kind": "evidence", "reportId": report["reportId"], "draftId": item["draftId"]}}


def test_each_term_from_five_deliveries_and_none_from_four(service, airflow_events):
    for hour, rows in zip(range(5, 9), (90, 120, 100, 110), strict=True):
        deliver(service, airflow_events, hour, rows=rows)
    four = only_draft(service, preview={"reportEnd": END})
    assert four["draftId"] == draft_id(EDGE) and four["edge"]["providerId"] == PROVIDER
    assert four["observations"] == 4
    assert four["proposal"] == {
        "agreementId": four["proposal"]["agreementId"], "revisionId": four["proposal"]["revisionId"],
        "providerId": PROVIDER, "consumerId": CONSUMER, "selectors": [OBSERVED], "validFrom": "2026-11-23T05:00:00Z",
    }
    assert four["terms"]["cadenceSeconds"] == {"status": "left_out", "reasonCode": "too_few_deliveries",
                                               "deliveries": 4, "minimum": 5}
    assert four["terms"]["volumeLimits"] == {"status": "left_out", "reasonCode": "too_few_measurements",
                                             "measurements": 4, "otherBases": 0, "minimum": 5}
    assert four["terms"]["permittedAttributes"]["reasonCode"] == "no_column_evidence"
    assert four["terms"]["contractRefs"] == {"status": "left_out", "reasonCode": "no_describing_contract"}
    assert four["terms"]["purpose"] == {"status": "left_out", "reasonCode": "written_by_a_person"}

    receipts = deliver(service, airflow_events, 9, rows=80)
    five = only_draft(service, preview={"reportEnd": END})
    assert five["proposal"]["cadenceSeconds"] == 3600
    assert five["terms"]["cadenceSeconds"] == {
        "status": "drafted", "basis": "median_gap", "deliveries": 5, "gaps": 4, "medianSeconds": 3600,
        "tolerance": 0.2, "maximumSeconds": 4320, "gapsOutsideTolerance": [],
    }
    assert five["proposal"]["volumeLimits"] == {"unit": "rows", "basis": "delivery", "min": 80, "max": 120}
    assert five["terms"]["volumeLimits"]["measurements"] == 5
    assert five["terms"]["volumeLimits"]["measurementReceipts"][-1] == receipts[0]
    assert five["proposal"]["agreementId"] == four["proposal"]["agreementId"], "the agreement ID comes from the edge"
    assert five["proposal"]["revisionId"] != four["proposal"]["revisionId"], "the revision ID comes from the terms"
    assert "purpose" not in five["proposal"]


def test_a_gap_the_tolerance_would_not_admit_is_listed_and_the_median_ignores_it(service, airflow_events):
    for hour in (3, 4, 5, 6, 9, 10):
        deliver(service, airflow_events, hour)
    item = only_draft(service, preview={"reportEnd": END})
    assert item["proposal"]["cadenceSeconds"] == 3600
    assert item["terms"]["cadenceSeconds"]["gapsOutsideTolerance"] == [{
        "interval": {"start": "2026-11-23T06:00:00Z", "end": "2026-11-23T09:00:00Z"}, "elapsedSeconds": 10800,
    }]


def test_a_median_between_two_gaps_rounds_up_to_a_whole_second(service, airflow_events):
    for at in ("05:00:00", "05:00:01", "05:00:03", "05:00:06", "05:00:10", "05:00:15"):
        updates = deepcopy(airflow_events)
        run = str(uuid4())
        for update in updates:
            update["run"]["runId"], update["eventTime"] = run, f"2026-11-23T{at}.5Z"
            assert service.ingest(update).status_code == 201
    item = only_draft(service, preview={"reportEnd": END})
    # Gaps of 1, 2, 3, 4 and 5 seconds, and 3 is the median. Rounding up keeps a fractional median admitted.
    assert item["terms"]["cadenceSeconds"]["medianSeconds"] == 3
    assert item["proposal"]["cadenceSeconds"] == 3


def test_bytes_when_a_measurement_lacks_rows_and_other_bases_do_not_count(service, airflow_events):
    for hour in range(4, 9):
        deliver(service, airflow_events, hour, rows=100, size=1000 + hour)
    deliver(service, airflow_events, 9, size=2000)
    deliver(service, airflow_events, 10, rows=5, period=("2026-11-23T09:00:00Z", "2026-11-23T10:00:00Z"))
    item = only_draft(service, preview={"reportEnd": END})
    assert item["proposal"]["volumeLimits"] == {"unit": "bytes", "basis": "delivery", "min": 1004, "max": 2000}
    assert item["terms"]["volumeLimits"]["measurements"] == 6
    assert item["terms"]["volumeLimits"]["otherBases"] == 1


def test_attributes_from_column_lineage_and_from_a_flagged_sources_input_schema(service, airflow_events):
    deliver(service, airflow_events, 5, lineage=["customer_id", "email"])
    deliver(service, airflow_events, 6, lineage=["customer_id", "region"])
    deliver(service, airflow_events, 7, schema=[field("customer_id", "bigint"), field("phone", "text")])
    item = only_draft(service, preview={"reportEnd": END})
    assert item["proposal"]["permittedAttributes"] == ["customer_id", "email", "region"]
    terms = item["terms"]["permittedAttributes"]
    assert terms["bases"] == ["columnLineage"] and terms["observationsWithout"] == 1
    assert [attribute["name"] for attribute in terms["attributes"]] == ["customer_id", "email", "region"]

    # Once its source says input schemas show only the columns read, the schema counts as M8 counts it.
    register_source(service, inputSchemaShowsColumnsRead=True)
    item = only_draft(service, preview={"reportEnd": END})
    assert item["proposal"]["permittedAttributes"] == ["customer_id", "email", "phone", "region"]
    assert item["terms"]["permittedAttributes"]["bases"] == ["columnLineage", "inputSchema"]
    assert item["terms"]["permittedAttributes"]["observationsWithout"] == 0


def test_lineage_that_may_not_trace_every_field_marks_the_drafted_attributes():
    observation = lambda evidence: {"data": {"originDatasets": [], "columnEvidence": evidence}}  # noqa: E731
    complete = observation({"attributes": [{"name": "customer_id", "receipts": ["lineage-1"]}]})
    names, term = _attributes([complete], NAMESPACE, CUSTOMER, set())
    assert names == ["customer_id"] and term["bases"] == ["columnLineage"] and "lineageIncomplete" not in term

    # One observation whose transit leg can't trace every field is enough: the list may be short.
    partial = observation({"attributes": [{"name": "email", "receipts": ["lineage-2"]}], "lineageIncomplete": True})
    names, term = _attributes([complete, partial], NAMESPACE, CUSTOMER, set())
    assert names == ["customer_id", "email"] and term["lineageIncomplete"] is True


def test_contracts_by_derived_identity_and_through_another_agreements_mapping(service, airflow_events):
    deliver(service, airflow_events, 5)
    contract = register(service, "2.1.0", CUSTOMER_ID, EMAIL)
    register(service, "2.2.0", CUSTOMER_ID)
    item = only_draft(service, preview={"reportEnd": END})
    assert item["proposal"]["contractRefs"] == [{"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.2.0"}]
    assert item["terms"]["contractRefs"]["contracts"][0]["receiptId"] != contract["receiptId"]

    # A contract whose dataset another activated agreement of the provider's maps to the observed dataset.
    register_other(service, "crm-extract", {"name": "extract", "properties": []})
    service.register("register_endpoint", endpoint(REPORTING, "application", partyId="crm-team"))
    mapped = {"agreementId": "reporting", "revisionId": "v1", "providerId": PROVIDER, "consumerId": REPORTING,
              "purpose": "reporting", "selectors": [OBSERVED], "validFrom": "2026-11-01T00:00:00Z",
              "contractRefs": [{"type": "GLINEAGE-TEST", "id": "crm-extract", "version": "1.0.0", "datasets": [
                  {"contractDataset": "extract", **OBSERVED}]}]}
    propose(service, mapped, actor="provider")
    activation = command("activate_agreement", transition("reporting", "v1", "2026-11-01T00:00:00Z"))
    assert service.request("POST", REGISTRY, "provider", json=activation).status_code == 201
    item = only_draft(service, preview={"reportEnd": END})
    assert item["proposal"]["contractRefs"] == [
        {"type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.2.0"},
        {"type": "GLINEAGE-TEST", "id": "crm-extract", "version": "1.0.0",
         "datasets": [{"contractDataset": "extract", **OBSERVED}]},
    ]
    # The drafted mapping is one the registry accepts.
    report = issued(service)
    item = only_draft(service, reportId=report["reportId"])
    propose(service, from_draft(item, report))


def test_a_proposal_from_a_draft_changes_no_finding_and_activation_governs_the_flow(service, airflow_events):
    for hour in range(7, 12):
        deliver(service, airflow_events, hour, rows=100)
    report = issued(service)
    result = drafts(service, reportId=report["reportId"])
    assert result["proposable"] is True and result["reportId"] == report["reportId"]
    assert result["reportCheckpoint"] == report["checkpoint"]
    item, = result["drafts"]
    before = preview(service)["rows"][0]
    assert before["findings"] == ["undeclared_flow"] and "pendingProposals" not in before

    receipt = propose(service, from_draft(item, report))
    after = preview(service)["rows"][0]
    assert after["findings"] == before["findings"] and after["findingDetails"] == before["findingDetails"]
    assert after["pendingProposals"] == [{
        "agreementId": item["proposal"]["agreementId"], "revisionId": item["proposal"]["revisionId"],
        "proposalReceiptId": receipt["receiptId"], "proposedAt": receipt["receivedAt"], "partyIds": ["billing-team"],
        "origin": {"kind": "evidence", "reportId": report["reportId"], "draftId": item["draftId"]},
    }]

    history = service.request("GET", f"/api/v1/agreements/{item['proposal']['agreementId']}").json()
    revision, = history["revisions"]
    _REVISION.validate(revision)
    assert revision["status"] == "proposed" and revision["purpose"] == "invoicing"
    assert revision["origin"] == {"kind": "evidence", "reportId": report["reportId"], "draftId": item["draftId"],
                                  "draft": {"proposal": item["proposal"], "terms": item["terms"]}}

    activation = command("activate_agreement", transition(item["proposal"]["agreementId"],
                                                          item["proposal"]["revisionId"], item["proposal"]["validFrom"]))
    assert service.request("POST", REGISTRY, "provider", json=activation).status_code == 201
    governed = preview(service)["rows"][0]
    assert governed["primary"] == "governed_flow" and "pendingProposals" not in governed
    assert governed["activeAgreement"]["origin"] == {"kind": "evidence", "reportId": report["reportId"],
                                                     "draftId": item["draftId"]}
    assert [check["status"] for check in governed["volumeChecks"]] == ["within_tolerance"]
    # The report issued before the proposal is unchanged.
    assert get_report(service, report) == report


def test_the_registry_keeps_its_own_draft_whatever_the_proposer_changed(service, airflow_events):
    for hour in range(5, 10):
        deliver(service, airflow_events, hour, rows=100)
    report = issued(service)
    item = only_draft(service, reportId=report["reportId"])
    changed = {**from_draft(item, report), "cadenceSeconds": 7200, "revisionId": "steward-v1"}
    propose(service, changed)
    service.advance()
    revision, = service.request("GET", f"/api/v1/agreements/{item['proposal']['agreementId']}").json()["revisions"]
    assert revision["cadenceSeconds"] == 7200
    assert revision["origin"]["draft"]["proposal"]["cadenceSeconds"] == 3600


def test_origins_must_name_an_undeclared_flow_of_an_issued_report_and_purpose_is_required(service, airflow_events):
    deliver(service, airflow_events, 5)
    report = issued(service)
    item = only_draft(service, reportId=report["reportId"])
    proposal = from_draft(item, report)

    for origin in ({**proposal["origin"], "draftId": "0" * 16}, {**proposal["origin"], "reportId": str(uuid4())},
                   {**proposal["origin"], "reportId": "not-a-report"}):
        refused = propose(service, {**proposal, "origin": origin}, expected=422)
        assert refused["code"] == "draft_not_found" and refused["path"] == "/data/origin"
    # Only the import command records an import origin.
    assert propose(service, {**proposal, "origin": {**proposal["origin"], "kind": "import"}}, expected=422)["code"] == (
        "invalid_request")
    without = {key: value for key, value in proposal.items() if key != "purpose"}
    assert propose(service, without, expected=422)["path"] == "/data/purpose"
    assert propose(service, {**proposal, "purpose": ""}, expected=422)["path"] == "/data/purpose"
    # Either endpoint's party may propose a draft.
    assert service.request("POST", REGISTRY, "provider", json=command("propose_agreement", proposal)).status_code == 201


def test_drafts_read_issued_reports_and_previews_under_graph_read(service, airflow_events):
    deliver(service, airflow_events, 5)
    preview_drafts = drafts(service, preview={"reportEnd": END})
    assert preview_drafts["proposable"] is False and preview_drafts["request"]["reportEnd"] == END
    assert "reportId" not in preview_drafts
    report = issued(service)
    from_report = drafts(service, reportId=report["reportId"], draftIds=[draft_id(EDGE)])
    assert from_report["drafts"][0]["proposal"] == preview_drafts["drafts"][0]["proposal"]
    # Each draft names its endpoints' parties, so a page knows who may propose it and who activates it.
    assert {key: from_report["drafts"][0][key] for key in ("providerPartyId", "consumerPartyId")} == {
        "providerPartyId": "crm-team", "consumerPartyId": "billing-team"}

    assert drafts(service, expected=404, reportId=str(uuid4()))["code"] == "report_not_found"
    missing = drafts(service, expected=404, reportId=report["reportId"], draftIds=["0" * 16])
    assert missing["code"] == "draft_not_found" and missing["draftIds"] == ["0" * 16]
    assert drafts(service, expected=422)["code"] == "invalid_request"
    assert drafts(service, expected=422, reportId=report["reportId"], preview={})["code"] == "invalid_request"
    assert drafts(service, "outsider", expected=403, reportId=report["reportId"])["code"] == "forbidden"
    pending = drafts(service, expected=202, reportId=report["reportId"], minCheckpoint=10**9)
    assert pending["status"] == "pending"


def test_a_rebuild_keeps_drafts_and_pending_proposals(service, airflow_events):
    for hour in range(5, 10):
        deliver(service, airflow_events, hour, rows=100, lineage=["customer_id"])
    report = issued(service)
    item = only_draft(service, reportId=report["reportId"])
    propose(service, from_draft(item, report))
    before = preview(service)["rows"]
    rebuild(service)
    assert only_draft(service, reportId=report["reportId"]) == item
    assert preview(service)["rows"] == before
