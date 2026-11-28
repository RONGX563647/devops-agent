"""模型模块：参数解析（settings）、多网关目录（catalog）与能力视图。

职责（不变量）：

- `settings`：参数优先级与校验的唯一裁判（会话覆盖 > 部署默认 > DB > yaml > env）；
- `catalog`：注册表/发现/能力合并；通过 `CapabilityLookup` 端口回填 settings；
- `catalog_view`：给前端/提示词用的能力视图（只读）；
- `adapters/http.py`：模型参数与供应商端点，只由组合根挂载。

依赖：`contract` / `config` / `ports` / `storage`。不依赖 conversation/telemetry。
"""

from __future__ import annotations

from devops_agent.model import catalog as catalog
from devops_agent.model import catalog_view as catalog_view
from devops_agent.model import settings as settings
from devops_agent.model.catalog import (
    API_KEY_ENV as API_KEY_ENV,
)
from devops_agent.model.catalog import (
    BASE_URL_ENV as BASE_URL_ENV,
)
from devops_agent.model.catalog import (
    DEFAULT_ID as DEFAULT_ID,
)
from devops_agent.model.catalog import (
    KINDS as KINDS,
)
from devops_agent.model.catalog import (
    Catalog as Catalog,
)
from devops_agent.model.catalog import (
    ProviderError as ProviderError,
)
from devops_agent.model.catalog import (
    ProviderSpec as ProviderSpec,
)
from devops_agent.model.catalog import (
    build_client_kwargs as build_client_kwargs,
)
from devops_agent.model.catalog import (
    build_credential as build_credential,
)
from devops_agent.model.catalog import (
    build_parameters as build_parameters,
)
from devops_agent.model.catalog import (
    configure as configure,
)
from devops_agent.model.catalog import (
    get_catalog as get_catalog,
)
from devops_agent.model.catalog import (
    load_registry as load_registry,
)
from devops_agent.model.catalog.kinds import (
    EXTRA_BODY_KINDS as EXTRA_BODY_KINDS,
)
from devops_agent.model.catalog_view import (
    capability_of as capability_of,
)
from devops_agent.model.catalog_view import (
    catalog_block as catalog_block,
)
from devops_agent.model.catalog_view import (
    soft_warnings as soft_warnings,
)
from devops_agent.model.settings import (
    BOUNDS as BOUNDS,
)
from devops_agent.model.settings import (
    EDITABLE as EDITABLE,
)
from devops_agent.model.settings import (
    READONLY as READONLY,
)
from devops_agent.model.settings import (
    REASONING_EFFORTS as REASONING_EFFORTS,
)
from devops_agent.model.settings import (
    CapabilityLookup as CapabilityLookup,
)
from devops_agent.model.settings import (
    CapabilityView as CapabilityView,
)
from devops_agent.model.settings import (
    InvalidConfig as InvalidConfig,
)
from devops_agent.model.settings import (
    ModelParams as ModelParams,
)
from devops_agent.model.settings import (
    Resolved as Resolved,
)
from devops_agent.model.settings import (
    Source as Source,
)
from devops_agent.model.settings import (
    apply_patch as apply_patch,
)
from devops_agent.model.settings import (
    bound_payload as bound_payload,
)
from devops_agent.model.settings import (
    bounds_payload as bounds_payload,
)
from devops_agent.model.settings import (
    derived as derived,
)
from devops_agent.model.settings import (
    effective_params as effective_params,
)
from devops_agent.model.settings import (
    get_lookup as get_lookup,
)
from devops_agent.model.settings import (
    invalidate as invalidate,
)
from devops_agent.model.settings import (
    layers as layers,
)
from devops_agent.model.settings import (
    params_sha as params_sha,
)
from devops_agent.model.settings import (
    payload as payload,
)
from devops_agent.model.settings import (
    resolve as resolve,
)
from devops_agent.model.settings import (
    set_lookup as set_lookup,
)
from devops_agent.model.settings import (
    sources_of as sources_of,
)
from devops_agent.model.settings import (
    stored_defaults as stored_defaults,
)
from devops_agent.model.settings import (
    validate as validate,
)
from devops_agent.model.settings import (
    values_of as values_of,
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
