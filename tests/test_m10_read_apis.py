"""M10 step 1: the reads the browser interface needs, and finding counts on report documents."""

from datetime import datetime
import json

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage import cli, query
from glineage.reconciliation import FINDING_ORDER
from test_api_and_conformance import _component_validator
from test_m1_service import END, REPORT, Harness, authentication, endpoint, mapping, register_source
from test_m2_service import declare, issue, proposal, submit, transition
from test_m3_service import CONSUMER, JOBS, NAMESPACE, PROVIDER, configure, data, event, ingest, output


pytestmark = pytest.mark.integration
REPORTING = "app://reporting"
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["test-team"]},
    "issuer": {"permissions": ["report:issue"]},
}


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        configure(harness)
        harness.advance()
        yield harness


def read(service, path, actor="reader", expect=200, **params):
    response = service.request("GET", path, actor, params=params)
    assert response.status_code == expect, response.text
    return response.json()


def selecting(name):
    return [{"namespace": NAMESPACE, "name": name}]


def page_schema(openapi_contract, path):
    return openapi_contract["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]


def validate(openapi_contract, path, document):
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    from conftest import OPENAPI_PATH
    from test_api_and_conformance import CASE_SCHEMA

    uri = OPENAPI_PATH.as_uri()
    registry = Registry().with_resource(uri, Resource.from_contents({"$schema": CASE_SCHEMA["$schema"], **openapi_contract}))
    schema = {"$schema": CASE_SCHEMA["$schema"], **json.loads(json.dumps(page_schema(openapi_contract, path)).replace(
        '"#/components', f'"{uri}#/components'))}
    Draft202012Validator(schema, registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(document)


def counted(report):
    """Finding counts worked out by hand from a report document."""
    results = [*report["rows"], *report.get("agreementFindings", [])]
    return ({code: sum(code in item["findings"] for item in results) for code in FINDING_ORDER},
            {code: sum(item["primary"] == code for item in results) for code in FINDING_ORDER})


def test_the_session_names_the_principal_and_its_grants(service, openapi_contract):
    session = read(service, "/api/v1/session", "producer")
    _component_validator(openapi_contract, "Session").validate(session)
    assert session == {"subject": "producer", "permissions": ["ingest:write"], "partyIds": [], "sourceId": "airflow-fixture",
                       "developmentSignIn": True}
    assert read(service, "/api/v1/session", "provider")["partyIds"] == ["test-team"]
    response = service.client.get("/api/v1/session")
    assert (response.status_code, response.json()["code"]) == (401, "invalid_credentials")


def test_reports_list_newest_first_with_counts_equal_to_each_document(service, openapi_contract, monkeypatch):
    declare(service, selectors=selecting("crm.customer"))
    ingest(service, event(inputs=[data("crm.customer"), data("crm.order")]))
    service.advance()
    issued = []
    for minute, values in enumerate(({"reportEnd": "2026-11-23T11:30:00Z"}, {}, {"environment": "staging"})):
        # Each issuance a minute after the last, so newest first has one order.
        service.time = service.time.replace(minute=minute + 1)
        issued.append(issue(service, **values))

    listed = read(service, "/api/v1/reports")
    validate(openapi_contract, "/api/v1/reports", listed)
    assert [item["reportId"] for item in listed["items"]] == [item["reportId"] for item in reversed(issued)]
    for item in listed["items"]:
        document = read(service, f"/api/v1/reports/{item['reportId']}")
        # The list, the report and a count by hand agree.
        assert item["findingCounts"] == document["findingCounts"]
        assert (document["findingCounts"]["byCode"], document["findingCounts"]["byPrimary"]) == counted(document)
        assert (item["reportEnd"], item["ruleVersion"], item["issuedBy"]) == (
            document["reportEnd"], document["ruleVersion"], "issuer")
    production = read(service, "/api/v1/reports", environment="production", reportEnd="2026-11-23T12:00:00+00:00")
    assert [item["reportId"] for item in production["items"]] == [issued[1]["reportId"]]
    counts = production["items"][0]["findingCounts"]
    assert (counts["rows"], counts["byPrimary"]["undeclared_flow"], counts["byPrimary"]["governed_flow"]) == (2, 1, 1)

    # Counts describe the whole report, whatever finding filter a read applies.
    filtered = read(service, f"/api/v1/reports/{issued[1]['reportId']}", finding="governed_flow")
    assert len(filtered["rows"]) == 1 and filtered["findingCounts"] == counts
    preview = service.request("POST", REPORT, params={"finding": "governed_flow"}, json={"reportEnd": END}).json()
    assert preview["findingCounts"] == counts
    # Issued reports keep the document as evaluated. Counts are added when served.
    with psycopg.connect(service.dsn) as connection:
        assert all("findingCounts" not in row[0] for row in connection.execute("SELECT data FROM issued_report"))

    monkeypatch.setattr(query, "_PAGE_SIZE", 2)
    first = read(service, "/api/v1/reports")
    second = read(service, "/api/v1/reports", cursor=first["cursor"])
    assert [item["reportId"] for item in first["items"] + second["items"]] == [item["reportId"] for item in reversed(issued)]
    assert "cursor" not in second
    # A cursor belongs to the filters it was issued for.
    refused = service.request("GET", "/api/v1/reports", params={"cursor": first["cursor"], "environment": "production"})
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_cursor")
    assert read(service, "/api/v1/reports", "producer", expect=403)["code"] == "forbidden"
    assert read(service, "/api/v1/reports", expect=422, reportEnd="noon")["code"] == "invalid_report_window"


def test_agreements_list_each_agreements_status_at_a_time(service, openapi_contract, monkeypatch):
    service.register("register_endpoint", endpoint(REPORTING, "application"))
    declare(service, "active", selectors=selecting("crm.customer"))
    submit(service, "propose_agreement", proposal("proposed", selectors=selecting("crm.order")))
    declare(service, "ended", selectors=selecting("crm.account"))
    submit(service, "terminate_agreement", transition("ended", at="2026-11-23T11:00:00Z"))
    declare(service, "later", at="2026-11-23T10:00:00Z", selectors=selecting("crm.ledger"), consumerId=REPORTING,
            validFrom="2026-11-24T00:00:00Z")
    service.advance()

    listed = read(service, "/api/v1/agreements")
    validate(openapi_contract, "/api/v1/agreements", listed)
    assert [(item["agreementId"], item["status"], item["revision"]["revisionId"]) for item in listed["items"]] == [
        ("active", "active", "v1"), ("ended", "terminated", "v1"), ("later", "scheduled", "v1"), ("proposed", "proposed", "v1")]
    # A closure names the status it closed the revision with, as the contract's AgreementClosure says.
    ended = next(item for item in listed["items"] if item["agreementId"] == "ended")
    assert [(closure["status"], closure["effectiveAt"]) for closure in ended["revision"]["closures"]] == [
        ("terminated", "2026-11-23T11:00:00Z")]
    earlier = read(service, "/api/v1/agreements", at="2026-11-23T10:30:00Z")
    assert {item["agreementId"]: item["status"] for item in earlier["items"]}["ended"] == "active"
    assert [item["agreementId"] for item in read(service, "/api/v1/agreements", status="active")["items"]] == ["active"]
    assert [item["agreementId"] for item in read(service, "/api/v1/agreements", consumerId=REPORTING)["items"]] == ["later"]
    # Endpoints follow aliases.
    service.register("register_endpoint", endpoint("store://crm-warehouse"))
    service.register("set_alias", {"fromEndpointId": PROVIDER, "toEndpointId": "store://crm-warehouse"})
    service.advance()
    aliased = read(service, "/api/v1/agreements", providerId=PROVIDER)
    assert len(aliased["items"]) == 4 and {item["providerId"] for item in aliased["items"]} == {"store://crm-warehouse"}

    monkeypatch.setattr(query, "_PAGE_SIZE", 2)
    first = read(service, "/api/v1/agreements")
    # The cursor carries the first page's time, so the next page continues it after the clock moves on. Read now,
    # the later agreement would be active.
    service.time = datetime.fromisoformat("2026-11-24T12:00:00Z")
    second = read(service, "/api/v1/agreements", cursor=first["cursor"])
    assert [item["agreementId"] for item in first["items"] + second["items"]] == ["active", "ended", "later", "proposed"]
    assert second["at"] == first["at"] and [item["status"] for item in second["items"]] == ["scheduled", "proposed"]
    assert [item["agreementId"] for item in read(service, "/api/v1/agreements", status="active")["items"]] == ["active", "later"]
    assert read(service, "/api/v1/agreements", expect=422, cursor=first["cursor"], at="2026-11-24T12:00:00Z")["code"] == (
        "invalid_cursor")
    assert service.request("GET", "/api/v1/agreements", params={"status": "pending"}).status_code == 422
    assert read(service, "/api/v1/agreements", expect=422, at="noon")["code"] == "invalid_time"


def test_a_neighbourhood_lists_an_endpoints_edges_in_and_out(service, openapi_contract, monkeypatch):
    service.register("register_endpoint", endpoint(REPORTING, "application"))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "billing.*", CONSUMER))
    service.register("register_mapping", mapping("job", JOBS, "reporting", REPORTING))
    ingest(service, event(inputs=[data("crm.customer"), data("crm.order")], outputs=[output("billing.invoice")]))
    ingest(service, event(job="reporting", inputs=[data("billing.invoice")]))
    service.advance()

    neighbourhood = read(service, "/api/v1/neighbourhood", endpointId=CONSUMER)
    validate(openapi_contract, "/api/v1/neighbourhood", neighbourhood)
    assert neighbourhood["endpoint"]["endpointId"] == CONSUMER
    assert sorted((item["direction"], item["providerId"], item["consumerId"], item["dataset"]["name"])
                  for item in neighbourhood["edges"]) == [
        ("incoming", PROVIDER, CONSUMER, "crm.customer"), ("incoming", PROVIDER, CONSUMER, "crm.order"),
        ("outgoing", CONSUMER, REPORTING, "billing.invoice")]

    monkeypatch.setattr(query, "_PAGE_SIZE", 2)
    first = read(service, "/api/v1/neighbourhood", endpointId=CONSUMER)
    second = read(service, "/api/v1/neighbourhood", endpointId=CONSUMER, cursor=first["cursor"])
    assert len(first["edges"]) + len(second["edges"]) == 3 and "cursor" not in second
    refused = service.request("GET", "/api/v1/neighbourhood", params={"endpointId": PROVIDER, "cursor": first["cursor"]})
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_cursor")
    assert read(service, "/api/v1/neighbourhood", expect=404, endpointId="app://nowhere")["code"] == "endpoint_not_found"


