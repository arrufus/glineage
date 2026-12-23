"""Harvesters: read a platform's access history and send what it shows to GLineage as ordinary run events.

A harvester runs as its own process, under a source's principal with ingest and coverage grants, so the platform's
credentials never reach the service. See docs/m16-harvesters-plan.md.
"""

from importlib import import_module

from .kit import (
    COVERAGE, LINEAGE, PRODUCER, Config, Harvester, HarvestError, HistoryUnavailable, ObjectRead, Platform, Read, State,
    Unavailable, consumer_name, events, period_start, run_id, summarize,
)


# Each kind's module and class. A platform's driver is imported only when its kind is used.
KINDS = {"file": ("glineage.harvest.file", "FilePlatform"), "snowflake": ("glineage.harvest.snowflake", "SnowflakePlatform")}


def platform_for(config):
    """The platform a configuration names, with its settings."""
    if config.kind not in KINDS:
        raise ValueError(f"Unknown harvester kind {config.kind}. Known kinds: {', '.join(sorted(KINDS))}")
    module, name = KINDS[config.kind]
    return getattr(import_module(module), name)(config.platform, config.base)


__all__ = [
    "COVERAGE", "KINDS", "LINEAGE", "PRODUCER", "Config", "Harvester", "HarvestError", "HistoryUnavailable", "ObjectRead",
    "Platform", "Read", "State", "Unavailable", "consumer_name", "events", "period_start", "platform_for", "run_id",
    "summarize",
]
