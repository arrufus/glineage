"""Signed webhooks after each scheduled run, as Standard Webhooks 1.0.0 specifies, with retries.

Targets are configuration, never registry records: a mounted file names each target, its URL and the file that holds
its secret. A schedule names targets. So no ledger entry, response or log holds an address or a secret, and nobody who
writes registry commands can direct the service's requests. Each delivery keeps its ID across attempts, so a receiver
can drop repeats, and records each attempt.
"""

from base64 import b64decode, b64encode
import binascii
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import hmac
from importlib.metadata import PackageNotFoundError, version
import json
import logging
from pathlib import Path
import random
from threading import Event, Thread
from typing import Annotated
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints, ValidationError, model_validator

from .models import Identifier, InputModel, ServiceError


_LOG = logging.getLogger(__name__)
TYPE = "glineage.schedule.run"
# A webhook lists at most this many findings of each kind, runs, and items behind each rule, and counts them all.
LISTED = 20
TIMEOUT = 15
# The specification's example schedule after the first attempt, about three days in all. Then the delivery fails.
RETRIES = (5, 300, 1800, 7200, 18_000, 36_000, 50_400, 72_000, 86_400)
LEASE = timedelta(minutes=2)
_LOOPBACK = ("127.0.0.1", "::1", "localhost")
_PREFIX = "whsec_"
_PAGE = 100
try:
    _AGENT = f"GLineage/{version('glineage')}"
except PackageNotFoundError:  # pragma: no cover
    _AGENT = "GLineage"


def _utc(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


# Configuration

class TargetConfig(InputModel):
    name: Identifier
    url: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    secretFile: Annotated[str, StringConstraints(min_length=1, max_length=4096)]
    # An older secret, kept while a receiver rotates. Each webhook then carries both signatures.
    previousSecretFile: Annotated[str, StringConstraints(min_length=1, max_length=4096)] | None = None


class WebhooksFile(InputModel):
    targets: Annotated[list[TargetConfig], Field(max_length=100)]

    @model_validator(mode="after")
    def distinct_names(self):
        names = [target.name for target in self.targets]
        if len(set(names)) != len(names):
            raise ValueError("Each target name may appear once")
        return self


class Target:
    """A target's URL and secrets. Its text form names it alone, so no log or error shows a URL or a secret."""

    def __init__(self, name, url, secrets):
        self.name, self.url, self._secrets = name, url, tuple(secrets)

    def sign(self, message_id, timestamp, body):
        return sign(self._secrets, message_id, timestamp, body)

    def __repr__(self):
        return f"Target({self.name!r})"


def _check_url(name, value):
    parts = urlsplit(value)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ValueError(f"Target {name}'s URL must be an HTTPS URL")
    if parts.scheme == "http" and parts.hostname not in _LOOPBACK:
        raise ValueError(f"Target {name}'s URL must use HTTPS, apart from a loopback address")
    if parts.username is not None or parts.password is not None or parts.fragment:
        raise ValueError(f"Target {name}'s URL may not hold credentials or a fragment")


def read_secret(name, path):
    """A secret is whsec_ and 24 to 64 random bytes in Base64. Errors name the file, never its contents."""
    try:
        text = Path(path).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"Cannot read target {name}'s secret file {path}: {getattr(error, 'strerror', None) or error}") from None
    try:
        if not text.startswith(_PREFIX):
            raise ValueError
        secret = b64decode(text[len(_PREFIX):], validate=True)
    except (ValueError, binascii.Error):
        raise ValueError(f"Target {name}'s secret file {path} must hold whsec_ followed by Base64") from None
    if not 24 <= len(secret) <= 64:
        raise ValueError(f"Target {name}'s secret in {path} must be 24 to 64 bytes")
    return secret


