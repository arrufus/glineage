"""Contract adapters parse a registered contract document into datasets and properties.

GLINEAGE_CONTRACT_ADAPTERS selects which contract types the service accepts. See docs/m7-contract-registry-plan.md.
"""

from .base import (
    FAILURE_CODES, AdapterDefect, AdapterFailure, ContractAdapter, ParsedContract, parse_contract,
)
from .glineage_test import GlineageTestAdapter
from .odcs import OdcsAdapter


KNOWN_ADAPTERS: dict[str, ContractAdapter] = {
    adapter.contract_type: adapter for adapter in (OdcsAdapter(), GlineageTestAdapter())
}
# The test format is never enabled by default. It exists for the conformance suite.
DEFAULT_ADAPTERS: tuple[str, ...] = ("ODCS",)


def enabled_adapters(types) -> dict[str, ContractAdapter]:
    """Return the adapters for these contract types, or refuse a type GLineage has no adapter for."""
    unknown = sorted(set(types) - set(KNOWN_ADAPTERS))
    if unknown:
        raise ValueError(f"No contract adapter handles {', '.join(unknown)}")
    return {contract_type: KNOWN_ADAPTERS[contract_type] for contract_type in types}


def contract_formats() -> list[dict]:
    """What each adapter reads, as release qualification records it in the compatibility matrix."""
    return [
        {
            "type": adapter.contract_type, "adapter": {"name": adapter.name, "version": adapter.version},
            "mediaTypes": sorted(adapter.media_types), "formatVersions": list(adapter.format_versions),
            "enabledByDefault": adapter.contract_type in DEFAULT_ADAPTERS,
            **({"schemas": adapter.schemas} if adapter.schemas else {}),
        }
        for adapter in KNOWN_ADAPTERS.values()
    ]


def parse_adapter_setting(raw: str) -> tuple[str, ...]:
    """Read a comma-separated list of contract types. An empty value enables none."""
    if not raw.strip():
        return ()
    types = tuple(part.strip() for part in raw.split(","))
    if not all(types) or len(set(types)) != len(types):
        raise ValueError("Each contract type must be named once")
    enabled_adapters(types)
    return types


__all__ = [
    "DEFAULT_ADAPTERS", "FAILURE_CODES", "KNOWN_ADAPTERS", "AdapterDefect", "AdapterFailure", "ContractAdapter",
    "GlineageTestAdapter", "OdcsAdapter", "ParsedContract", "contract_formats", "enabled_adapters",
    "parse_adapter_setting", "parse_contract",
]
