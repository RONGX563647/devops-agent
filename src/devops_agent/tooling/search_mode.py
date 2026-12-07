from __future__ import annotations

from devops_agent.config import env_optional, env_str

SEARCH_MODE_ENV = "DEVOPS_AGENT_SEARCH_MODE"
FORCED_ENV = "DEVOPS_AGENT_SEARCH_FORCED"

SEARCH_MODES = ("tool", "provider", "off")
DEFAULT_SEARCH_MODE = "tool"


def search_mode() -> str:
    raw = (env_str(SEARCH_MODE_ENV) or "").strip().lower()
    if not raw:
        return DEFAULT_SEARCH_MODE
    if raw in ("forced", "auto"):
        return "provider"
    return raw if raw in SEARCH_MODES else DEFAULT_SEARCH_MODE


def is_legacy_mode() -> bool:
    raw = (env_str(SEARCH_MODE_ENV) or "").strip().lower()
    return raw in ("forced", "auto")


def _legacy_forced() -> bool | None:
    raw = (env_str(SEARCH_MODE_ENV) or "").strip().lower()
    if raw == "forced":
        return True
    if raw == "auto":
        return False
    return None


def forced_on() -> bool:
    explicit = env_optional(FORCED_ENV)
    if explicit is not None:
        return explicit.strip().lower() not in ("0", "false", "off", "no")
    legacy = _legacy_forced()
    return True if legacy is None else legacy
