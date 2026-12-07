from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from agentscope.agent import ContextConfig

from devops_agent.config import env_str
from devops_agent.model import (
    BASE_URL_ENV,
    DEFAULT_ID,
    EXTRA_BODY_KINDS,
    KINDS,
    ModelParams,
    ProviderError,
    ProviderSpec,
    build_client_kwargs,
    build_credential,
    build_parameters,
    effective_params,
    get_catalog,
)
from devops_agent.tooling import SEARCH_MODE_ENV as SEARCH_MODE_ENV
from devops_agent.tooling import forced_on, search_mode

MODEL_WIRE_KEYS: tuple[str, ...] = (
    "provider",
    "name",
    "context_size",
    "model_max_retries",
    "temperature",
    "max_tokens",
    "top_p",
    "reasoning_effort",
    "thinking_enable",
    "parallel_tool_calls",
)


CACHE_MAX = 32
CACHE_KEEP = 16


_SEARCH_OPTIONS = {"forced_search": True, "search_strategy": "standard"}

_model_cache: dict[tuple[Any, ...], Any] = {}
_model_order: list[tuple[Any, ...]] = []


def clear_model_cache() -> None:
    _model_cache.clear()
    _model_order.clear()


def _search_extra_body(enable_search: bool | None) -> dict[str, Any] | None:
    if enable_search is None:
        enable_search = env_str("DEVOPS_AGENT_ENABLE_SEARCH") == "1"
    if not enable_search:
        return None

    if search_mode() != "provider":
        return None
    body: dict[str, Any] = {"enable_search": True}
    if forced_on():
        body["search_options"] = dict(_SEARCH_OPTIONS)
    return body


def build_context_config(params: ModelParams) -> ContextConfig:
    return ContextConfig(
        trigger_ratio=params.trigger_ratio,
        reserve_ratio=params.reserve_ratio,
        context_buffer_ratio=params.context_buffer_ratio,
    )


def _resolve_wire_params(params: ModelParams | None) -> ModelParams:
    return params if params is not None else effective_params(stored={})


def wire_sha(active: ModelParams) -> str:
    payload = {key: getattr(active, key, None) for key in MODEL_WIRE_KEYS}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]


def _spec_for(active: ModelParams) -> ProviderSpec:
    return get_catalog().registry.get(active.provider or None)


def _missing(active: ModelParams, spec: ProviderSpec) -> list[str]:
    missing: list[str] = []
    if not spec.base_url:
        missing.append(BASE_URL_ENV if spec.id == DEFAULT_ID else f"providers.{spec.id}.base_url")
    if not spec.has_key:
        missing.append(spec.key_env or f"providers.{spec.id}.api_key")
    if not active.name:
        missing.append(f"DEVOPS_AGENT_MODEL（或 providers.{spec.id}.models 里的模型名）")
    return missing


def _check_ready(active: ModelParams, spec: ProviderSpec) -> None:
    missing = _missing(active, spec)
    if missing:
        raise RuntimeError(f"缺少环境变量: {', '.join(missing)}")
    if spec.kind not in KINDS:
        raise ProviderError(f"providers.{spec.id}.kind", f"未知协议 {spec.kind!r}")


def _kwargs(active: ModelParams, spec: ProviderSpec, enable_search: bool | None) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "credential": build_credential(spec),
        "model": active.name,
        "parameters": build_parameters(spec.kind, active.sampling()),
        "stream": True,
        "max_retries": active.model_max_retries,
        "context_size": active.context_size,
    }

    if spec.kind in EXTRA_BODY_KINDS:
        extra = _search_extra_body(enable_search)
        if extra:
            kwargs["extra_body"] = extra
    client_kwargs = build_client_kwargs(spec)
    if client_kwargs:
        kwargs["client_kwargs"] = client_kwargs
    return kwargs


def _search_signature(enable_search: bool | None) -> tuple[bool | None, bool, str, bool]:
    return (
        enable_search,
        env_str("DEVOPS_AGENT_ENABLE_SEARCH") == "1",
        search_mode(),
        forced_on(),
    )


def _cache_key(
    spec: ProviderSpec, active: ModelParams, enable_search: bool | None
) -> tuple[Any, ...]:
    return (
        spec.id,
        spec.key_fingerprint,
        active.name,
        wire_sha(active),
        *_search_signature(enable_search),
    )


def _remember(key: tuple[Any, ...], model: Any) -> None:
    _model_cache[key] = model
    _model_order.append(key)
    if len(_model_order) > CACHE_MAX:
        drop = len(_model_order) - CACHE_KEEP
        for old in _model_order[:drop]:
            _model_cache.pop(old, None)
        del _model_order[:drop]


def build_chat_model(
    enable_search: bool | None = None,
    params: ModelParams | None = None,
) -> Any:
    active = _resolve_wire_params(params)
    spec = _spec_for(active)
    _check_ready(active, spec)

    key = _cache_key(spec, active, enable_search)
    cached = _model_cache.get(key)
    if cached is not None:
        return cached
    model = KINDS[spec.kind].model_cls(**_kwargs(active, spec, enable_search))
    _remember(key, model)
    return model


@dataclass(frozen=True, slots=True)
class ModelPlan:
    params: ModelParams
    context_config: ContextConfig
    max_iters: int
    max_retries: int

    @classmethod
    def from_params(cls, params: ModelParams) -> ModelPlan:
        return cls(
            params=params,
            context_config=build_context_config(params),
            max_iters=params.max_iters,
            max_retries=params.agent_max_retries,
        )

    @property
    def context_update(self) -> dict[str, float]:
        config = self.context_config
        return {
            "trigger_ratio": config.trigger_ratio,
            "reserve_ratio": config.reserve_ratio,
            "context_buffer_ratio": config.context_buffer_ratio,
        }
