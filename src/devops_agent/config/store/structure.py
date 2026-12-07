from __future__ import annotations

import json
from typing import Any

_MISSING = object()

MISSING = _MISSING


def flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    if not isinstance(value, dict):
        return {prefix: value}
    out: dict[str, Any] = {}
    for key, item in value.items():
        out.update(flatten(item, f"{prefix}.{key}" if prefix else str(key)))
    return out


def unflatten(pairs: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for path, value in pairs.items():
        node = out
        parts = path.split(".")
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value
    return out


def merge(base: dict[str, Any], layer: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in layer.items():
        current = out.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            out[key] = merge(current, value)
        else:
            out[key] = value
    return out


def dict_prefixes(defaults: dict[str, Any], prefix: str = "") -> set[str]:
    out: set[str] = set()
    for key, value in defaults.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out.add(path)
    return out


def maybe_json(raw: object) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(str(raw))
    except json.JSONDecodeError:
        return str(raw)


__all__ = ["MISSING", "dict_prefixes", "flatten", "maybe_json", "merge", "unflatten"]
