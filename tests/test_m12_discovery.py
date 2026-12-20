"""M12 step 1: endpoint groups and scope suggestions from evidence."""

from fastapi.testclient import TestClient
import pytest
import yaml

from conftest import OPENAPI_PATH
from glineage.discovery import partition, selector_for, suggested_endpoint_id
from glineage.models import PROVISIONAL_PREFIX
from test_m1_service import Harness, authentication, endpoint, mapping, register_source
from test_m3_service import JOBS, NAMESPACE, data, event, ingest, rebuild
from test_api_and_conformance import _component_validator


ENDPOINTS = "/api/v1/discovery/endpoints"
SCOPES = "/api/v1/discovery/scopes"
_CONTRACT = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
_VALIDATORS = {ENDPOINTS: _component_validator(_CONTRACT, "EndpointGroups"),
               SCOPES: _component_validator(_CONTRACT, "ScopeSuggestions")}
_COMMAND = _component_validator(_CONTRACT, "RegistryCommand")


# Grouping rules


@pytest.mark.parametrize(("names", "expected"), [
    (["crm.public.customers"], "crm.public.customers"),
    (["crm.public.customers", "crm.public.orders"], "crm.public.*"),
    (["crm.public.customers", "crm.audit.log"], "crm.*"),
    (["crm.public", "crm.public.customers"], "crm.*"),
    (["orders", "orders_archive"], "*"),
    (["s3://bucket/a/x.parquet", "s3://bucket/a/y.parquet"], "s3://bucket/a/*"),
])
def test_a_selector_is_the_shared_prefix_cut_after_a_separator(names, expected):
    selector = selector_for(names)
    assert selector == expected
    assert all(name.startswith(selector[:-1]) if selector.endswith("*") else name == selector for name in names)


def test_split_divides_at_the_next_segments_after_the_shared_prefix():
    names = ["crm.public.customers", "crm.public.orders", "crm.audit.log", "crm.audit"]
    assert partition(names, 0) == [sorted(names)]
    assert partition(names, 1) == [["crm.audit"], ["crm.audit.log"], ["crm.public.customers", "crm.public.orders"]]
    assert [selector_for(part) for part in partition(names, 1)] == ["crm.audit", "crm.audit.log", "crm.public.*"]
    assert partition(names, 2) == [[name] for name in sorted(names)]


@pytest.mark.parametrize(("kind", "namespace", "selector", "expected"), [
    ("dataset", "postgresql://crm-db:5432", "crm.public.*", "store://crm-db/crm.public"),
    ("dataset", "postgresql://crm-db:5432", "*", "store://crm-db"),
    ("dataset", "warehouse", "crm.customer", "store://warehouse/crm.customer"),
    ("job", "billing-airflow", "*", "app://billing-airflow"),
    ("job", "billing-airflow", "invoices.*", "app://billing-airflow/invoices"),
])
def test_suggested_endpoint_ids(kind, namespace, selector, expected):
    assert suggested_endpoint_id(kind, namespace, selector) == expected


# Endpoint groups


@pytest.fixture
def service(empty_schema):
    auth = authentication({
        "staging": {"permissions": ["ingest:write"], "sourceId": "staging-airflow"},
        "maintainer": {"permissions": ["projection:rebuild"]},
    })
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        yield harness


