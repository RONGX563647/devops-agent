from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from devops_agent.config import ModelSettings
from devops_agent.model.settings.ports import CapabilityLookup, get_lookup
from devops_agent.model.settings.resolve import resolve, stored_defaults, values_of


def _get(values: dict[str, Any], key: str, fallback: Any) -> Any:
    return values.get(key, fallback)


@dataclass(frozen=True)
class ModelParams:
    name: str
    context_size: int
    model_max_retries: int
    agent_max_retries: int
    max_iters: int
    temperature: float | None
    max_tokens: int | None
    top_p: float | None
    reasoning_effort: str | None
    thinking_enable: bool | None
    parallel_tool_calls: bool
    trigger_ratio: float
    reserve_ratio: float
    context_buffer_ratio: float

    provider: str = ""

    context_auto: bool = False

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> ModelParams:
        defaults = ModelSettings()
        return cls(
            name=str(_get(values, "model", defaults.name) or ""),
            context_size=int(_get(values, "context_size", defaults.context_size)),
            model_max_retries=int(_get(values, "model_max_retries", defaults.model_max_retries)),
            agent_max_retries=int(_get(values, "agent_max_retries", defaults.agent_max_retries)),
            max_iters=int(_get(values, "max_iters", defaults.max_iters_for("devops"))),
            temperature=_get(values, "temperature", defaults.temperature),
            max_tokens=_get(values, "max_tokens", defaults.max_tokens),
            top_p=_get(values, "top_p", defaults.top_p),
            reasoning_effort=_get(values, "reasoning_effort", defaults.reasoning_effort),
            thinking_enable=_get(values, "thinking_enable", defaults.thinking_enable),
            parallel_tool_calls=bool(
                _get(values, "parallel_tool_calls", defaults.parallel_tool_calls)
            ),
            trigger_ratio=float(_get(values, "trigger_ratio", defaults.trigger_ratio)),
            reserve_ratio=float(_get(values, "reserve_ratio", defaults.reserve_ratio)),
            context_buffer_ratio=float(
                _get(values, "context_buffer_ratio", defaults.context_buffer_ratio)
            ),
            provider=str(_get(values, "provider", "") or ""),
            context_auto=bool(_get(values, "context_auto", False)),
        )

    def sampling(self) -> dict[str, Any]:
        return {
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "reasoning_effort": self.reasoning_effort,
            "thinking_enable": self.thinking_enable,
            "parallel_tool_calls": self.parallel_tool_calls,
        }

    def record(self) -> dict[str, Any]:
        defaults = ModelSettings()
        out: dict[str, Any] = {}
        if self.name:
            out["model"] = self.name

        if self.provider:
            out["provider"] = self.provider
        if self.context_auto:
            out["context_auto"] = True
        pairs = (
            ("context_size", self.context_size, defaults.context_size),
            ("model_max_retries", self.model_max_retries, defaults.model_max_retries),
            ("agent_max_retries", self.agent_max_retries, defaults.agent_max_retries),
            ("max_iters", self.max_iters, defaults.max_iters_for("devops")),
            ("temperature", self.temperature, defaults.temperature),
            ("max_tokens", self.max_tokens, defaults.max_tokens),
            ("top_p", self.top_p, defaults.top_p),
            ("reasoning_effort", self.reasoning_effort, defaults.reasoning_effort),
            ("thinking_enable", self.thinking_enable, defaults.thinking_enable),
            ("parallel_tool_calls", self.parallel_tool_calls, defaults.parallel_tool_calls),
            ("trigger_ratio", self.trigger_ratio, defaults.trigger_ratio),
            ("reserve_ratio", self.reserve_ratio, defaults.reserve_ratio),
            ("context_buffer_ratio", self.context_buffer_ratio, defaults.context_buffer_ratio),
        )
        for key, value, default in pairs:
            if value != default:
                out[key] = value
        return out

    def fingerprint(self) -> str:
        return params_sha(self.record())


def params_sha(record: dict[str, Any]) -> str:
    payload = json.dumps(record, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def effective_params(
    session: dict[str, Any] | None = None,
    stored: dict[str, Any] | None = None,
    *,
    domain: str = "devops",
    capability: CapabilityLookup | None = None,
) -> ModelParams:
    layer = stored_defaults() if stored is None else stored
    lookup = capability if capability is not None else get_lookup()
    resolved = resolve(session, layer, domain=domain, capability=lookup)
    return ModelParams.from_values(values_of(resolved))
