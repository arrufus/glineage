"""What M16's harvester tests share: a service registered for a harvester, a scripted platform, and the ledger."""

from datetime import datetime, timedelta, timezone
import json

import psycopg

from glineage.harvest import Config, Harvester, ObjectRead, Platform, Read
from test_m1_service import authentication, endpoint, headers, mapping
from test_m2_service import submit, transition


DATASETS = "snowflake://acme-analytics"
JOBS = "harvest://acme-analytics"
WAREHOUSE = "store://warehouse"
DASHBOARD = "report://finance-dashboard"
SOURCE = "warehouse-harvest"
SCOPE = "warehouse-reads"
CUSTOMER = "CRM.PUBLIC.CUSTOMER"
ORDERS = "CRM.PUBLIC.ORDERS"
EFFECTIVE = "2026-11-23T00:00:00Z"
START = "2026-11-23T08:00:00Z"
PARTY = "test-team"


def at(time):
    return datetime.fromisoformat(f"2026-11-23T{time}:00+00:00")


def principals():
    return authentication({
        "harvester": {"permissions": ["ingest:write", "coverage:write"], "sourceId": SOURCE},
        "provider": {"permissions": ["agreement:write"], "partyIds": [PARTY]},
        "issuer": {"permissions": ["report:issue"]},
        "watcher": {"permissions": ["operator:read"]},
    })


def configure(service, *, heartbeat=16200, level="harvested", scope_id=SCOPE):
    service.register("register_endpoint", endpoint(WAREHOUSE, partyId=PARTY))
    service.register("register_endpoint", endpoint(DASHBOARD, "report", partyId=PARTY))
    service.register("register_mapping", mapping("dataset", DATASETS, "*", WAREHOUSE))
    service.register("register_mapping", mapping("job", JOBS, "tag:finance-dashboard", DASHBOARD))
    service.register("register_source", {"sourceId": SOURCE, "environment": "production",
                                         "jobScopes": [{"namespace": JOBS, "name": "*"}],
                                         "inputSchemaShowsColumnsRead": True})
    scope = {"scopeId": scope_id, "sourceId": SOURCE, "endpointId": WAREHOUSE, "direction": "outbound",
             "dataset": {"namespace": DATASETS, "name": "*"}, "allCounterparties": True, "effectiveFrom": EFFECTIVE,
             "heartbeatSeconds": heartbeat}
    if level:
        scope["coverageLevel"] = level
    service.register("register_scope", scope)


def agree(service, *, names=(CUSTOMER,), permitted=("ID", "SEGMENT"), cadence=3600, valid_from=EFFECTIVE):
    """An agreement for the dashboard's reads of the warehouse, with the columns it may read."""
    data = {"agreementId": "dashboard-reads", "revisionId": "v1", "providerId": WAREHOUSE, "consumerId": DASHBOARD,
            "purpose": "finance reporting", "selectors": [{"namespace": DATASETS, "name": name} for name in names],
            "validFrom": valid_from, "cadenceSeconds": cadence, "cadenceTolerance": 0,
            "permittedAttributes": list(permitted)}
    submit(service, "propose_agreement", data)
    submit(service, "activate_agreement", transition("dashboard-reads", "v1", valid_from))


def caller(service, actor="harvester", log=None):
    """The `call` the CLI gives a harvester, through the test client. Each request is kept in `log`."""
    def call(method, path, raw=None):
        response = service.client.request(method, path, content=raw, headers={
            **headers(actor), **({"Content-Type": "application/json"} if raw is not None else {})})
        if log is not None:
            log.append((path, json.loads(raw) if raw else None, response.status_code))
        return response.status_code, response.json()
    return call


def query(read_id, time, *, tag=None, user="LOOKER_SVC", role=None, tables=((CUSTOMER, ("ID", "SEGMENT")),)):
    return Read(read_id, at(time), tuple(ObjectRead(DATASETS, name, tuple(columns)) for name, columns in tables),
                user=user, role=role, tag=tag)


class ScriptedPlatform(Platform):
    """Access history from a list, with failures and lost history by period start."""

    kind = "scripted"
    integration = "SCRIPTED"

    def __init__(self, reads=(), *, latency=0):
        self.history = list(reads)
        self.latency_seconds = latency
        self.failing = set()
        self.lost_before = None
        self.requests = []

    def reads(self, start, end):
        self.requests.append((start, end))
        if self.lost_before and start < self.lost_before:
            from glineage.harvest import HistoryUnavailable
            raise HistoryUnavailable("retention ended")
        if start in self.failing:
            raise TimeoutError("the history query timed out")
        return [read for read in self.history if start <= read.at < end]


def config(tmp_path, **values):
    document = {"kind": "scripted", "scopeId": SCOPE, "namespace": JOBS, "start": START,
                "state": str(tmp_path / "state.json"), "periodSeconds": 3600, "pollSeconds": 900, "marginSeconds": 0,
                "failureSeconds": 3600, **values}
    return Config.from_document({key: value for key, value in document.items() if value is not None}, base=tmp_path)


def harvester(service, history, tmp_path, *, log=None, **values):
    return Harvester(config(tmp_path, **values), history, caller(service, log=log), clock=lambda: service.time)


def ledger(service):
    """Each ledger entry's kind, and a coverage command's kind."""
    with psycopg.connect(service.dsn) as connection:
        rows = connection.execute("SELECT kind, payload ->> 'kind' AS command FROM ledger_entry ORDER BY position").fetchall()
    return [(kind, command) if kind == "coverage_command" else (kind, None) for kind, command in rows]


def later(service, **delta):
    service.time = service.time + timedelta(**delta)


def utc_text(moment):
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