def load_targets(path):
    """Read the webhook targets file and each target's secrets. Raises ValueError, naming what is wrong."""
    try:
        config = WebhooksFile.model_validate_json(Path(path).read_bytes())
    except OSError as error:
        raise ValueError(f"Cannot read the webhooks file: {error.strerror or error}") from None
    except ValidationError as error:
        issue = error.errors(include_input=False)[0]
        location = ".".join(str(part) for part in issue["loc"]) or "the top level"
        raise ValueError(f"Invalid webhooks file at {location}: {issue['msg']}") from None
    targets = {}
    for item in config.targets:
        _check_url(item.name, item.url)
        secrets = [read_secret(item.name, item.secretFile)]
        if item.previousSecretFile is not None:
            secrets.append(read_secret(item.name, item.previousSecretFile))
        targets[item.name] = Target(item.name, item.url, secrets)
    return targets


def sign(secrets, message_id, timestamp, body):
    """The webhook-signature header: v1 and the Base64 HMAC-SHA256 of the ID, timestamp and body, for each secret."""
    content = f"{message_id}.{timestamp}.".encode("utf-8") + body
    return " ".join("v1," + b64encode(hmac.new(secret, content, sha256).digest()).decode("ascii") for secret in secrets)


# The body

def _listed(values):
    return {"count": len(values), "items": values[:LISTED]}


def _policy(item):
    if "error" in item:
        return {key: item[key] for key in ("policyId", "policyVersion", "error") if key in item}
    policy = item["policy"]
    rules = [{"ruleId": rule["ruleId"], "kind": rule["kind"], "result": rule["result"],
              "reasonCode": rule["reasonCode"], "reason": rule["reason"], "itemCount": rule["itemCount"],
              "items": rule["items"][:LISTED]} for rule in item["rules"] if rule["result"] != "pass"]
    return {"policyId": policy["policyId"], "policyVersion": policy["policyVersion"], "title": policy["title"],
            "unknown": policy["unknown"], "outcome": item["outcome"], "counts": item["counts"], "rules": rules}


def _plural(count, one, many=None):
    return f"{count} {one if count == 1 else many or one + 's'}"


def summary(data):
    """A few lines a receiver can forward as they are."""
    lines = [f"Schedule {data['scheduleId']} issued the {data['environment']} report for {data['runAt']}."]
    for policy in data["policies"]:
        if "error" in policy:
            lines.append(f"Policy {policy['policyId']} could not be checked: {policy['error']['message']}.")
            continue
        counts = policy["counts"]
        lines.append(f"Policy {policy['policyId']} version {policy['policyVersion']} "
                     f"{'passed' if policy['outcome'] == 'pass' else 'failed'}: {counts['fail']} failed, "
                     f"{counts['unknown']} unknown and {counts['pass']} passed.")
    findings = data["findings"]
    if data["previousReportId"] is None:
        lines.append(f"This is the schedule's first report, with {_plural(findings['new']['count'], 'finding')}.")
    else:
        lines.append(f"Since the previous report, {findings['new']['count']} new, {findings['changed']['count']} "
                     f"changed and {findings['withdrawn']['count']} withdrawn findings.")
    missed, late = data["missedRuns"]["count"], data["lateRuns"]["count"]
    if missed or late:
        lines.append(f"{_plural(missed, 'run')} missed and {late} late since the previous report.")
    return lines


def body(state, run_at, report, result):
    """The webhook's JSON body for a run: what changed and what the policies found, linking to the report rather
    than copying its evidence."""
    schedule = state.current[0]
    report_id = str(report["id"])
    data = {
        "scheduleId": schedule["scheduleId"], "revision": schedule["revision"], "environment": schedule["environment"],
        "runAt": _utc(run_at),
        "report": {"reportId": report_id, "reportEnd": report["data"]["reportEnd"],
                   "checkpoint": report["data"]["checkpoint"], "issuedAt": _utc(report["issued_at"]),
                   "path": f"/reports/{report_id}", "apiPath": f"/api/v1/reports/{report_id}"},
        "previousReportId": result["previousReportId"],
        "missedRuns": _listed(result["missedRuns"]), "lateRuns": _listed(result["lateRuns"]),
        "policies": [_policy(item) for item in result["policies"]],
        "findings": {kind: {"count": changes["count"], "items": changes["items"][:LISTED]}
                     for kind, changes in result["changes"].items()},
    }
    data["summary"] = summary(data)
    return {"type": TYPE, "timestamp": _utc(report["issued_at"]), "data": data}


