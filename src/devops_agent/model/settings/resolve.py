from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from devops_agent.config import (
    ModelSettings,
    env_str,
    invalidate_config,
    load_model,
    patch_managed,
    raw_overrides,
    raw_version,
)
from devops_agent.config import health as config_health
from devops_agent.model.settings import file_store
from devops_agent.model.settings.bounds import (
    EDITABLE,
    READONLY,
    _warnings,
    bounds_payload,
)
from devops_agent.model.settings.file_store import load_setting

if TYPE_CHECKING:
    from devops_agent.model.settings.ports import CapabilityLookup

logger = logging.getLogger(__name__)

MODEL_ENV = "DEVOPS_AGENT_MODEL"

SETTING_KEY = "model_config"


STORED_TTL_S = 5.0


class Source(StrEnum):
    SESSION = "session"
    STORED = "stored"
    YAML = "yaml"
    ENV = "env"
    FRAMEWORK = "framework-default"

    CALIBRATED = "calibrated"

    DISCOVERED = "discovered"

    CARD = "card"


@dataclass(frozen=True)
class Resolved:
    value: Any
    source: Source


def _model_name(settings: ModelSettings, declared: set[str]) -> Resolved:
    from_yaml = bool(settings.name) and "name" in declared
    if from_yaml:
        return Resolved(settings.name, Source.YAML)
    env_name = env_str(MODEL_ENV, "")
    if env_name:
        return Resolved(env_name, Source.ENV)
    return Resolved(env_name, Source.FRAMEWORK)


def _scalar(settings: ModelSettings, declared: set[str], key: str, value: Any) -> Resolved:
    return Resolved(value, Source.YAML if key in declared else Source.FRAMEWORK)


def _base(domain: str) -> dict[str, Resolved]:
    settings = load_model()
    declared = set(settings.model_fields_set)
    values: dict[str, Resolved] = {
        "model": _model_name(settings, declared),
        "max_iters": _scalar(settings, declared, "max_iters", settings.max_iters_for(domain)),
    }
    for key in EDITABLE:
        if key in values:
            continue
        values[key] = _scalar(settings, declared, key, getattr(settings, key))
    return values


def _apply_layer(values: dict[str, Resolved], layer: dict[str, Any] | None, source: Source) -> None:
    for key, value in (layer or {}).items():
        if key in values and value is not None:
            values[key] = Resolved(value, source)


def _source_or_default(name: str) -> Source:
    try:
        return Source(name)
    except ValueError:
        return Source.FRAMEWORK


def _ensure_context_auto(values: dict[str, Resolved], capability: CapabilityLookup | None) -> bool:
    auto = values["context_auto"].value
    if auto is not None:
        return bool(auto)
    auto = capability.default_context_auto() if capability is not None else False
    values["context_auto"] = Resolved(auto, Source.FRAMEWORK)
    return bool(auto)


def _capability_view(capability: CapabilityLookup, provider: str, model: str) -> Any | None:
    try:
        return capability.capability(provider, model)
    except Exception:  # noqa: BLE001 - 查不到能力不该挡住一次参数解析
        logger.warning("能力卡查询失败，窗口回落到静态值", exc_info=True)
        return None


def _apply_capability(values: dict[str, Resolved], capability: CapabilityLookup | None) -> None:
    if not _ensure_context_auto(values, capability) or capability is None:
        return
    provider = str(values["provider"].value or "")
    model = str(values["model"].value or "")
    if not model:
        return
    view = _capability_view(capability, provider, model)
    if view is None:
        return
    values["context_size"] = Resolved(
        view.context_size, _source_or_default(view.source_of("context_size"))
    )


def resolve(
    session: dict[str, Any] | None = None,
    stored: dict[str, Any] | None = None,
    *,
    domain: str = "devops",
    capability: CapabilityLookup | None = None,
) -> dict[str, Resolved]:
    values = _base(domain)
    _apply_layer(values, stored, Source.STORED)
    _apply_layer(values, session, Source.SESSION)
    _apply_capability(values, capability)
    return values


def values_of(resolved: dict[str, Resolved]) -> dict[str, Any]:
    return {key: item.value for key, item in resolved.items()}


_stored_cache: tuple[float, dict[str, Any], int] | None = None


def invalidate() -> None:
    global _stored_cache, _migrated
    _stored_cache = None
    _migrated = False
    invalidate_config("model")


def _read_stored() -> tuple[dict[str, Any], int]:
    try:
        saved = load_setting(SETTING_KEY)
    except Exception as exc:  # noqa: BLE001 - 存储故障不该挡住一次对话
        config_health.note_failure("model", f"{type(exc).__name__}: {exc}")
        logger.warning("模型参数库不可读，回落 config/model*.yaml 与环境变量", exc_info=True)
        return {}, 0
    return saved if saved is not None else ({}, 0)


