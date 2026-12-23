"""The Snowflake harvester: reads from ACCOUNT_USAGE.ACCESS_HISTORY, with each query's role and tag from QUERY_HISTORY.

ACCESS_HISTORY records the objects and columns each successful query read directly. Snowflake states its latency as
up to 180 minutes, and keeps it for 365 days. QUERY_HISTORY, which holds the role and query tag, lags by up to 45
minutes, so by the time a period's access history is final its query history is too. The harvester reads one period
with one query, on the warehouse its configuration names.

It needs Enterprise edition or higher, and a role with the SNOWFLAKE.GOVERNANCE_VIEWER database role. It signs in as
a service user with a key pair. The private key stays in a file only the harvester reads, and its passphrase, if any,
in an environment variable. Install the driver with `pip install "glineage[snowflake]"`.

Snowflake records only successful queries in access history, and not every kind of statement: see
docs/m16-harvesters.md for what a harvested consumer can't show.
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

from jsonschema import Draft202012Validator

from .kit import HarvestError, HistoryUnavailable, ObjectRead, Platform, Read


_NAME = {"type": "string", "minLength": 1}
SETTINGS_SCHEMA = {
    "type": "object",
    "required": ["account", "user", "privateKeyFile", "role", "warehouse"],
    "additionalProperties": False,
    "properties": {
        # The organization and account names, as orgname-accountname.
        "account": {"type": "string", "pattern": "^[A-Za-z0-9_]+-[A-Za-z0-9_]+$"},
        "user": _NAME, "role": _NAME, "warehouse": _NAME,
        "privateKeyFile": _NAME,
        # The environment variable that holds the private key's passphrase, never the passphrase itself.
        "privateKeyPassphraseEnv": {"type": "string", "pattern": "^[A-Z_][A-Z0-9_]*$"},
        # OpenLineage's dataset namespace for Snowflake is snowflake://{organization}-{account}.
        "namespace": _NAME,
        "objectDomains": {"type": "array", "minItems": 1, "uniqueItems": True, "items": _NAME},
        "excludeDatabases": {"type": "array", "uniqueItems": True, "items": _NAME},
        # When a query tag is a JSON object, such as one dbt writes, the key whose value names the consumer.
        "queryTagKey": _NAME,
    },
}
_SETTINGS = Draft202012Validator(SETTINGS_SCHEMA)
# Snowflake's own examples spell a domain in more than one case, such as Table and VIEW, so domains compare in upper
# case, with underscores read as spaces.
OBJECT_DOMAINS = ("TABLE", "VIEW", "MATERIALIZED VIEW", "EXTERNAL TABLE", "DYNAMIC TABLE", "ICEBERG TABLE")
# ACCOUNT_USAGE keeps 365 days. A day less keeps a read clear of the purge.
RETENTION = timedelta(days=364)
# A query's start in QUERY_HISTORY can differ slightly from ACCESS_HISTORY's. The pad only prunes the join's scan.
QUERY = """
WITH accessed AS (
    SELECT ah.query_id, ah.query_start_time, ah.user_name,
           o.value:"objectName"::string AS object_name,
           o.value:"objectDomain"::string AS object_domain,
           c.value:"columnName"::string AS column_name
      FROM snowflake.account_usage.access_history ah,
           LATERAL FLATTEN(input => ah.direct_objects_accessed) o,
           LATERAL FLATTEN(input => o.value:"columns", outer => true) c
     WHERE ah.query_start_time >= TO_TIMESTAMP_LTZ(%(start)s)
       AND ah.query_start_time < TO_TIMESTAMP_LTZ(%(end)s)
)
SELECT a.query_id, a.query_start_time, a.user_name, q.role_name, q.query_tag,
       a.object_name, a.object_domain, a.column_name
  FROM accessed a
  LEFT JOIN snowflake.account_usage.query_history q
    ON q.query_id = a.query_id
   AND q.start_time >= DATEADD(minute, -5, TO_TIMESTAMP_LTZ(%(start)s))
   AND q.start_time < DATEADD(minute, 5, TO_TIMESTAMP_LTZ(%(end)s))
 ORDER BY a.query_start_time, a.query_id
