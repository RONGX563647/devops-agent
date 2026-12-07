from __future__ import annotations

from types import SimpleNamespace

from devops_agent.config.store.layers import (
    LayerHealth,
    health_reset,
    health_snapshot,
    note_failure,
    note_success,
)
from devops_agent.config.store.registry import BY_KEY, DOMAINS, DomainSpec
from devops_agent.config.store.schema import (
    CONFIG_DB_ENV,
    MODE_ENV,
    VALID_MODES,
    db_path,
    mode,
)
from devops_agent.config.store.store import (
    ConfigConflict,
    ConfigUnavailable,
    InvalidConfig,
    UnknownDomain,
    audit,
    baseline,
    bounds,
    effective,
    export_yaml,
    index,
    invalidate,
    overrides,
    patch,
    patch_managed,
    raw_overrides,
    raw_version,
    replace_managed,
    reset,
    resolved,
    version,
)

health = SimpleNamespace(
    LayerHealth=LayerHealth,
    note_failure=note_failure,
    note_success=note_success,
    reset=health_reset,
    snapshot=health_snapshot,
)


__all__ = [
    "BY_KEY",
    "CONFIG_DB_ENV",
    "DOMAINS",
    "MODE_ENV",
    "VALID_MODES",
    "ConfigConflict",
    "ConfigUnavailable",
    "DomainSpec",
    "InvalidConfig",
    "UnknownDomain",
    "audit",
    "baseline",
    "bounds",
    "db_path",
    "effective",
    "export_yaml",
    "health",
    "index",
    "invalidate",
    "mode",
    "overrides",
    "patch",
    "patch_managed",
    "raw_overrides",
    "raw_version",
    "replace_managed",
    "reset",
    "resolved",
    "version",
]
