"""Check a deployed GLineage service for pilot readiness without writing to it.

Set GLINEAGE_OPERATOR_TOKEN to a token with operator:read. Optionally set GLINEAGE_READER_TOKEN (graph:read) and
GLINEAGE_PRODUCER_TOKEN (ingest:write) to confirm that grants separate the roles. Tokens come from the enterprise
issuer the service trusts. The check reads readiness, the served schemas, operator status and monitoring scopes, and
exits nonzero when any check fails.

A monitor attests completeness only after durable receipts when none of its checkpoints is contradicted by a later
delivery. Each contradiction is a late_delivery invalidation in operator status.

For Phase 2, it also checks that the browser interface is served with its Content Security Policy, that the sign-in
page offers the expected providers and no local sign-in, and, with a reader token, that every contract the pilot's
agreements cite is registered and the classification list is set. It reports how many pilot edges the schema and
attribute checks could evaluate, as coverage is reported, without failing on missing evidence.
"""

import argparse
import json
import os
from pathlib import Path
import sys

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from glineage.contracts import FACET_VERSIONS, SCHEMAS  # noqa: E402


ROLE_TOKENS = {"operator": "GLINEAGE_OPERATOR_TOKEN", "reader": "GLINEAGE_READER_TOKEN", "producer": "GLINEAGE_PRODUCER_TOKEN"}


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _contract_checks(check, client, token, environment):
    request = {"environment": environment} if environment else {}
    response = client.post("/api/v1/reports/preview", headers=_bearer(token), json=request)
    if not check("report preview", response.status_code == 200, f"HTTP {response.status_code}"):
        return
    report = response.json()
    scale = report.get("classificationScale")
    check("classification list set", scale is not None, scale["labels"] if scale else "no list, so rows can't rank")
    unregistered = sorted({f"{item['contractRef']['type']} {item['contractRef']['id']}"
                           for row in report["rows"] for item in row.get("schemaChecks", [])
                           if item.get("reasonCode") == "contract_not_registered"})
    check("cited contracts registered", not unregistered, unregistered or "every cited contract is registered")
    rows = [row for row in report["rows"] if row.get("schemaChecks") or row.get("attributeChecks")]
    evaluated = {
        "edgesWithContractChecks": len(rows),
        "schemaEvaluated": sum(any(item["status"] != "unknown" for item in row.get("schemaChecks", [])) for row in rows),
        "attributesEvaluated": sum(any(item["status"] != "unknown" for item in row.get("attributeChecks", []))
                                   for row in rows),
        "unknown": sorted({item["reasonCode"] for row in rows
                           for item in (*row.get("schemaChecks", []), *row.get("attributeChecks", []))
                           if item["status"] == "unknown" and item.get("reasonCode")}),
    }
    # Missing evidence is a finding about the pilot source, not a readiness failure, so this always passes.
    check("contract check coverage", True, evaluated)


def run_checks(client, tokens, expected_scopes=(), sign_in=(), environment=None):
    """Return a list of {check, passed, detail} using an httpx-compatible client bound to the service."""
    results = []

    def check(name, passed, detail):
        results.append({"check": name, "passed": bool(passed), "detail": detail})
        return passed

    ready = client.get("/readyz")
    check("readiness", ready.status_code == 200, ready.json() if ready.content else ready.status_code)

    served = [(f"/spec/facets/{version}/GLineageFacets.json", SCHEMAS.joinpath(f"GLineageFacets-{version}.json"))
              for version in FACET_VERSIONS]
    served.append(("/spec/2-0-2/OpenLineage.json", SCHEMAS.joinpath("vendor", "OpenLineage-2-0-2.json")))
    for path, resource in served:
        response = client.get(path)
        check(f"schema {path}", response.status_code == 200 and response.content == resource.read_bytes(),
              "matches the packaged schema" if response.status_code == 200 else f"HTTP {response.status_code}")

    anonymous = client.get("/api/v1/endpoints")
    check("anonymous reads refused", anonymous.status_code == 401, f"HTTP {anonymous.status_code}")

    page = client.get("/ui/")
    policy = page.headers.get("content-security-policy", "")
    check("interface served with its policy", page.status_code == 200 and "default-src 'none'" in policy,
          f"HTTP {page.status_code}" if page.status_code != 200 else policy or "no Content Security Policy")
    options = client.get("/api/v1/sign-in")
    if check("sign-in options", options.status_code == 200, f"HTTP {options.status_code}"):
        offered = [item["issuer"] for item in options.json()["issuers"]]
        check("no local sign-in", not options.json()["localSignIn"], "development tokens are off"
              if not options.json()["localSignIn"] else "development tokens are on")
        for issuer in sign_in:
            check(f"sign-in offers {issuer}", issuer in offered, offered)

    status_response = client.get("/api/v1/operator/status", headers=_bearer(tokens["operator"]))
    if not check("operator status", status_response.status_code == 200, f"HTTP {status_response.status_code}"):
        return results
    status = status_response.json()
    projector = status.get("projector", {})
    check("projector", projector.get("state") == "running",
          {"state": projector.get("state"), "projectionLag": status["projectionLag"], "lastError": projector.get("lastError")})
    results[-1]["version"] = status["version"]

    if "reader" in tokens:
        reads = client.get("/api/v1/endpoints", headers=_bearer(tokens["reader"]))
        operations = client.get("/api/v1/operator/status", headers=_bearer(tokens["reader"]))
        check("reader grants", reads.status_code == 200 and operations.status_code == 403,
              {"graph": reads.status_code, "operatorStatus": operations.status_code})
    if "producer" in tokens:
        graph = client.get("/api/v1/endpoints", headers=_bearer(tokens["producer"]))
        check("producer cannot read the graph", graph.status_code == 403, f"HTTP {graph.status_code}")
    if "reader" in tokens:
        _contract_checks(check, client, tokens["reader"], environment)

    scopes = {item["scopeId"]: item for item in status["monitoring"]}
    for scope_id in expected_scopes:
        check(f"scope {scope_id} registered", scope_id in scopes, "present" if scope_id in scopes else "missing")
    for scope_id, item in sorted(scopes.items()):
        late = item.get("invalidations", {}).get("late_delivery", 0)
        check(f"scope {scope_id} attests after durable receipts", late == 0,
              {"status": item["status"], "latestSignal": item["latestSignal"], "invalidations": item.get("invalidations", {})})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=os.environ.get("GLINEAGE_URL"), help="Service base URL")
    parser.add_argument("--scope", action="append", default=[], help="A monitoring scope the pilot must have registered")
    parser.add_argument("--sign-in", action="append", default=[], metavar="ISSUER",
                        help="An issuer the sign-in page must offer people")
    parser.add_argument("--environment", help="The pilot's environment, if not the service's default")
    parser.add_argument("--results", type=Path, help="Write the results as JSON")
    options = parser.parse_args(argv)
    if not options.url:
        parser.error("Set --url or GLINEAGE_URL")
    tokens = {role: os.environ[name] for role, name in ROLE_TOKENS.items() if os.environ.get(name)}
    if "operator" not in tokens:
        parser.error("Set GLINEAGE_OPERATOR_TOKEN to a token with operator:read")
    with httpx.Client(base_url=options.url, timeout=20, follow_redirects=False) as client:
        results = run_checks(client, tokens, options.scope, options.sign_in, options.environment)
    for item in results:
        print(f"{'pass' if item['passed'] else 'FAIL'}  {item['check']}  {json.dumps(item['detail'])}")
    if options.results:
        options.results.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return 0 if all(item["passed"] for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())
