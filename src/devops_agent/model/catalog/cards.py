from __future__ import annotations

import inspect
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from devops_agent.model.catalog.kinds import KINDS

_VARIANT_SUFFIX = re.compile(r"-(?:latest|preview)$")


_DATE_SUFFIX = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8})$")


def normalize_name(name: str) -> str:
    out = name.strip().lower()
    out = _VARIANT_SUFFIX.sub("", out)
    return _DATE_SUFFIX.sub("", out)


def _models_dir(kind: str) -> Path | None:
    spec = KINDS.get(kind)
    if spec is None:
        return None
    try:
        module = inspect.getfile(spec.model_cls)
    except (TypeError, OSError):
        return None
    candidate = Path(module).parent / "_models"
    return candidate if candidate.is_dir() else None


def _mtime(kind: str) -> float:
    directory = _models_dir(kind)
    if directory is None:
        return 0.0
    try:
        return directory.stat().st_mtime
    except OSError:
        return 0.0


@lru_cache(maxsize=32)
def _load(kind: str, _mtime_key: float) -> tuple[object, ...]:
    spec = KINDS.get(kind)
    if spec is None:
        return ()
    try:
        loader = cast("Any", spec.model_cls)
        return tuple(loader.list_models())
    except Exception:  # noqa: BLE001 - 卡集读不到不该让整个目录查询失败
        return ()


def cards_for(kind: str) -> list[object]:
    return list(_load(kind, _mtime(kind)))


def match(cards: list[object], model: str) -> tuple[object | None, str]:
    if not model or not cards:
        return None, "none"
    for card in cards:
        if getattr(card, "name", "") == model:
            return card, "exact"
    prefixed = [card for card in cards if model.startswith(getattr(card, "name", ""))]
    if prefixed:
        prefixed.sort(key=lambda card: (-len(getattr(card, "name", "")), getattr(card, "name", "")))
        return prefixed[0], "prefix"
    target = normalize_name(model)
    for card in cards:
        if normalize_name(getattr(card, "name", "")) == target:
            return card, "normalized"
    return None, "none"


def all_card_names(kind: str) -> list[str]:
    return [str(getattr(card, "name", "")) for card in cards_for(kind) if getattr(card, "name", "")]
