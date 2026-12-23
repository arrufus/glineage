"""Development-only credentials and sample traffic for the Compose quickstart."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import sys
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid5

from .cli import _call, _show
from .sdk import AsyncSender, run_event


BASE_URL = "http://127.0.0.1:8000"
PRODUCER_URL = "https://glineage.example/quickstart"
WAREHOUSE = "warehouse://quickstart"
JOB = {"namespace": "glineage-quickstart", "name": "billing"}
CRM = "store://quickstart-crm"
BILLING = "app://quickstart-billing"
SOURCE = "quickstart-source"
AIRFLOW_SOURCE = "quickstart-airflow"
DELIVERED, DORMANT, INCOMPLETE = ("crm.customers", "crm.renewals", "crm.invoices")


def _private_file(path, create):
    if not path.exists():
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as temporary:
            json.dump(create(), temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
            try:
                os.link(temporary.name, path)
            except FileExistsError:
                pass
    return json.loads(path.read_text(encoding="utf-8"))


def _credentials():
    grants = {
        "operator": {"permissions": ["registry:write", "operator:read"]},
        "reader": {"permissions": ["graph:read"]},
        # Reads the registers, and may take a copy of them as a file. Writes policies, and schedules reports that
        # check them.
        "reviewer": {"permissions": ["graph:read", "register:export", "policy:write", "report:issue"]},
        "producer": {"permissions": ["ingest:write"], "sourceId": SOURCE},
        "airflow": {"permissions": ["ingest:write"], "sourceId": AIRFLOW_SOURCE},
        "monitor": {"permissions": ["coverage:write"], "sourceId": SOURCE},
        # The provider's steward, and the consumer's, who can propose but not activate. Both read the pages they write from.
        "steward": {"permissions": ["agreement:write", "contract:write", "classification:write", "graph:read"],
                    "partyIds": ["quickstart-crm"]},
        "billing-steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["quickstart-billing"]},
        "issuer": {"permissions": ["report:issue"]},
        "maintainer": {"permissions": ["diagnostics:read", "evidence:correct", "projection:rebuild", "evidence:retain"]},
    }
    return {"mode": "development", "principals": grants, "tokens": {token_urlsafe(32): name for name in grants}}


def _utc(instant):
    return instant.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def demo(auth_path, base_url=BASE_URL):
    """Seed the sample feeds and issue the sample report through the service at base_url. Returns the report's ID."""
    config = json.loads(auth_path.read_text(encoding="utf-8"))
    if config.get("mode") != "development":
        raise RuntimeError("Use the local quickstart service")
    tokens = {actor: token for token, actor in config["tokens"].items()}
    schedule_path = auth_path.with_name("demo-time.json")
    schedule = _private_file(schedule_path, lambda: {"anchor": _utc(datetime.now(timezone.utc).replace(microsecond=0))})
    anchor = datetime.fromisoformat(schedule["anchor"])
    through = anchor - timedelta(hours=1)
    start = through - timedelta(hours=4)

    def write(actor, path, data):
        status, result = _call(base_url, tokens[actor], "POST", path, json.dumps(data).encode(), 30, local_auth=True)
        if status not in (200, 201):
            raise RuntimeError(f"Quickstart request failed with HTTP {status} ({result.get('code', 'unknown')})")
        return result

    def registry(kind, identity, data, actor="operator"):
        return write(actor, "/api/v1/registry/commands", {
            "version": 1, "kind": kind, "commandId": f"quickstart:{kind}:{identity}", "data": data,
        })

    def coverage(kind, dataset, **fields):
        return write("monitor", "/api/v1/coverage/commands", {
            "kind": kind, "commandId": f"quickstart:{kind}:{dataset}", "scopeId": dataset, **fields,
        })

    for identity, kind, party in ((CRM, "data_store", "quickstart-crm"), (BILLING, "application", "quickstart-billing")):
        registry("register_endpoint", identity, {
            "endpointId": identity, "endpointType": kind, "environment": "production", "partyId": party,
        })
    registry("register_mapping", "billing-job", {"entityKind": "job", **JOB, "endpointId": BILLING})
    registry("register_mapping", "crm-datasets", {
        "entityKind": "dataset", "namespace": WAREHOUSE, "name": "crm.*", "endpointId": CRM,
    })
    registry("register_source", SOURCE, {"sourceId": SOURCE, "environment": "production", "jobScopes": [JOB]})

    logical_run = uuid5(NAMESPACE_URL, f"{PRODUCER_URL}/{schedule['anchor']}")
    started = run_event(PRODUCER_URL, event_type="START", event_time=_utc(anchor - timedelta(minutes=6)),
                        run_id=logical_run, job=JOB, inputs=[{"namespace": WAREHOUSE, "name": DELIVERED}])
    completed = run_event(PRODUCER_URL, event_type="COMPLETE", event_time=_utc(anchor - timedelta(minutes=5)),
                          run_id=logical_run, job=JOB)
    with AsyncSender(base_url, tokens["producer"]) as sender:
        results = [sender.submit(event) for event in (started, completed)]
        for ticket in results:
            delivery = ticket.result(timeout=15)
            if not delivery.delivered:
                raise RuntimeError(f"Sample delivery failed ({delivery.failure_code})")

    for dataset in (DELIVERED, DORMANT, INCOMPLETE):
        selector = {"namespace": WAREHOUSE, "name": dataset}
        registry("propose_agreement", dataset, {
            "agreementId": dataset, "revisionId": "v1", "purpose": "Billing operations", "providerId": CRM,
            "consumerId": BILLING, "selectors": [selector], "validFrom": _utc(start),
            "cadenceSeconds": 14400, "cadenceTolerance": 0,
        }, "steward")
        registry("activate_agreement", dataset, {"agreementId": dataset, "revisionId": "v1", "effectiveAt": _utc(start)}, "steward")
        if dataset == DELIVERED:
            continue
        registry("register_scope", dataset, {"scopeId": dataset, "sourceId": SOURCE, "endpointId": CRM,
                 "direction": "outbound", "dataset": selector, "counterpartyEndpointIds": [BILLING], "effectiveFrom": _utc(start)})
        if dataset == INCOMPLETE:
            coverage("gap", dataset, reason="A fictional missing source hour",
                     interval={"start": _utc(start + timedelta(hours=1)), "end": _utc(start + timedelta(hours=2))})
        coverage("checkpoint", dataset, interval={"start": _utc(start), "end": _utc(through)})
        heartbeat = coverage("heartbeat", dataset)
    # A fixed business cut keeps the sample reproducible if seeding resumes later.
    report_end = _utc(anchor)
    issued = write("issuer", "/api/v1/reports", {
        "reportEnd": report_end, "environment": "production", "minCheckpoint": heartbeat["checkpoint"],
    })
    code, report = _call(base_url, tokens["reader"], "GET", f"/api/v1/reports/{issued['reportId']}", None, 30, local_auth=True)
    if code != 200:
        raise RuntimeError(f"Quickstart report could not be read (HTTP {code})")
    expected = {DELIVERED: "governed_flow", DORMANT: "dormant_agreement", INCOMPLETE: "unverified_agreement"}
    actual = {row["edge"]["dataset"]["name"]: row["primary"] for row in report["rows"]
              if row["edge"]["dataset"]["namespace"] == WAREHOUSE}
    if actual != expected:
        raise RuntimeError(f"Unexpected findings for the sample feeds: {actual}")
    print(f"Sample report {issued['reportId']}")
    _show(report)
    return issued["reportId"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("serve", "demo"))
    args = parser.parse_args(argv)
    if os.environ.get("GLINEAGE_ENABLE_DEV_TOKENS") != "1" or not os.environ.get("GLINEAGE_AUTH_FILE"):
        parser.error("The sample credentials and workflow require the development quickstart configuration")
    auth_path = Path(os.environ["GLINEAGE_AUTH_FILE"])
    if args.action == "serve":
        _private_file(auth_path, _credentials)
        os.execv(sys.executable, [sys.executable, "-m", "uvicorn", "glineage.api:from_env", "--factory",
                                  "--host", "0.0.0.0", "--port", "8000", "--no-access-log"])
    demo(auth_path)


if __name__ == "__main__":
    main()
