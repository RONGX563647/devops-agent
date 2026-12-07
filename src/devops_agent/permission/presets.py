from __future__ import annotations

from functools import lru_cache

from devops_agent.config import env_str
from devops_agent.permission.model import (
    DEFAULT_AVAILABLE,
    DEFAULT_PROFILE_KEY,
    PROFILES,
    SAFETY_ORDER,
    PermissionProfile,
)

AVAILABLE_ENV = "DEVOPS_AGENT_PERMISSION_PROFILES"
DEFAULT_ENV = "DEVOPS_AGENT_DEFAULT_PROFILE"


class UnknownProfile(ValueError):
    pass


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@lru_cache(maxsize=8)
def _keys_from(raw: str | None) -> tuple[str, ...]:
    names = _split(raw) if raw else list(DEFAULT_AVAILABLE)

    return tuple(name for name in names if name in PROFILES)


def available_keys() -> tuple[str, ...]:
    return _keys_from(env_str(AVAILABLE_ENV))


def available() -> list[PermissionProfile]:
    return [PROFILES[key] for key in available_keys()]


def default_profile() -> PermissionProfile:
    name = env_str(DEFAULT_ENV) or DEFAULT_PROFILE_KEY
    allowed = available_keys()
    if name in allowed:
        return PROFILES[name]
    for key in SAFETY_ORDER:
        if key in allowed:
            return PROFILES[key]
    return PROFILES["readonly"]


def resolve(name: str | None) -> PermissionProfile:
    if not name:
        return default_profile()
    if name not in available_keys():
        raise UnknownProfile(name)
    return PROFILES[name]