_migrated = False


def _ensure_migrated() -> None:
    global _migrated
    if _migrated:
        return
    _migrated = True
    try:
        if raw_overrides("model"):
            return
        legacy, _ = _read_stored_cached(force=True)
        if legacy:
            patch_managed("model", to_store_values(legacy), by="migrate")
            logger.info("已把历史模型默认迁移到 config.db（%d 项）", len(legacy))
    except Exception:  # noqa: BLE001 - 迁移失败仍可按基线运行
        logger.warning("历史模型默认迁移失败，继续使用 yaml/local 基线", exc_info=True)


def _flat_overrides() -> dict[str, Any]:
    raw = dict(raw_overrides("model"))
    flat: dict[str, Any] = {}
    for key, value in raw.items():
        if key == "name":
            flat["model"] = value
        elif key == "max_iters.default":
            flat["max_iters"] = value
        else:
            flat[key] = value
    return flat


def to_store_values(values: dict[str, Any]) -> dict[str, Any]:
    out = dict(values)
    name = out.pop("model", None)
    if name is not None:
        out["name"] = name
    max_iters = out.pop("max_iters", None)
    if isinstance(max_iters, int):
        out["max_iters.default"] = max_iters
    elif isinstance(max_iters, dict):
        for domain, value in max_iters.items():
            out[f"max_iters.{domain}"] = value
    return out


def file_layer() -> dict[str, Any]:
    return file_store.load()


def stored_defaults(*, force: bool = False) -> dict[str, Any]:
    _ensure_migrated()
    return {**file_layer(), **_flat_overrides()}


def _read_stored_cached(*, force: bool = False) -> tuple[dict[str, Any], int]:
    global _stored_cache
    now = time.monotonic()
    if not force and _stored_cache is not None and now - _stored_cache[0] < STORED_TTL_S:
        return _stored_cache[1], _stored_cache[2]
    value, version = _read_stored()
    _stored_cache = (now, value, version)
    return value, version


def stored_version() -> int:
    _ensure_migrated()
    return raw_version("model")


def stored_db(*, force: bool = False) -> dict[str, Any]:
    _ensure_migrated()
    return _flat_overrides()


def layers(
    session: dict[str, Any] | None = None,
    *,
    domain: str = "devops",
) -> list[dict[str, Any]]:
    base = _base(domain)
    return [
        {"id": "session", "label": "本次会话", "writable": True, "values": dict(session or {})},
        {
            "id": "file",
            "label": "config/model.local.yaml（基线，可手改）",
            "writable": True,
            "path": str(file_store.local_path()),
            "values": file_store.load(),
        },
        {
            "id": "stored",
            "label": "config.db（部署默认，模型抽屉写入）",
            "writable": True,
            "values": stored_db(),
        },
        {
            "id": "base",
            "label": "config/model.yaml / 环境变量 / 框架默认",
            "writable": False,
            "values": values_of(base),
        },
    ]


def sources_of(resolved: dict[str, Resolved]) -> dict[str, str]:
    return {key: item.source.value for key, item in resolved.items()}


_CONTEXT_TRUSTED = frozenset(
    {
        Source.STORED.value,
        Source.SESSION.value,
        Source.CALIBRATED.value,
        Source.DISCOVERED.value,
        Source.CARD.value,
    }
)


def _context_uncalibrated(source: str) -> bool:
    if source in _CONTEXT_TRUSTED:
        return False
    return not load_model().context_calibrated


def derived(values: dict[str, Any], sources: dict[str, str]) -> dict[str, Any]:
    threshold = int(float(values["trigger_ratio"]) * int(values["context_size"]))
    worst = (1 + int(values["model_max_retries"])) * (1 + int(values["agent_max_retries"]))
    source = str(sources.get("context_size", ""))
    return {
        "compression_threshold": threshold,
        "worst_case_attempts": worst,
        "context_uncalibrated": _context_uncalibrated(source),
        "context_source": source,
        "context_card_may_be_stale": source == Source.CARD.value,
    }


def payload(resolved: dict[str, Resolved], version: int = 0) -> dict[str, Any]:
    values = values_of(resolved)
    sources = sources_of(resolved)
    return {
        "effective": values,
        "sources": sources,
        "bounds": bounds_payload(),
        "editable": list(EDITABLE),
        "readonly": dict(READONLY),
        "derived": derived(values, sources),
        "warnings": _warnings(values),
        "version": version,
        "file_path": str(file_store.local_path()),
    }
