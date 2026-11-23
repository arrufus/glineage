"""Resolve explicit aliases at a committed checkpoint."""

from .models import ServiceError


def load_aliases(cursor, checkpoint):
    return {
        row["from_id"]: row["to_id"]
        for row in cursor.execute("SELECT from_id, to_id FROM endpoint_alias WHERE position <= %s", (checkpoint,))
    }


def canonical(endpoint, aliases):
    while endpoint in aliases:
        endpoint = aliases[endpoint]
    return endpoint


def validate_alias(cursor, checkpoint, source, target):
    aliases = load_aliases(cursor, checkpoint)
    if source in aliases:
        raise ServiceError(409, "alias_exists", "The endpoint already has an alias")
    if canonical(target, aliases) == source:
        raise ServiceError(409, "alias_cycle", "The alias would create an identity cycle")
    return {**aliases, source: target}