"""
VERIFY = ("SELECT query_id FROM snowflake.account_usage.access_history"
          " WHERE query_start_time > DATEADD(day, -1, CURRENT_TIMESTAMP()) LIMIT 1")


def _connect(settings, base):
    try:
        import snowflake.connector
    except ImportError as error:
        raise HarvestError('The Snowflake harvester needs its driver: pip install "glineage[snowflake]"') from error
    key = Path(settings["privateKeyFile"])
    passphrase = None
    if name := settings.get("privateKeyPassphraseEnv"):
        passphrase = os.environ.get(name)
        if passphrase is None:
            raise HarvestError(f"Set {name} to the private key's passphrase")
    return snowflake.connector.connect(
        account=settings["account"], user=settings["user"], role=settings["role"], warehouse=settings["warehouse"],
        # Key-pair sign-in, as snowflake-connector-python 5.4 names its parameters.
        authenticator="SNOWFLAKE_JWT", private_key_file=str(key if key.is_absolute() else base / key),
        private_key_password=passphrase, application="GLineage", login_timeout=60,
        session_parameters={"QUERY_TAG": "glineage-harvester", "TIMEZONE": "UTC"},
    )


def _domain(name):
    return " ".join(name.replace("_", " ").upper().split())


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


class SnowflakePlatform(Platform):
    kind = "snowflake"
    integration = "SNOWFLAKE"
    latency_seconds = 180 * 60
    default_margin_seconds = 15 * 60

    def __init__(self, settings, base=Path("."), *, connect=None, clock=None):
        errors = list(_SETTINGS.iter_errors(settings))
        if errors:
            where = "/".join(str(part) for part in errors[0].path) or "the platform settings"
            raise ValueError(f"platform/{where}: {errors[0].message}")
        self.settings = settings
        self.base = Path(base)
        self.namespace = settings.get("namespace", f"snowflake://{settings['account'].lower()}")
        self.domains = {_domain(name) for name in settings.get("objectDomains", OBJECT_DOMAINS)}
        self.excluded = {name.upper() for name in settings.get("excludeDatabases", ["SNOWFLAKE"])}
        self._connect = connect or (lambda: _connect(settings, self.base))
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._connection = None

    def _cursor(self):
        if self._connection is None:
            self._connection = self._connect()
        return self._connection.cursor()

    def _execute(self, sql, params=None):
        try:
            cursor = self._cursor()
            try:
                cursor.execute(sql, params)
                return cursor.fetchall()
            finally:
                cursor.close()
        except Exception:
            # The next read signs in again.
            self.close()
            raise

    def verify(self):
        """Fail at once if the role can't read access history, such as on Standard edition or without the grant."""
        try:
            self._execute(VERIFY)
        except HarvestError:
            raise
        except Exception as error:  # noqa: BLE001 — the driver's own errors, which name the problem.
            raise HarvestError(f"Snowflake access history can't be read: {error}. It needs Enterprise edition and "
                               "the SNOWFLAKE.GOVERNANCE_VIEWER database role.") from error

    def _tag(self, value):
        if not isinstance(value, str) or not value.strip():
            return None
        key = self.settings.get("queryTagKey")
        if key:
            try:
                document = json.loads(value)
            except ValueError:
                return value
            if isinstance(document, dict):
                named = document.get(key)
                return named if isinstance(named, str) and named.strip() else None
        return value

    def _kept(self, name, domain):
        return (isinstance(name, str) and isinstance(domain, str) and _domain(domain) in self.domains
                and name.split(".", 1)[0].strip('"').upper() not in self.excluded)

    def reads(self, start, end):
        if start < self._clock() - RETENTION:
            raise HistoryUnavailable("Snowflake keeps access history for 365 days")
        rows = self._execute(QUERY, {"start": start.isoformat(), "end": end.isoformat()})
        queries = {}
        for query_id, at, user, role, tag, name, domain, column in rows:
            entry = queries.setdefault(query_id, {"at": _utc(at), "user": user, "role": role, "tag": self._tag(tag),
                                                  "objects": {}})
            if self._kept(name, domain):
                columns = entry["objects"].setdefault(name, [])
                if column and column not in columns:
                    columns.append(column)
        return [Read(query_id, entry["at"], tuple(ObjectRead(self.namespace, name, tuple(columns))
                                                   for name, columns in entry["objects"].items()),
                     user=entry["user"], role=entry["role"], tag=entry["tag"])
                for query_id, entry in queries.items() if entry["objects"]]

    def close(self):
        if self._connection is not None:
            try:
                self._connection.close()
            except Exception:  # noqa: BLE001 — a connection that won't close is dropped anyway.
                pass
            self._connection = None
