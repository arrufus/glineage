"""Issue immutable report snapshots and append finding revisions transactionally."""

from hashlib import sha256
import json
from uuid import uuid4

from psycopg.types.json import Jsonb

from .models import ServiceError, stable_key
from .reconciliation import evaluate, filter_findings, finding_counts, report_slice


def _canonical(document):
    return json.dumps(document, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _finding_key(subject, code):
    if "edge" in subject:
        edge = subject["edge"]
        return stable_key(edge["providerId"], edge["consumerId"], edge["dataset"]["namespace"], edge["dataset"]["name"], code)
    # Agreement-level findings keep one history per agreement, across its revisions.
    return stable_key("agreement", subject["agreement"]["agreementId"], code)


def _subjects(report):
    for row in report["rows"]:
        yield {"edge": row["edge"]}, row["findingDetails"]
    for item in report.get("agreementFindings", []):
        yield {"agreement": item["agreement"]}, item["findingDetails"]


def _revisions(report, report_id, prior):
    changes = []
    links = {}
    for subject, details in _subjects(report):
        for detail in details:
            key = _finding_key(subject, detail["code"])
            current = {**subject, **detail}
            fingerprint = sha256(_canonical(current).encode("ascii")).hexdigest()
            previous = prior.get(key)
            if previous and previous["status"] == "issued" and previous["fingerprint"] == fingerprint:
                finding_id = previous["id"]
            else:
                finding_id = uuid4()
                previous_id = previous["id"] if previous else None
                changes.append((finding_id, report_id, key, "issued", previous_id, fingerprint, Jsonb(current)))
            detail["id"] = str(finding_id)
            links[key] = finding_id

    for key, previous in prior.items():
        if previous["status"] != "issued" or key in links:
            continue
        subject = "edge" if "edge" in previous["data"] else "agreement"
        data = {
            subject: previous["data"][subject], "code": previous["data"]["code"],
            "reason": "The finding no longer applies at the new checkpoint",
        }
        changes.append((uuid4(), report_id, key, "withdrawn", previous["id"], previous["fingerprint"], Jsonb(data)))
    return changes, links


def series_key(scope):
    """The series a report belongs to: its rule version, settings and request. Each issue of a series records the
    findings that changed since the last."""
    return stable_key("report-series", scope.rule_version, _canonical(scope.settings), _canonical(scope.request))


def issue_report(store, actor, request, default_environment):
    status, body, _ = issue(store, actor, request, default_environment)
    return status, body


def issue(store, actor, request, default_environment):
    """Issue a report, and return what was stored with it: its document, issuer and issue time. A series that already
    holds a report at the evaluated checkpoint stores nothing, so that gives None."""
    scope = report_slice(store, request, default_environment, issuing=True)
    series = series_key(scope)
    lock_id = int.from_bytes(bytes.fromhex(series)[:8], "big", signed=True)

    # Take the series lock before opening the independent, consistent projection snapshot. The lock holder
    # uses a dedicated connection so that concurrent issuances cannot exhaust the request pool.
    with store.direct_connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (lock_id,))
        report = evaluate(store, scope)
        checkpoint = report["checkpoint"]
        last = cursor.execute(
            "SELECT id, checkpoint FROM issued_report WHERE series_key = %s ORDER BY checkpoint DESC LIMIT 1",
            (series,),
        ).fetchone()
        if last and last["checkpoint"] == checkpoint:
            return 200, {"reportId": str(last["id"]), "checkpoint": checkpoint}, None
        if last and last["checkpoint"] > checkpoint:
            raise ServiceError(409, "stale_report_checkpoint", "The evaluated checkpoint precedes the latest issuance")

        prior = {row["finding_key"]: row for row in cursor.execute(
            """
            SELECT DISTINCT ON (f.finding_key) f.finding_key, f.id, f.status, f.fingerprint, f.data
              FROM finding_revision f JOIN issued_report r ON f.report_id = r.id
             WHERE r.series_key = %s
             ORDER BY f.finding_key, r.checkpoint DESC
            """,
            (series,),
        )}
        report_id = uuid4()
        issued_at = store.clock()
        changes, links = _revisions(report, report_id, prior)
        snapshot = {**report, "reportId": str(report_id), "issuedAt": issued_at.isoformat()}
        cursor.execute(
            "INSERT INTO issued_report (id, series_key, checkpoint, issued_at, issued_by, data) VALUES (%s, %s, %s, %s, %s, %s)",
            (report_id, series, checkpoint, issued_at, actor.subject, Jsonb(snapshot)),
        )
        cursor.executemany(
            """
            INSERT INTO finding_revision (id, report_id, finding_key, status, supersedes_id, fingerprint, data)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            changes,
        )
        cursor.executemany(
            "INSERT INTO report_finding (report_id, finding_key, finding_id) VALUES (%s, %s, %s)",
            [(report_id, key, finding_id) for key, finding_id in links.items()],
        )
        stored = {"id": report_id, "data": snapshot, "issued_by": actor.subject, "issued_at": issued_at}
        return 201, {"reportId": str(report_id), "checkpoint": checkpoint}, stored


def read_report(store, report_id, finding):
    with store.connect() as connection:
        row = connection.execute("SELECT data FROM issued_report WHERE id = %s", (report_id,)).fetchone()
    if row is None:
        raise ServiceError(404, "report_not_found", "Issued report was not found")
    return {**filter_findings(row["data"], finding), "findingCounts": finding_counts(row["data"])}


def finding_history(store, finding_id):
    with store.connect() as connection:
        rows = connection.execute(
            """
            SELECT f.id, f.report_id, f.status, f.supersedes_id, f.data
              FROM finding_revision selected JOIN issued_report origin ON selected.report_id = origin.id
              JOIN issued_report snapshots ON snapshots.series_key = origin.series_key
              JOIN finding_revision f ON f.report_id = snapshots.id AND f.finding_key = selected.finding_key
             WHERE selected.id = %s
             ORDER BY snapshots.checkpoint
            """,
            (finding_id,),
        ).fetchall()
    if not rows:
        raise ServiceError(404, "finding_not_found", "Finding history was not found")
    history = []
    for row in rows:
        item = {**row["data"], "id": str(row["id"]), "reportId": str(row["report_id"]), "status": row["status"]}
        if row["supersedes_id"] is not None:
            item["supersedesId"] = str(row["supersedes_id"])
        history.append(item)
    return history
