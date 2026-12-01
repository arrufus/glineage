"""M10 step 7: the check that holds every API exchange the browser tests record to the OpenAPI contract."""

import importlib
import json
import sys

from conftest import ROOT


def check(tmp_path, *exchanges):
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    log = tmp_path / "exchanges.jsonl"
    log.write_text("".join(json.dumps({"query": [], "request": None, "body": None, **item}) + "\n" for item in exchanges))
    return importlib.import_module("interface_contract").check_log(log)


REPORT_ID = "0b0e9d55-4bd0-4f43-9d6e-8a0e3b3f1b11"
SESSION = {"subject": "reader", "permissions": ["graph:read"], "partyIds": [], "developmentSignIn": True}


def test_documented_exchanges_pass_and_literal_paths_win_over_templates(tmp_path):
    seen, problems = check(
        tmp_path,
        {"method": "GET", "path": "/api/v1/session", "status": 200, "body": SESSION},
        {"method": "POST", "path": "/api/v1/reports/preview", "status": 202, "request": {"minCheckpoint": 3},
         "body": {"status": "pending", "checkpoint": 2, "minCheckpoint": 3}},
        {"method": "GET", "path": f"/api/v1/reports/{REPORT_ID}", "status": 404,
         "body": {"code": "report_not_found", "message": "No such report"}},
    )
    assert problems == []
    assert seen == {"GET /api/v1/session": 1, "POST /api/v1/reports/preview": 1, "GET /api/v1/reports/{id}": 1}


def test_each_kind_of_departure_from_the_contract_is_reported(tmp_path):
    _, problems = check(
        tmp_path,
        {"method": "GET", "path": "/api/v1/nowhere", "status": 200},
        {"method": "GET", "path": "/api/v1/reports", "query": [["colour", "red"]], "status": 200,
         "body": {"checkpoint": 1, "items": []}},
        {"method": "GET", "path": f"/api/v1/reports/{REPORT_ID}", "status": 418},
        {"method": "GET", "path": "/api/v1/session", "status": 200, "body": {**SESSION, "subject": 7}},
        {"method": "POST", "path": "/api/v1/reports/preview", "status": 202, "request": {"reportEnd": "noon"},
         "body": {"status": "pending", "checkpoint": 2, "minCheckpoint": 3}},
    )
    assert problems == [
        "GET /api/v1/nowhere is not a documented operation",
        "GET /api/v1/reports sent the undeclared query parameter colour",
        "GET /api/v1/reports/{id} returned the undeclared status 418",
        "GET /api/v1/session 200 response at /subject: 7 is not of type 'string'",
        "POST /api/v1/reports/preview request at /reportEnd: 'noon' is not a 'date-time'",
    ]
