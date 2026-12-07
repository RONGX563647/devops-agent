from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from devops_agent.config.files import read_yaml
from devops_agent.config.store import schema
from devops_agent.config.store.errors import InvalidConfig
from devops_agent.config.store.registry import (
    DomainSpec,
    defaults_of,
    env_overlay,
    model_for,
    spec_of,
    yaml_segment,
)
from devops_agent.config.store.structure import flatten, merge, unflatten

logger = logging.getLogger(__name__)


TTL_S = 2.0


@dataclass(slots=True)
class Snapshot:
    domain: str
    values: dict[str, Any]
    defaults: dict[str, Any]
    sources: dict[str, str]
    version: int
    drifted: list[str] = field(default_factory=list)

    persisted: bool = False


@dataclass(slots=True)
class DbLayer:
    overrides: dict[str, Any]
    at_write: dict[str, str]
    version: int


def _explain(error: ValidationError) -> str:
    first = error.errors()[0]
    loc = ".".join(str(part) for part in first.get("loc", ())) or "配置"
    return f"{loc}: {first.get('msg', '取值不合法')}"


def yaml_layer(spec: DomainSpec) -> dict[str, Any]:
    raw = read_yaml(f"{spec.section}.yaml")
    segment = yaml_segment(spec)
    if segment is None:
        return raw
    section = raw.get(segment)
    return section if isinstance(section, dict) else {}


def floor_flat(spec: DomainSpec) -> dict[str, Any]:
    merged = merge(defaults_of(spec), yaml_layer(spec))
    merged = merge(merged, unflatten(env_overlay(spec.key)))
    return flatten(merged)


def read_layer(conn: sqlite3.Connection, domain: str) -> DbLayer:
    rows = conn.execute(
        "SELECT key, value, default_at_write FROM config_entries WHERE domain=?",
        (domain,),
    ).fetchall()
    row = conn.execute("SELECT version FROM config_domains WHERE domain=?", (domain,)).fetchone()
    overrides: dict[str, Any] = {}
    at_write: dict[str, str] = {}
    for item in rows:
        try:
            overrides[str(item["key"])] = json.loads(str(item["value"]))
        except json.JSONDecodeError:
            logger.warning("配置 %s.%s 不是合法 JSON，忽略该行", domain, item["key"])
            continue
        at_write[str(item["key"])] = str(item["default_at_write"] or "")
    return DbLayer(overrides, at_write, int(row["version"]) if row else 0)


def _empty(domain: str) -> DbLayer:
    return DbLayer({}, {}, 0)


def db_layers(domains: list[str]) -> dict[str, DbLayer]:
    if not schema.db_ready():
        note_success("db")
        return {domain: _empty(domain) for domain in domains}
    try:
        with schema.connect() as conn:
            layers = {domain: read_layer(conn, domain) for domain in domains}
    except (OSError, sqlite3.Error) as exc:
        note_failure("db", f"{type(exc).__name__}: {exc}")

        logger.warning("配置库不可读，按无覆盖处理：%s: %s", type(exc).__name__, exc)
        return {domain: _empty(domain) for domain in domains}
    note_success("db")
    return layers


def db_layer(domain: str) -> DbLayer:
    return db_layers([domain])[domain]


def build(spec: DomainSpec, layer: DbLayer) -> Snapshot:
    defaults = defaults_of(spec)
    merged = merge(defaults, yaml_layer(spec))
    merged = merge(merged, unflatten(layer.overrides))

    merged = merge(merged, unflatten(env_overlay(spec.key)))
    try:
        values = model_for(spec).model_validate(merged).model_dump()
    except ValidationError as exc:
        raise InvalidConfig(_explain(exc)) from exc

    yaml_keys = flatten(yaml_layer(spec))
    env = flatten(env_overlay(spec.key))
    sources: dict[str, str] = {}
    for key in flatten(values):
        if key in env:
            sources[key] = "env"
        elif key in layer.overrides:
            sources[key] = "db"
        elif key in yaml_keys:
            sources[key] = "yaml"
        else:
            sources[key] = "default"
    return Snapshot(
        spec.key,
        values,
        defaults,
        sources,
        layer.version,
        drifted(defaults, layer),
    )


def drifted(defaults: dict[str, Any], layer: DbLayer) -> list[str]:
    current = flatten(defaults)
    out: list[str] = []
    for key, recorded in layer.at_write.items():
        if not recorded:
            continue
        try:
            before = json.loads(recorded)
        except json.JSONDecodeError:
            continue
        if key in current and current[key] != before:
            out.append(key)
    return sorted(out)


_cache: dict[str, tuple[float, Snapshot]] = {}


def resolved(domain: str) -> Snapshot:
    spec = spec_of(domain)
    cached = _cache.get(domain)
    now = time.monotonic()
    if cached is not None and now - cached[0] < TTL_S:
        return cached[1]
    snapshot = build(spec, db_layer(domain))
    _cache[domain] = (now, snapshot)
    return snapshot


def effective(domain: str) -> dict[str, Any]:
    return resolved(domain).values


def baseline(domain: str) -> dict[str, Any]:
    spec = spec_of(domain)
    merged = merge(defaults_of(spec), yaml_layer(spec))
    merged = merge(merged, unflatten(env_overlay(spec.key)))
    return model_for(spec).model_validate(merged).model_dump()


def overrides(domain: str) -> dict[str, Any]:
    snapshot = resolved(domain)
    flat = flatten(snapshot.values)
    return {key: value for key, value in flat.items() if snapshot.sources.get(key) == "db"}


def version(domain: str) -> int:
    return resolved(domain).version


def raw_overrides(domain: str) -> dict[str, Any]:
    return flatten(db_layer(domain).overrides)


def raw_version(domain: str) -> int:
    return db_layer(domain).version


def invalidate(domain: str | None = None) -> None:
    if domain is None:
        _cache.clear()
    else:
        _cache.pop(domain, None)


__all__ = [
    "TTL_S",
    "DbLayer",
    "Snapshot",
    "baseline",
    "build",
    "db_layer",
    "db_layers",
    "drifted",
    "effective",
    "floor_flat",
    "invalidate",
    "overrides",
    "raw_overrides",
    "raw_version",
    "read_layer",
    "resolved",
    "version",
    "yaml_layer",
]

_LOCK = threading.Lock()


@dataclass
class LayerHealth:
    failures: int = 0
    last_reason: str = ""
    last_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "failures": self.failures,
            "last_reason": self.last_reason,
            "last_at": self.last_at,
        }


_LAYERS: dict[str, LayerHealth] = {}


def note_failure(layer: str, reason: str) -> None:
    with _LOCK:
        item = _LAYERS.setdefault(layer, LayerHealth())
        item.failures += 1
        item.last_reason = reason
        item.last_at = datetime.now(UTC).isoformat(timespec="seconds")


def note_success(layer: str) -> None:
    with _LOCK:
        _LAYERS.setdefault(layer, LayerHealth()).last_reason = ""


def health_snapshot() -> dict[str, Any]:
    with _LOCK:
        items = {name: item.as_dict() for name, item in _LAYERS.items()}
        error = next((item["last_reason"] for item in items.values() if item["last_reason"]), "")
    return {"degraded": bool(error), "error": error, "layers": items}


def health_reset() -> None:
    with _LOCK:
        _LAYERS.clear()
