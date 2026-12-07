from __future__ import annotations

from devops_agent.model.catalog.catalog import Catalog, get_catalog, reset
from devops_agent.model.catalog.discover import discover, discover_many, probe
from devops_agent.model.catalog.kinds import (
    EXTRA_BODY_KINDS,
    KINDS,
    build_client_kwargs,
    build_credential,
    build_parameters,
)
from devops_agent.model.catalog.merge import Calibration, find_calibration, merge
from devops_agent.model.catalog.merge import invalidate as merge_invalidate
from devops_agent.model.catalog.registry import (
    API_KEY_ENV,
    BASE_URL_ENV,
    DEFAULT_ID,
    Registry,
    check_url,
    load_registry,
)
from devops_agent.model.catalog.registry import invalidate as registry_invalidate
from devops_agent.model.catalog.schema import (
    Capability,
    DiscoveryItem,
    DiscoveryResult,
    KindSpec,
    ProviderError,
    ProviderSpec,
)


def reset_catalog() -> Catalog:
    from devops_agent.model import settings as model_settings

    registry_invalidate()
    merge_invalidate()
    catalog = reset()
    model_settings.set_lookup(catalog)
    return catalog


def configure() -> Catalog:
    from devops_agent.model import settings as model_settings

    catalog = get_catalog()
    model_settings.set_lookup(catalog)
    return catalog


__all__ = [
    "API_KEY_ENV",
    "BASE_URL_ENV",
    "DEFAULT_ID",
    "EXTRA_BODY_KINDS",
    "KINDS",
    "Calibration",
    "Capability",
    "Catalog",
    "DiscoveryItem",
    "DiscoveryResult",
    "KindSpec",
    "ProviderError",
    "ProviderSpec",
    "Registry",
    "build_client_kwargs",
    "build_credential",
    "build_parameters",
    "check_url",
    "configure",
    "discover",
    "discover_many",
    "find_calibration",
    "get_catalog",
    "load_registry",
    "merge",
    "probe",
    "reset_catalog",
]
