"""Contract adoption: who pins which version of one contract at a time `T`, and what changed over a period.

The view reads agreement revisions, supersessions, registered versions and confirmed observations at one checkpoint.
A consumer's pin is superseded exactly when version lag would say so for a report ending at `T`: the agreement
revision active at `T` pins a literal version whose supersession is effective by `T`. Both follow the provider through
aliases. See docs/m9-classification-adoption-plan.md.
"""

from collections import namedtuple

from .agreements import _within, endpoint_parties, load_revisions, project_revision
from .aliases import canonical, load_aliases
from .classification import _newest_first
from .coverage import EARLIEST
from .models import Instant, ServiceError
from .query import _snapshot


# The default period matches a report's default lookback.
DEFAULT_PERIOD_SECONDS = 604_800
_Registered = namedtuple("_Registered", "version position receipt_id")
# Changes at one instant list in this order.
_CHANGE_ORDER = {"ended": 0, "superseded": 1, "amended": 2, "started": 3}


def _pin(reference):
    return {key: reference[key] for key in ("version", "versionRange") if key in reference}


def _instant(value, name):
    try:
        return Instant.parse(value)
    except (ValueError, OverflowError, OSError) as error:
        raise ServiceError(422, "invalid_adoption_period", f"{name} must be an RFC 3339 time with an offset",
                           path=f"/{name}") from error


class _Contract:
    def __init__(self, provider, kind, identifier, revisions, registered, supersessions):
        self.provider, self.kind, self.identifier = provider, kind, identifier
        self.revisions = revisions  # revisions of the provider that cite the contract
        self.registered = registered  # newest first
        self.supersessions = supersessions  # version -> supersession record, each the first recorded

    def references(self, revision):
        return [item for item in revision.data.get("contractRefs", [])
                if (item["type"], item["id"]) == (self.kind, self.identifier)]

    def superseded(self, at):
        return {version: record for version, record in self.supersessions.items()
                if Instant.parse(record["effectiveAt"]) <= at}

    def consumer(self, revision, reference, at, movement):
        """One reference on a revision active at `at`: its pin, the versions it covers and their status."""
        superseded = self.superseded(at)
        result = {"consumerId": revision.endpoints[1], "agreement": revision.reference(), "pin": _pin(reference)}
        if "version" in reference:
            version = reference["version"]
            result["registeredVersions"] = [item.version for item in self.registered if item.version == version]
            if version in superseded:
                record = superseded[version]
                result.update(status="superseded", supersession={"effectiveAt": record["effectiveAt"],
                                                                 "receiptId": record["receiptId"]})
            else:
                result["status"] = "current" if result["registeredVersions"] else "unregistered"
        else:
            result["registeredVersions"] = [item.version for item in self.registered if _within(reference, item.version)]
            result["status"] = "range"
            if within := sorted(version for version in superseded if _within(reference, version)):
                result["supersededVersions"] = within
        # Version lag reads only literal pins, so a range never lags.
        result["versionLag"] = result["status"] == "superseded"
        result["movement"] = movement
        return result

    def changes(self, start, end):
        """What changed in the period: revisions citing the contract starting, amended or ending, and supersessions."""
        result = []
        for revision in self.revisions:
            begins, ends = revision.interval
            if begins is None or (ends is not None and ends <= begins):
                continue
            agreement = revision.identity[0]
            pins = [_pin(item) for item in self.references(revision)]
            before = next((item for item in self.revisions if item.identity[0] == agreement and item is not revision
                           and item.interval[1] == begins), None)
            if start < begins <= end:
                change = {"at": begins.isoformat(), "consumerId": revision.endpoints[1], "agreement": revision.reference()}
                if before is None:
                    result.append({**change, "change": "started", "pins": pins})
                elif pins != [_pin(item) for item in self.references(before)]:
                    # An amendment that keeps the pin changes nothing a consumer adopted.
                    result.append({**change, "change": "amended", "pins": pins,
                                   "previous": {"revisionId": before.identity[1],
                                                "pins": [_pin(item) for item in self.references(before)]}})
            after = next((item for item in self.revisions if item.identity[0] == agreement and item is not revision
                          and item.interval[0] == ends), None)
            if ends is not None and start < ends <= end and after is None:
                result.append({"at": ends.isoformat(), "consumerId": revision.endpoints[1], "change": "ended",
                               "agreement": revision.reference(lapsed=True), "pins": pins})
        for version, record in self.supersessions.items():
            at = Instant.parse(record["effectiveAt"])
            if start < at <= end:
                result.append({"at": at.isoformat(), "change": "superseded", "version": version,
                               "receiptId": record["receiptId"]})
        return sorted(result, key=lambda item: (Instant.parse(item["at"]), _CHANGE_ORDER[item["change"]],
                                                item.get("consumerId", ""), item.get("version", "")))


