from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

from devops_agent.config.files import config_dir, read_yaml

DEFAULT_AGENT_KEY = "dev"

_AGENT_DIR = "agents"


class UnknownAgent(ValueError):
    def __init__(self, key: str) -> None:
        super().__init__(f"未知智能体: {key}")
        self.key = key


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    key: str
    name: str
    description: str = ""
    system_prompt: str | None = None
    tools: tuple[str, ...] | None = None
    max_iters: int | None = None


_BUILTIN = AgentDefinition(
    key=DEFAULT_AGENT_KEY,
    name=DEFAULT_AGENT_KEY,
    description="通用 DevOps 助手",
)


def _files() -> list[Path]:
    root = config_dir() / _AGENT_DIR
    if not root.is_dir():
        return []
    return sorted({*root.glob("*.yaml"), *root.glob("*.yml")})


def _text(raw: Any, key: str) -> str | None:
    value = raw.get(key) if isinstance(raw, dict) else None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _tools(raw: Any) -> tuple[str, ...] | None:
    value = raw.get("tools") if isinstance(raw, dict) else None
    if not isinstance(value, list):
        return None
    return tuple(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _max_iters(raw: Any) -> int | None:
    value = raw.get("max_iters") if isinstance(raw, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _definition(raw: dict[str, Any], fallback_key: str) -> AgentDefinition:
    key = _text(raw, "key") or fallback_key
    return AgentDefinition(
        key=key,
        name=_text(raw, "name") or key,
        description=_text(raw, "description") or "",
        system_prompt=_text(raw, "system_prompt"),
        tools=_tools(raw),
        max_iters=_max_iters(raw),
    )


@lru_cache(maxsize=1)
def _definitions() -> Mapping[str, AgentDefinition]:
    loaded = {DEFAULT_AGENT_KEY: _BUILTIN}
    for path in _files():
        raw = read_yaml(f"{_AGENT_DIR}/{path.name}")
        if not raw:
            continue
        definition = _definition(raw, path.stem)
        loaded[definition.key] = definition
    return MappingProxyType(loaded)


def clear_agent_cache() -> None:
    _definitions.cache_clear()


def default_agent() -> AgentDefinition:
    return _definitions()[DEFAULT_AGENT_KEY]


def definition_prompt(definition: AgentDefinition, base: str) -> str:
    if not definition.system_prompt:
        return base
    return f"{definition.system_prompt}\n\n{base}"


def effective_tools(definition: AgentDefinition, available: tuple[str, ...]) -> tuple[str, ...]:
    if definition.tools is None:
        return available
    allowed = set(available)
    return tuple(tool for tool in definition.tools if tool in allowed)


def load_agent(key: str | None) -> AgentDefinition:
    if not key:
        return default_agent()
    definition = _definitions().get(key)
    if definition is None:
        raise UnknownAgent(key)
    return definition


def list_agents() -> tuple[AgentDefinition, ...]:
    definitions = _definitions()
    return tuple(definitions[key] for key in sorted(definitions))


__all__ = [
    "AgentDefinition",
    "DEFAULT_AGENT_KEY",
    "UnknownAgent",
    "clear_agent_cache",
    "default_agent",
    "definition_prompt",
    "effective_tools",
    "list_agents",
    "load_agent",
]