@pytest.mark.parametrize("path,params", [("/api/v1/reports", {}), ("/api/v1/agreements", {}),
                                         ("/api/v1/neighbourhood", {"endpointId": CONSUMER})])
def test_each_read_waits_for_its_checkpoint(service, path, params):
    response = service.request("GET", path, params={**params, "minCheckpoint": 10_000})
    assert (response.status_code, response.json()["status"]) == (202, "pending")


def test_the_cli_lists_and_shows_the_new_reads(service, tmp_path, monkeypatch, capsys):
    declare(service, "active", selectors=selecting("crm.customer"))
    ingest(service, event(inputs=[data("crm.customer")]))
    service.advance()
    issue(service)
    documents = {"/api/v1/session": read(service, "/api/v1/session"), "/api/v1/reports": read(service, "/api/v1/reports"),
                 "/api/v1/agreements": read(service, "/api/v1/agreements"),
                 "/api/v1/neighbourhood": read(service, "/api/v1/neighbourhood", endpointId=CONSUMER)}
    sent = []

    def request(url, token, method, path, raw, wait, *, local_auth):
        sent.append(path)
        return 200, documents[path.split("?")[0]]

    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"mode": "development", "principals": {"reader": {}},
                                "tokens": {"test-reader-token-for-cli-only": "reader"}}))
    monkeypatch.setattr(cli, "_call", request)
    base = ["--url", "http://127.0.0.1:8000", "--auth-file", str(auth), "--principal", "reader"]
    for arguments in (["session", "show"], ["report", "list", "--environment", "production"],
                      ["agreement", "list", "--status", "active"], ["graph", "neighbourhood", CONSUMER]):
        assert cli.main([*base, *arguments]) == 0
    assert sent == ["/api/v1/session", "/api/v1/reports?environment=production", "/api/v1/agreements?status=active",
                    "/api/v1/neighbourhood?endpointId=app%3A%2F%2Fbilling"]
    output = capsys.readouterr().out.splitlines()
    assert output[0] == "Signed in as reader: graph:read"
    assert output[2].endswith("issued " + documents["/api/v1/reports"]["items"][0]["issuedAt"] + " by issuer  1 governed_flow")
    assert output[4] == f"active  {PROVIDER} → {CONSUMER}  active  revision v1 of 1"
    assert output[5:] == [f"{CONSUMER} (production) at checkpoint {documents['/api/v1/neighbourhood']['checkpoint']}",
                          f"  ← {PROVIDER}  {NAMESPACE} / crm.customer"]