def _movement(revision, contract, rows):
    """Confirmed observations the revision covered in the period, and the contract versions their emitters claimed."""
    covered = [row for row in rows if row["consumer_id"] == revision.endpoints[1]
               and revision.matches(row["dataset_namespace"], row["dataset_name"])
               and revision.active(Instant(row["event_second"], row["event_fraction"]))]
    claimed = sorted({claim["contract"]["version"] for row in covered for claim in row["data"].get("claims", [])
                      if (claim.get("contract") or {}).get("type") == contract.kind
                      and claim["contract"].get("id") == contract.identifier})
    result = {"observations": len(covered), "claimedVersions": claimed}
    if covered:
        latest = max(covered, key=lambda row: (row["event_second"], row["event_fraction"]))
        result["latestEventTime"] = latest["data"]["eventTime"]
    return result


def read_adoption(store, provider, kind, identifier, at=None, since=None, minimum=None):
    """The adoption view of one contract at `at`, which defaults to now, and over the period from `since`, which
    defaults to the report lookback before `at`."""
    end = _instant(at, "at") if at is not None else Instant.parse(store.clock().isoformat())
    start = _instant(since, "since") if since is not None else max(EARLIEST, end.minus(DEFAULT_PERIOD_SECONDS))
    if start >= end:
        raise ServiceError(422, "invalid_adoption_period", "The period must start before it ends", path="/since")
    with _snapshot(store, minimum) as (cursor, checkpoint):
        aliases = load_aliases(cursor, checkpoint)
        provider = canonical(provider, aliases)
        # The provider's party alone supersedes the contract's versions.
        party = endpoint_parties(cursor, [provider]).get(provider)
        registered = {}
        for row in cursor.execute(
            """SELECT provider_id, contract_version, position, receipt_id FROM projection_contract
                WHERE contract_type = %s AND contract_id = %s ORDER BY position""", (kind, identifier)
        ):
            if canonical(row["provider_id"], aliases) == provider:
                registered.setdefault(row["contract_version"], _Registered(row["contract_version"], row["position"],
                                                                           str(row["receipt_id"])))
        supersessions = {}
        for row in cursor.execute("SELECT data FROM contract_supersession WHERE position <= %s ORDER BY position",
                                  (checkpoint,)):
            data = row["data"]
            if canonical(data["providerId"], aliases) == provider and (data["type"], data["id"]) == (kind, identifier):
                supersessions.setdefault(data["version"], data)
        revisions = [revision for revision in (project_revision(item, aliases) for item in load_revisions(cursor, checkpoint))
                     if revision.endpoints[0] == provider]
        observations = cursor.execute(
            """SELECT consumer_id, dataset_namespace, dataset_name, event_second, event_fraction, data FROM graph_observation
                WHERE strength = 'confirmed' AND provider_id = %s
                  AND (event_second, event_fraction) >= (%s, %s) AND (event_second, event_fraction) < (%s, %s)""",
            (provider, start.second, start.fraction, end.second, end.fraction),
        ).fetchall()

    contract = _Contract(provider, kind, identifier, [], _newest_first(registered.values()), supersessions)
    contract.revisions = [revision for revision in revisions if contract.references(revision)]
    consumers = [contract.consumer(revision, reference, end, _movement(revision, contract, observations))
                 for revision in contract.revisions if revision.active(end) for reference in contract.references(revision)]
    consumers.sort(key=lambda item: (item["consumerId"], item["agreement"]["agreementId"], item["agreement"]["revisionId"]))
    superseded = sorted(contract.superseded(end).values(), key=lambda record: (Instant.parse(record["effectiveAt"]),
                                                                               record["version"]))
    return {
        "checkpoint": checkpoint,
        "contract": {"providerId": provider, "providerPartyId": party, "type": kind, "id": identifier},
        "at": end.isoformat(), "since": start.isoformat(),
        "registeredVersions": [item.version for item in contract.registered],
        "supersededVersions": [{"version": record["version"], "effectiveAt": record["effectiveAt"],
                                "receiptId": record["receiptId"]} for record in superseded],
        "consumers": consumers,
        "changes": contract.changes(start, end),
    }
