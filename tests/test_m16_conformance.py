"""M16 step 4: the harvested consumer case, in case format 2, run through HTTP (AC-38).

The case's ingest and coverage steps are the requests the file harvester makes when it reads
conformance/harvest-access.jsonl, so the case changes whenever the kit's events would. A dashboard that emits no
lineage reads two columns of a dataset its agreement covers, then a third it doesn't permit.
"""

from datetime import datetime
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from conftest import CONFORMANCE
from glineage.harvest import Config, Harvester
from glineage.harvest.file import FilePlatform
from harvest_support import principals
from test_m1_service import LINEAGE, REGISTRY, REPORT, Harness


CASE = CONFORMANCE / "harvested-consumer.case.json"
COVERAGE = "/api/v1/coverage/commands"
DASHBOARD = "report://finance-dashboard"


def case():
    return json.loads(CASE.read_text(encoding="utf-8"))


def harvest(tmp_path):
    """The requests the file harvester makes at the case's harvest time, against a service that receives them all."""
    sent = []

    def call(method, path, raw=None):
        sent.append((path, json.loads(raw)))
        return 201, {"receiptId": str(uuid4()), "checkpoint": len(sent), "receivedAt": "2026-11-23T10:20:00Z"}

    config = Config.from_document({"kind": "file", "scopeId": "warehouse-reads", "namespace": "harvest://acme-analytics",
                                   "start": "2026-11-23T08:00:00Z", "state": str(tmp_path / "state.json"),
                                   "platform": {"path": "harvest-access.jsonl"}}, base=CONFORMANCE)
    clock = datetime.fromisoformat("2026-11-23T10:20:00+00:00")
    Harvester(config, FilePlatform(config.platform, CONFORMANCE), call, clock=lambda: clock).poll()
    return sent


def test_the_case_s_steps_are_the_file_harvester_s_requests(tmp_path):
    document = case()
    assert document["version"] == 2
    stated = [({"ingest": LINEAGE, "coverage": COVERAGE}[step["op"]], step["payload"]) for step in document["steps"]
              if step["op"] in ("ingest", "coverage")]
    sent = harvest(tmp_path)
    # Only the heartbeat's command ID differs: the kit gives each heartbeat a fresh one.
    assert sent[0][1]["kind"] == "heartbeat" and stated[0][1]["kind"] == "heartbeat"
    assert [item for item in sent[1:]] == stated[1:]
    assert {payload.get("kind") or payload["eventType"] for _, payload in stated} == {"heartbeat", "checkpoint",
                                                                                     "COMPLETE"}


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, principals())
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


def head(service):
    with psycopg.connect(service.dsn) as connection:
        return connection.execute("SELECT position FROM ledger_head").fetchone()[0]


def replay(service):
    paths = {"registry": REGISTRY, "ingest": LINEAGE, "coverage": COVERAGE, "preview": REPORT}
    for step in case()["steps"]:
        service.time = datetime.fromisoformat(step["at"])
        if step["op"] == "preview":
            service.advance()
        response = service.request("POST", paths[step["op"]], step["actor"], json=step["payload"])
        assert response.status_code == step["expect"]["status"], response.text
        body = response.json()
        assert body.get("checkpoint", head(service)) == step["expect"]["checkpoint"]
    return step, body


@pytest.mark.integration
def test_the_case_gives_its_report_with_a_harvested_consumer(service, openapi_contract):
    step, report = replay(service)
    expected = step["expect"]["report"]
    assert [{"edge": {key: row["edge"][key] for key in ("providerId", "consumerId", "dataset")},
             "primary": row["primary"]} for row in report["rows"]] == expected["rows"]
    assert sum(len(row["observations"]) for row in report["rows"]) == expected["observationCount"]
    assert {group: {key: report["coverage"][group][key] for key in counts}
            for group, counts in expected["coverage"].items()} == expected["coverage"]
    assert expected["coverage"]["edges"]["harvested"] == 1
    governed = next(row for row in report["rows"] if row["edge"]["consumerId"] == DASHBOARD
                    and row["edge"]["dataset"]["name"] == "CRM.PUBLIC.CUSTOMER")
    assert governed["coverage"]["level"] == "harvested"
    assert governed["coverage"]["scopeId"] == "warehouse-reads"
    # The attribute check reads the columns the input schema shows the dashboard read.
    detail = next(item for item in governed["findingDetails"] if item["code"] == "out_of_scope_attributes")
    assert "EMAIL" in json.dumps(detail) and "SEGMENT" not in json.dumps(detail.get("attributes", []))
    assert sorted(item.get("readCount") for item in governed["observations"]) == [1, 2]
