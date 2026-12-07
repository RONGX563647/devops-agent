from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class CapabilityView(Protocol):
    @property
    def context_size(self) -> int: ...

    def source_of(self, key: str) -> str: ...


@runtime_checkable
class CapabilityLookup(Protocol):
    def capability(self, provider_id: str, model: str) -> CapabilityView | None: ...

    def default_context_auto(self) -> bool: ...


_lookup: CapabilityLookup | None = None


def set_lookup(lookup: CapabilityLookup | None) -> None:
    global _lookup
    _lookup = lookup


def get_lookup() -> CapabilityLookup | None:
    return _lookup
