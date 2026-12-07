from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from devops_agent.config import config_dir, read_yaml
from devops_agent.model.catalog.cards import normalize_name
from devops_agent.model.catalog.schema import (
    DEFAULT_CONTEXT_SIZE,
    Capability,
    DiscoveryItem,
    ProviderError,
)

CALIBRATION_FILE = "models.yaml"
CALIBRATION_LOCAL = "models.local.yaml"


ANY_PROVIDER = frozenset({"", "*"})


@dataclass(frozen=True, slots=True)
class Calibration:
    provider: str
    name: str
    context_size: int | None = None
    output_size: int | None = None
    note: str = ""


def _parse_int(raw: Any, where: str) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ProviderError(where, "应为整数")

    return int(raw)


def _parse_entry(raw: Any, index: int, path: str) -> Calibration:
    where = f"{path}.models[{index}]"
    if not isinstance(raw, dict):
        raise ProviderError(where, "应为映射")
    name = raw.get("name")
    if not name:
        raise ProviderError(f"{where}.name", "必填项缺失")
    return Calibration(
        provider=str(raw.get("provider") or ""),
        name=str(name),
        context_size=_parse_int(raw.get("context_size"), f"{where}.context_size"),
        output_size=_parse_int(raw.get("output_size"), f"{where}.output_size"),
        note=str(raw.get("note") or ""),
    )


def _parse_file(name: str) -> tuple[Calibration, ...]:
    raw = read_yaml(name)
    entries = raw.get("models") or []
    if not isinstance(entries, list):
        raise ProviderError(f"{name}.models", "应为列表")
    return tuple(_parse_entry(item, index, name) for index, item in enumerate(entries))


def _mtime(name: str) -> float:
    path: Path = config_dir() / name
    try:
        return path.stat().st_mtime if path.is_file() else 0.0
    except OSError:
        return 0.0


@lru_cache(maxsize=8)
def _load_cached(
    directory: str, main_mtime: float, local_mtime: float
) -> tuple[tuple[Calibration, ...], tuple[Calibration, ...]]:
    _ = directory, main_mtime, local_mtime
    return _parse_file(CALIBRATION_FILE), _parse_file(CALIBRATION_LOCAL)


def load_calibrations() -> tuple[tuple[Calibration, ...], tuple[Calibration, ...]]:
    directory = str(config_dir())
    try:
        return _load_cached(directory, _mtime(CALIBRATION_FILE), _mtime(CALIBRATION_LOCAL))
    except ProviderError:
        raise
    except Exception as exc:  # noqa: BLE001 - yaml 结构错误转成配置错误
        raise ProviderError(CALIBRATION_FILE, f"加载失败：{type(exc).__name__}: {exc}") from exc


def invalidate() -> None:
    _load_cached.cache_clear()


def _same_name(left: str, right: str) -> bool:
    return left == right or normalize_name(left) == normalize_name(right)


def _find_in(
    entries: tuple[Calibration, ...], provider: str | None, model: str
) -> Calibration | None:
    for entry in entries:
        if provider is None:
            if entry.provider not in ANY_PROVIDER:
                continue
        elif entry.provider != provider:
            continue
        if _same_name(entry.name, model):
            return entry
    return None


def find_calibration(provider_id: str, model: str) -> Calibration | None:
    main, local = load_calibrations()
    for entries, provider in (
        (local, provider_id),
        (main, provider_id),
        (local, None),
        (main, None),
    ):
        found = _find_in(entries, provider, model)
        if found is not None:
            return found
    return None


def _pick(*pairs: tuple[Any, str]) -> tuple[Any, str]:
    for value, source in pairs:
        if value is not None:
            return value, source
    return None, ""


def _get(obj: object | None, field: str) -> Any:
    return getattr(obj, field, None) if obj is not None else None


def _types(raw: Any, fallback: tuple[str, ...]) -> tuple[str, ...] | None:
    if isinstance(raw, (list, tuple)) and raw:
        return tuple(str(item) for item in raw)
    return fallback or None


def _types_source(
    card: object | None, discovered: object | None, field: str
) -> tuple[tuple[str, ...], str]:
    picked, source = _pick(
        (_types(_get(card, field), ()), "card"),
        (_types(_get(discovered, field), ()), "discovered"),
        (("text/plain",), "framework-default"),
    )
    return tuple(picked or ("text/plain",)), source


def _context_source(
    cal: Calibration | None, discovered: object | None, card: object | None
) -> tuple[int, str]:
    picked, source = _pick(
        (_get(cal, "context_size"), "calibrated"),
        (_get(discovered, "context_size"), "discovered"),
        (_get(card, "context_size"), "card"),
        (DEFAULT_CONTEXT_SIZE, "framework-default"),
    )
    return int(picked), source


def _output_source(
    cal: Calibration | None, discovered: object | None, card: object | None
) -> tuple[int | None, str]:
    picked, source = _pick(
        (_get(cal, "output_size"), "calibrated"),
        (_get(card, "output_size"), "card"),
        (_get(discovered, "output_size"), "discovered"),
    )
    return (int(picked) if picked is not None else None), source


def _schema_source(card: object | None) -> tuple[dict[str, object], str]:
    raw = _get(card, "parameter_schema")
    if isinstance(raw, dict) and raw:
        return raw, "card"
    return {}, "framework-default"


def _label_source(discovered: object | None, card: object | None, model: str) -> tuple[str, str]:
    discovered_label = str(_get(discovered, "label") or "")
    if discovered_label and discovered_label != model:
        return discovered_label, "discovered"
    card_label = _get(card, "label")
    if card_label:
        return str(card_label), "card"
    return model, "framework-default"


def _deprecation(card: object | None) -> str:
    value = _get(card, "deprecated_at")
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value or "")


def _calibration(
    provider_id: str, model: str, calibration: Calibration | None, calibrated: bool
) -> Calibration | None:
    if not calibrated:
        return None
    if calibration is not None:
        return calibration
    return find_calibration(provider_id, model)


def merge(
    provider_id: str,
    model: str,
    *,
    discovered: DiscoveryItem | None = None,
    card: object | None = None,
    matched_by: str = "none",
    calibration: Calibration | None = None,
    calibrated: bool = True,
) -> Capability:
    cal = _calibration(provider_id, model, calibration, calibrated)
    context_size, context_src = _context_source(cal, discovered, card)
    output_size, output_src = _output_source(cal, discovered, card)
    input_types, input_src = _types_source(card, discovered, "input_types")
    output_types, output_types_src = _types_source(card, discovered, "output_types")
    parameter_schema, schema_src = _schema_source(card)
    label, label_src = _label_source(discovered, card, model)
    status, status_src = _pick(
        (_get(card, "status"), "card"),
        ("implicitly_active", "framework-default"),
    )
    matched_card = _get(card, "name")
    return Capability(
        context_size=context_size,
        output_size=output_size,
        input_types=input_types,
        output_types=output_types,
        status=str(status),
        label=label,
        parameter_schema=parameter_schema,
        sources={
            "context_size": context_src,
            "output_size": output_src,
            "input_types": input_src,
            "output_types": output_types_src,
            "parameter_schema": schema_src,
            "label": label_src,
            "status": status_src,
        },
        matched_by=matched_by,
        matched_card=str(matched_card) if matched_card is not None else None,
        deprecated_at=_deprecation(card),
    )
