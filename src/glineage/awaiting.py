"""What awaits a set of parties in the registry: revisions to activate, their own proposals, and what lapses soon.

The read takes party IDs as parameters, so it is the same for every reader and an operator can see what awaits any
party. It reads registry state at a checkpoint and records nothing: no assignment, no reminder and no seen state.
"""

from datetime import timedelta

from .agreements import endpoint_parties, load_revisions, origin_summary, project_revision, with_parties
from .aliases import load_aliases
from .models import Instant, ServiceError
from .query import _snapshot


DEFAULT_WINDOW_DAYS = 30
MAX_WINDOW_DAYS = 366


def awaiting(store, party_ids, lapsing_within=DEFAULT_WINDOW_DAYS, minimum=None):
    if not party_ids:
        raise ServiceError(422, "invalid_request", "Name at least one party", path="/partyId")
    if not 1 <= lapsing_within <= MAX_WINDOW_DAYS:
        raise ServiceError(422, "invalid_request", f"lapsingWithin is 1 to {MAX_WINDOW_DAYS} days",
                           path="/lapsingWithin")
    wanted = set(party_ids)
    now = Instant.parse(store.clock().isoformat())
    horizon = Instant.parse((store.clock() + timedelta(days=lapsing_within)).isoformat())
    with _snapshot(store, minimum) as (cursor, checkpoint):
        aliases = load_aliases(cursor, checkpoint)
        revisions = load_revisions(cursor, checkpoint)
        parties = endpoint_parties(cursor, [endpoint for revision in revisions
                                            for endpoint in (revision.data["providerId"], revision.data["consumerId"])])

    to_activate, awaiting_provider, lapsing = [], [], []
    for revision in revisions:
        provider_party = parties.get(revision.data["providerId"])
        consumer_party = parties.get(revision.data["consumerId"])
        if "activation" not in revision.data:
            if provider_party in wanted:
                to_activate.append(revision)
            elif wanted & set(revision.data["proposal"]["partyIds"]):
                awaiting_provider.append(revision)
            continue
        if not revision.active(now) or not {provider_party, consumer_party} & wanted:
            continue
        end = revision.interval[1]
        if end is None or not now < end <= horizon:
            continue
        closing = next((item for item in revision.data.get("closures", [])
                        if Instant.parse(item["effectiveAt"]) == end), None)
        # A superseded revision gives way to its successor, so the agreement doesn't lapse.
        if closing is not None and closing["status"] == "superseded":
            continue
        lapsing.append((end, revision, closing))

    def summary(revision):
        projected = project_revision(revision, aliases)
        proposal = revision.data["proposal"]
        item = {"agreementId": revision.identity[0], "revisionId": revision.identity[1],
                "providerId": projected.endpoints[0], "consumerId": projected.endpoints[1],
                "purpose": revision.data["purpose"], "proposedAt": proposal["receivedAt"],
                "proposedBy": proposal["subject"], "proposalPartyIds": proposal["partyIds"],
                "proposalReceiptId": proposal["receiptId"]}
        if "origin" in revision.data:
            item["origin"] = origin_summary(revision.data["origin"])
        return with_parties(item, revision, parties)

    def oldest(revision):
        return revision.data["proposal"]["checkpoint"], revision.identity

    result = {
        "checkpoint": checkpoint, "at": now.isoformat(), "partyIds": sorted(wanted), "lapsingWithin": lapsing_within,
        "toActivate": [summary(revision) for revision in sorted(to_activate, key=oldest)],
        "awaitingProvider": [summary(revision) for revision in sorted(awaiting_provider, key=oldest)],
        "lapsing": [],
    }
    for end, revision, closing in sorted(lapsing, key=lambda item: (item[0], item[1].identity)):
        item = {**summary(revision), "endsAt": end.isoformat(), "reason": closing["status"] if closing else "expired"}
        if closing:
            item["closureReceiptId"] = closing["receiptId"]
        result["lapsing"].append(item)
    return result