def read(service, path=ENDPOINTS, actor="reader", **params):
    response = service.request("GET", path, actor, params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    if path in _VALIDATORS:
        _VALIDATORS[path].validate(body)
    return body


def groups(service, **params):
    return {(group["entityKind"], group["selector"]): group for group in read(service, **params)["groups"]}


def send(service, at, *inputs, job="billing", outputs=(), actor="producer"):
    ingest(service, event(at, job=job, inputs=[data(name) for name in inputs],
                          outputs=[data(name, direction="outputs") for name in outputs]), actor)


def accept(service, group, party="test-team"):
    for command in group["commands"]:
        body = dict(command["data"])
        if command["kind"] == "register_endpoint":
            body["partyId"] = party
        _COMMAND.validate({"version": 1, "commandId": "check", "kind": command["kind"], "data": body})
        service.register(command["kind"], body)
    service.advance()


def unregistered(service):
    endpoints = set()
    for environment in ("production", "staging"):
        page = read(service, "/api/v1/endpoints", environment=environment)
        endpoints |= {item["endpointId"] for item in page["items"] if not item.get("registered")}
    return endpoints


def test_groups_cover_each_unregistered_endpoint_once_with_the_commands_that_register_it(service):
    send(service, "10:00", "crm.customer", "crm.orders", outputs=["finance.ledger"])
    send(service, "11:00", "crm.customer")
    service.advance()

    found = groups(service)
    assert set(found) == {("dataset", "*"), ("job", "billing")}
    datasets = found["dataset", "*"]
    assert datasets["status"] == "suggested"
    assert datasets["namespace"] == NAMESPACE and datasets["environments"] == ["production"]
    assert datasets["endpoint"] == {"endpointId": "store://warehouse", "endpointType": "data_store",
                                    "environment": "production", "registered": False}
    members = {member["name"]: member for member in datasets["members"]}
    assert set(members) == {"crm.customer", "crm.orders", "finance.ledger"}
    assert members["crm.customer"]["observations"] == 2 and members["crm.customer"]["edges"] == 1
    assert members["crm.customer"]["firstEventTime"] == "2026-11-23T10:00:00Z"
    assert members["crm.customer"]["lastEventTime"] == "2026-11-23T11:00:00Z"
    assert all(member["endpointId"].startswith(PROVISIONAL_PREFIX) for member in members.values())

    kinds = [command["kind"] for command in datasets["commands"]]
    assert kinds == ["register_endpoint", "register_mapping", "set_alias", "set_alias", "set_alias"]
    assert "partyId" not in datasets["commands"][0]["data"]
    assert datasets["commands"][1]["data"] == {"entityKind": "dataset", "namespace": NAMESPACE, "name": "*",
                                               "endpointId": "store://warehouse"}
    assert found["job", "billing"]["endpoint"]["endpointId"] == f"app://{JOBS}/billing"
    assert found["job", "billing"]["endpoint"]["endpointType"] == "application"

    covered = [member["endpointId"] for group in found.values() for member in group["members"]]
    assert sorted(covered) == sorted(unregistered(service))
    assert read(service)["groups"] == read(service)["groups"], "group IDs and contents are stable between reads"


def test_accepting_a_group_relinks_earlier_evidence_and_a_rebuild_reproduces_it(service):
    send(service, "10:00", "crm.customer", "crm.orders")
    service.advance()
    found = groups(service)
    accept(service, found["dataset", "crm.*"])
    accept(service, found["job", "billing"])

    assert read(service)["groups"] == []
    edges = read(service, "/api/v1/edges")["items"]
    report = service.report(environment="production")
    providers = {row["edge"]["providerId"] for row in report["rows"]}
    consumers = {row["edge"]["consumerId"] for row in report["rows"]}
    assert providers == {"store://warehouse/crm"} and consumers == {f"app://{JOBS}/billing"}
    assert len(report["rows"]) == 2 and edges

    # A later run resolves through the new mapping, not an alias.
    send(service, "11:00", "crm.customer")
    service.advance()
    assert read(service)["groups"] == []
    before = service.report(environment="production")["rows"]
    rebuild(service)
    assert service.report(environment="production")["rows"] == before
    assert read(service)["groups"] == []


def test_names_a_later_rule_resolves_need_only_aliases_to_that_rule(service):
    send(service, "10:00", "crm.customer", "crm.orders", "finance.ledger")
    service.advance()
    service.register("register_endpoint", endpoint("store://crm"))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", "store://crm"))
    service.advance()

    found = groups(service)
    crm = found["dataset", "crm.*"]
    assert crm["status"] == "aliases_only"
    assert crm["endpoint"]["endpointId"] == "store://crm" and crm["endpoint"]["registered"] is True
    assert [command["kind"] for command in crm["commands"]] == ["set_alias", "set_alias"]
    assert {member["name"] for member in crm["members"]} == {"crm.customer", "crm.orders"}
    assert found["dataset", "finance.ledger"]["status"] == "suggested"

    accept(service, crm)
    assert ("dataset", "crm.*") not in groups(service)


def test_split_and_taken_ids(service):
    service.register("register_endpoint", endpoint("store://warehouse"))
    send(service, "10:00", "crm.customer", "crm.orders", "finance.ledger")
    service.advance()

    assert groups(service)["dataset", "*"]["endpoint"]["endpointId"] == "store://warehouse-2"
    split = groups(service, split=1)
    assert {key for key in split if key[0] == "dataset"} == {("dataset", "crm.*"), ("dataset", "finance.ledger")}
    assert split["dataset", "crm.*"]["endpoint"]["endpointId"] == "store://warehouse/crm"
    response = service.request("GET", ENDPOINTS, params={"split": 9})
    assert response.status_code == 422


def test_names_seen_from_two_environments_are_flagged_until_the_operator_chooses(service):
    register_source(service, "staging-airflow", environment="staging")
    send(service, "10:00", "crm.customer")
    send(service, "10:30", "crm.customer", actor="staging")
    service.advance()

    found = groups(service)
    datasets = found["dataset", "crm.customer"]
    assert datasets["status"] == "flagged" and datasets["reason"]["code"] == "several_environments"
    assert datasets["environments"] == ["production", "staging"]
    assert "environment" not in datasets["endpoint"]
    assert len(datasets["members"]) == 2
    # One rule can't tell environments apart, so a job name seen from both is flagged too.
    jobs = found["job", "billing"]
    assert jobs["status"] == "flagged" and jobs["environments"] == ["production", "staging"]

    staging = read(service, environment="staging")["groups"]
    assert {group["entityKind"] for group in staging} == {"dataset", "job"}
    assert all("staging" in group["environments"] for group in staging)


def test_endpoint_groups_need_graph_read(service):
    assert service.request("GET", ENDPOINTS, "producer").status_code == 403


# Scope suggestions


def refuse(service, job):
    response = service.ingest(event("10:00", job=job, inputs=[data("crm.customer")]))
    assert response.status_code == 403 and response.json()["code"] == "job_out_of_scope", response.text


def suggestions(service, **params):
    body = read(service, SCOPES, "operator", sourceId="airflow-fixture", **params)
    return body, {suggestion["selector"]: suggestion for suggestion in body["suggestions"]}


def test_scope_suggestions_come_from_refusals_the_registration_still_does_not_admit(service):
    register_source(service, jobScopes=[], delegatedEndpointIds=[])
    for job in ("billing", "invoices.daily", "invoices.weekly", "invoices.daily"):
        refuse(service, job)
    service.advance()

    body, found = suggestions(service)
    assert body["registration"]["data"]["jobScopes"] == []
    assert set(found) == {"*"}
    jobs = {job["name"]: job for job in found["*"]["jobs"]}
    assert jobs["invoices.daily"]["refused"] == 2
    assert jobs["billing"]["firstRefusedAt"] == jobs["billing"]["lastRefusedAt"]

    body, found = suggestions(service, split=1)
    assert set(found) == {"billing", "invoices.*"}
    command = found["invoices.*"]["commands"][0]
    assert command["kind"] == "register_source"
    assert command["data"] == {**body["registration"]["data"], "jobScopes": [{"namespace": JOBS, "name": "invoices.*"}]}

    service.register(command["kind"], command["data"])
    service.advance()
    _, found = suggestions(service, split=1)
    assert set(found) == {"billing"}, "accepting one scope leaves the others suggested"
    assert service.ingest(event("12:00", job="invoices.daily", inputs=[data("crm.customer")])).status_code == 201


def test_a_job_admitted_through_its_endpoint_is_not_suggested(service):
    register_source(service, jobScopes=[])
    refuse(service, "billing")
    service.register("register_endpoint", endpoint("app://billing", "application"))
    service.register("register_mapping", mapping("job", JOBS, "billing", "app://billing"))
    register_source(service, jobScopes=[], jobEndpointIds=["app://billing"])
    service.advance()
    assert suggestions(service)[0]["suggestions"] == []


def test_scope_suggestions_need_diagnostics_read_and_a_registered_source(service):
    assert service.request("GET", SCOPES, "reader", params={"sourceId": "airflow-fixture"}).status_code == 403
    missing = service.request("GET", SCOPES, "operator", params={"sourceId": "nobody"})
    assert missing.status_code == 404 and missing.json()["code"] == "source_not_found"
