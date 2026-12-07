from __future__ import annotations

import logging
from typing import Any

from devops_agent.model.catalog import ProviderError, get_catalog

logger = logging.getLogger(__name__)


def capability_of(values: dict[str, Any]) -> Any:
    try:
        return get_catalog().capability(
            str(values.get("provider") or ""), str(values.get("model") or "")
        )
    except Exception:  # noqa: BLE001 - 能力查询失败不该让配置读取 500
        logger.warning("能力卡查询失败", exc_info=True)
        return None


def registry_view(values: dict[str, Any]) -> tuple[int, str]:
    provider = str(values.get("provider") or "")
    try:
        registry = get_catalog().registry
    except ProviderError:
        return 0, provider
    return len(registry.providers), provider or registry.default_id


def current_view(cap: Any, model: str) -> dict[str, Any]:
    if cap is None:
        return {
            "matched_by": "none",
            "context_source": "",
            "card_may_be_stale": False,
            "status": "",
            "deprecated_at": None,
            "label": model,
        }
    context_source = cap.source_of("context_size")
    return {
        "matched_by": cap.matched_by,
        "context_source": context_source,
        "card_may_be_stale": context_source == "card",
        "status": cap.status,
        "deprecated_at": cap.deprecated_at or None,
        "label": cap.label,
    }


def catalog_block(values: dict[str, Any]) -> dict[str, Any]:
    configured, provider = registry_view(values)
    model = str(values.get("model") or "")
    return {
        "providers_configured": configured,
        "provider": provider,
        "current": current_view(capability_of(values), model),
    }


def soft_warnings(values: dict[str, Any]) -> list[str]:
    cap = capability_of(values)
    if cap is not None and cap.matched_by == "none" and values.get("model"):
        return ["未在内置卡中找到该模型，窗口按未校准处理"]
    return []


__all__ = [
    "capability_of",
    "catalog_block",
    "current_view",
    "registry_view",
    "soft_warnings",
]
