from __future__ import annotations

import importlib
from typing import Any

from devops_agent.model import settings as settings
from devops_agent.model.settings import BOUNDS as BOUNDS
from devops_agent.model.settings import EDITABLE as EDITABLE
from devops_agent.model.settings import READONLY as READONLY
from devops_agent.model.settings import REASONING_EFFORTS as REASONING_EFFORTS
from devops_agent.model.settings import CapabilityLookup as CapabilityLookup
from devops_agent.model.settings import CapabilityView as CapabilityView
from devops_agent.model.settings import InvalidConfig as InvalidConfig
from devops_agent.model.settings import ModelParams as ModelParams
from devops_agent.model.settings import Resolved as Resolved
from devops_agent.model.settings import Source as Source
from devops_agent.model.settings import apply_patch as apply_patch
from devops_agent.model.settings import bound_payload as bound_payload
from devops_agent.model.settings import bounds_payload as bounds_payload
from devops_agent.model.settings import derived as derived
from devops_agent.model.settings import effective_params as effective_params
from devops_agent.model.settings import get_lookup as get_lookup
from devops_agent.model.settings import invalidate as invalidate
from devops_agent.model.settings import layers as layers
from devops_agent.model.settings import load_setting as load_setting
from devops_agent.model.settings import params_sha as params_sha
from devops_agent.model.settings import payload as payload
from devops_agent.model.settings import resolve as resolve
from devops_agent.model.settings import set_lookup as set_lookup
from devops_agent.model.settings import sources_of as sources_of
from devops_agent.model.settings import stored_defaults as stored_defaults
from devops_agent.model.settings import validate as validate
from devops_agent.model.settings import values_of as values_of

_LAZY_MODULES = (
    "devops_agent.model.catalog",
    "devops_agent.model.catalog_view",
)

__all__ = [
    "API_KEY_ENV",
    "BASE_URL_ENV",
    "BOUNDS",
    "DEFAULT_ID",
    "EDITABLE",
    "EXTRA_BODY_KINDS",
    "KINDS",
    "READONLY",
    "REASONING_EFFORTS",
    "CapabilityLookup",
    "CapabilityView",
    "Catalog",
    "InvalidConfig",
    "ModelParams",
    "ProviderError",
    "ProviderSpec",
    "Resolved",
    "Source",
    "apply_patch",
    "bound_payload",
    "bounds_payload",
    "build_client_kwargs",
    "build_credential",
    "build_parameters",
    "capability_of",
    "catalog",
    "catalog_block",
    "catalog_view",
    "configure",
    "derived",
    "effective_params",
    "get_catalog",
    "get_lookup",
    "invalidate",
    "layers",
    "load_setting",
    "load_registry",
    "params_sha",
    "payload",
    "resolve",
    "settings",
    "set_lookup",
    "soft_warnings",
    "sources_of",
    "stored_defaults",
    "validate",
    "values_of",
]


def __getattr__(name: str) -> Any:
    for module_name in _LAZY_MODULES:
        if name == module_name.rsplit(".", 1)[-1]:
            module = importlib.import_module(module_name)
            globals()[name] = module
            return module
    for module_name in _LAZY_MODULES:
        module = importlib.import_module(module_name)
        if hasattr(module, name):
            value = getattr(module, name)
            globals()[name] = value
            return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