def queue(targets, clock):
    """Queue a webhook to each target a run's schedule names, in the transaction that records the run. A target the
    configuration doesn't hold gives a failed delivery that says so."""
    def enqueue(cursor, state, run_at, report, result):
        names = state.current[0]["notify"]
        if not names:
            return
        text = json.dumps(body(state, run_at, report, result), ensure_ascii=False, separators=(",", ":"))
        now = clock()
        rows = []
        for name in names:
            if name in targets:
                rows.append((uuid4(), state.schedule_id, run_at, name, text, "pending", now, now, Jsonb([]), None))
            else:
                attempt = {"at": _utc(now), "error": {"code": "target_not_configured",
                                                      "message": "The service's configuration has no such target"}}
                rows.append((uuid4(), state.schedule_id, run_at, name, text, "failed", now, None, Jsonb([attempt]), now))
        cursor.executemany(
            """INSERT INTO webhook_delivery (id, schedule_id, run_at, target, body, status, created_at, next_attempt_at,
                                             attempts, completed_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""", rows)
    return enqueue


# Delivery

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _retry_after(value, now):
    """Seconds a Retry-After header asks to wait, as seconds or an HTTP date, or None."""
    if not value:
        return None
    value = value.strip()
    if value.isascii() and value.isdecimal() and len(value) < 10:
        return int(value)
    try:
        return max(0, (parsedate_to_datetime(value) - now).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


class Sender:
    """Sends due deliveries. Workers share them by leasing each with FOR UPDATE SKIP LOCKED."""

    def __init__(self, store, targets, *, timeout=TIMEOUT, jitter=lambda: random.uniform(0.9, 1.1)):
        self.store = store
        self.targets = targets
        self.timeout = timeout
        self.jitter = jitter

    def deliver_due(self, limit=10):
        """Make one attempt at each due delivery, up to the limit. Returns how many were attempted."""
        now = self.store.clock()
        with self.store.direct_connect() as connection, connection.cursor() as cursor:
            rows = cursor.execute(
                """SELECT id, target, body, attempts FROM webhook_delivery
                    WHERE status = 'pending' AND next_attempt_at <= %s AND (lease_until IS NULL OR lease_until <= %s)
                    ORDER BY next_attempt_at, id LIMIT %s FOR UPDATE SKIP LOCKED""",
                (now, now, limit)).fetchall()
            cursor.execute("UPDATE webhook_delivery SET lease_until = %s WHERE id = ANY(%s)",
                           (now + LEASE, [row["id"] for row in rows]))
        for row in rows:
            self._attempt(row)
        return len(rows)

    def _send(self, target, message_id, raw):
        timestamp = int(self.store.clock().timestamp())
        headers = {"Content-Type": "application/json", "User-Agent": _AGENT, "webhook-id": message_id,
                   "webhook-timestamp": str(timestamp), "webhook-signature": target.sign(message_id, timestamp, raw)}
        request = Request(target.url, data=raw, headers=headers, method="POST")
        # Redirects aren't followed. Loopback targets bypass any proxy the environment sets.
        handlers = [_NoRedirect()] + ([ProxyHandler({})] if urlsplit(target.url).hostname in _LOOPBACK else [])
        try:
            with build_opener(*handlers).open(request, timeout=self.timeout) as response:
                return response.status, response.headers.get("Retry-After"), None
        except HTTPError as error:
            with error:
                return error.code, error.headers.get("Retry-After") if error.headers else None, None
        except (URLError, OSError) as error:
            reason = getattr(error, "reason", error)
            timed_out = isinstance(reason, TimeoutError) or "timed out" in str(reason)
            return None, None, ({"code": "timeout", "message": f"No response within {self.timeout:g} s"} if timed_out
                                else {"code": "connection_failed", "message": "The target could not be reached"})

    def _attempt(self, row):
        started = self.store.clock()
        target = self.targets.get(row["target"])
        if target is None:
            status, retry_after, problem = None, None, {"code": "target_not_configured",
                                                        "message": "The service's configuration has no such target"}
        else:
            status, retry_after, problem = self._send(target, str(row["id"]), row["body"].encode("utf-8"))
        finished = self.store.clock()
        attempt = {"at": _utc(started), "durationMs": round((finished - started).total_seconds() * 1000)}
        attempt.update({"status": status} if status is not None else {"error": problem})
        number = len(row["attempts"]) + 1
        next_at = None
        if status is not None and 200 <= status < 300:
            outcome = "delivered"
        elif status == 410:
            outcome = "gone"
        elif target is None or number > len(RETRIES):
            outcome = "failed"
        else:
            outcome = "pending"
            delay = RETRIES[number - 1] * self.jitter()
            asked = _retry_after(retry_after, finished)
            if asked is not None:
                # A receiver may ask to wait longer, up to the schedule's longest step.
                delay = max(delay, min(asked, RETRIES[-1]))
            next_at = finished + timedelta(seconds=delay)
        with self.store.direct_connect() as connection:
            connection.execute(
                """UPDATE webhook_delivery SET status = %s, attempts = attempts || %s, next_attempt_at = %s,
                          lease_until = NULL, completed_at = %s WHERE id = %s""",
                (outcome, Jsonb([attempt]), next_at, None if outcome == "pending" else finished, row["id"]))


class Notifier:
    """Each worker's delivery thread, beside its scheduler, so a slow receiver doesn't delay a run."""

    def __init__(self, sender, poll_seconds=2):
        self.sender = sender
        self.poll_seconds = poll_seconds
        self.stopped = Event()
        self.thread = Thread(target=self._run, name="glineage-notifier", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=TIMEOUT + 5)

    def _run(self):
        while not self.stopped.is_set():
            try:
                if self.sender.deliver_due():
                    continue
            except Exception:  # noqa: BLE001
                _LOG.exception("Webhook delivery failed and will be tried again")
            self.stopped.wait(self.poll_seconds)


# Reads

def _delivery(row):
    document = {"deliveryId": str(row["id"]), "scheduleId": row["schedule_id"], "runAt": _utc(row["run_at"]),
                "target": row["target"], "status": row["status"], "createdAt": _utc(row["created_at"]),
                "attempts": row["attempts"]}
    if row["next_attempt_at"] is not None:
        document["nextAttemptAt"] = _utc(row["next_attempt_at"])
    if row["completed_at"] is not None:
        document["completedAt"] = _utc(row["completed_at"])
    return document


def list_deliveries(store, status=None, schedule_id=None, after=None):
    """Deliveries, newest first, 100 a page. A delivery names its target, never its URL, and holds no body."""
    position = None
    if after is not None:
        try:
            created, identity = after.split("~", 1)
            position = (created, str(UUID(identity)))
        except ValueError:
            raise ServiceError(422, "invalid_cursor", "The cursor is not one this list gave", path="/cursor") from None
    with store.connect() as connection:
        rows = connection.execute(
            """SELECT id, schedule_id, run_at, target, status, created_at, next_attempt_at, attempts, completed_at
                 FROM webhook_delivery
                WHERE (%(status)s::text IS NULL OR status = %(status)s)
                  AND (%(schedule)s::text IS NULL OR schedule_id = %(schedule)s)
                  AND (%(created)s::timestamptz IS NULL OR (created_at, id) < (%(created)s, %(id)s::uuid))
                ORDER BY created_at DESC, id DESC LIMIT %(limit)s""",
            {"status": status, "schedule": schedule_id, "created": position[0] if position else None,
             "id": position[1] if position else None, "limit": _PAGE + 1}).fetchall()
    page = {"items": [_delivery(row) for row in rows[:_PAGE]]}
    if len(rows) > _PAGE:
        last = rows[_PAGE - 1]
        page["cursor"] = f"{_utc(last['created_at'])}~{last['id']}"
    return page
