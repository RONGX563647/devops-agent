from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import yaml

from devops_agent.config.store import schema
from devops_agent.config.store.errors import ConfigConflict as ConfigConflict
from devops_agent.config.store.errors import ConfigUnavailable as ConfigUnavailable
from devops_agent.config.store.errors import InvalidConfig as InvalidConfig
from devops_agent.config.store.errors import UnknownDomain as UnknownDomain
from devops_agent.config.store.layers import TTL_S as TTL_S
from devops_agent.config.store.layers import (
    DbLayer,
    Snapshot,
    build,
    db_layers,
    floor_flat,
    read_layer,
)
from devops_agent.config.store.layers import (
    baseline as baseline,
)
from devops_agent.config.store.layers import effective as effective
from devops_agent.config.store.layers import invalidate as invalidate
from devops_agent.config.store.layers import note_failure as note_failure
from devops_agent.config.store.layers import (
    overrides as overrides,
)
from devops_agent.config.store.layers import (
    raw_overrides as raw_overrides,
)
from devops_agent.config.store.layers import (
    raw_version as raw_version,
)
from devops_agent.config.store.layers import resolved as resolved
from devops_agent.config.store.layers import (
    version as version,
)
from devops_agent.config.store.registry import (
    BY_KEY,
    DomainSpec,
    bounds_of,
    defaults_of,
    env_overlay,
    spec_of,
)
from devops_agent.config.store.structure import MISSING as _MISSING
from devops_agent.config.store.structure import dict_prefixes, maybe_json, unflatten
from devops_agent.config.store.structure import flatten as flatten

logger = logging.getLogger(__name__)

_DB_ERRORS = (OSError, sqlite3.Error)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _payload(snapshot: Snapshot) -> dict[str, Any]:
    return {
        "domain": snapshot.domain,
        "values": snapshot.values,
        "defaults": snapshot.defaults,
        "sources": snapshot.sources,
        "version": snapshot.version,
        "drifted": snapshot.drifted,
    }


def _require_db() -> None:
    if not schema.db_enabled():
        raise InvalidConfig("配置中心在 file 模式下不写入（DEVOPS_AGENT_CONFIG_MODE=file）")


def index() -> list[dict[str, Any]]:
    layers = db_layers([spec.key for spec in BY_KEY.values()])
    return [
        {
            "domain": spec.key,
            "title": spec.title,
            "writable": spec.writable,
            "hot": spec.hot,
            "note": spec.note,
            "managed_by": spec.managed_by,
            "version": layers[spec.key].version,
            "overrides": len(layers[spec.key].overrides),
            "env_locked": sorted(env_overlay(spec.key)),
        }
        for spec in BY_KEY.values()
    ]


def bounds(domain: str) -> dict[str, dict[str, Any]]:
    return bounds_of(spec_of(domain))


def audit(domain: str, limit: int = 50) -> list[dict[str, Any]]:
    spec_of(domain)
    if not schema.db_ready():
        return []
    try:
        with schema.connect() as conn:
            rows = conn.execute(
                """SELECT key, old_value, new_value, version, at, by FROM config_audit
                   WHERE domain=? ORDER BY id DESC LIMIT ?""",
                (domain, max(1, limit)),
            ).fetchall()
    except _DB_ERRORS as exc:
        note_failure("db", f"audit {type(exc).__name__}: {exc}")
        raise ConfigUnavailable(f"配置库不可读：{type(exc).__name__}: {exc}") from exc
    return [
        {
            "key": str(row["key"]),
            "old": maybe_json(row["old_value"]),
            "new": maybe_json(row["new_value"]),
            "version": int(row["version"]),
            "at": str(row["at"]),
            "by": str(row["by"]),
        }
        for row in rows
    ]


def _check_keys(spec: DomainSpec, incoming: dict[str, Any]) -> None:
    known = set(flatten(defaults_of(spec)))
    dynamic = dict_prefixes(defaults_of(spec))
    for key in incoming:
        if key in known:
            continue
        if any(key.startswith(f"{prefix}.") for prefix in dynamic):
            continue
        raise InvalidConfig(f"未知配置键 {key}")


def _reject_env_locked(spec: DomainSpec, incoming: dict[str, Any]) -> None:
    locked = set(env_overlay(spec.key))
    hit = sorted(locked & set(incoming))
    if hit:
        raise InvalidConfig(f"{', '.join(hit)} 已被环境变量锁定，请在部署环境里改")


def _normalize(floor: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in candidate.items() if floor.get(key, _MISSING) != value}


def _next_version(conn: sqlite3.Connection, domain: str, at: str) -> int:
    row = conn.execute("SELECT version FROM config_domains WHERE domain=?", (domain,)).fetchone()
    version = (int(row["version"]) if row else 0) + 1
    conn.execute(
        """INSERT INTO config_domains(domain, version, updated_at) VALUES (?, ?, ?)
           ON CONFLICT(domain) DO UPDATE SET
             version=excluded.version, updated_at=excluded.updated_at""",
        (domain, version, at),
    )
    return version


def _write(
    conn: sqlite3.Connection,
    spec: DomainSpec,
    before: DbLayer,
    after: dict[str, Any],
    *,
    by: str,
) -> tuple[int, bool]:
    changed = sorted(
        key
        for key in set(before.overrides) | set(after)
        if before.overrides.get(key, _MISSING) != after.get(key, _MISSING)
    )
    if not changed:
        return before.version, False
    defaults = flatten(defaults_of(spec))
    at = _now()
    version = _next_version(conn, spec.key, at)
    for key in changed:
        _write_one(conn, spec.key, key, after, defaults, at, by, version)
    return version, True


def _write_one(
    conn: sqlite3.Connection,
    domain: str,
    key: str,
    after: dict[str, Any],
    defaults: dict[str, Any],
    at: str,
    by: str,
    version: int,
) -> None:
    new = after.get(key, _MISSING)
    old = conn.execute(
        "SELECT value FROM config_entries WHERE domain=? AND key=?", (domain, key)
    ).fetchone()
    if new is _MISSING:
        conn.execute("DELETE FROM config_entries WHERE domain=? AND key=?", (domain, key))
    else:
        recorded = json.dumps(defaults.get(key), ensure_ascii=False)
        conn.execute(
            """INSERT INTO config_entries(domain, key, value, default_at_write,
                                          updated_at, updated_by)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(domain, key) DO UPDATE SET
                 value=excluded.value,
                 default_at_write=excluded.default_at_write,
                 updated_at=excluded.updated_at,
                 updated_by=excluded.updated_by""",
            (domain, key, json.dumps(new, ensure_ascii=False), recorded, at, by),
        )
    conn.execute(
        """INSERT INTO config_audit(domain, key, old_value, new_value, version, at, by)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            domain,
            key,
            None if old is None else str(old["value"]),
            None if new is _MISSING else json.dumps(new, ensure_ascii=False),
            version,
            at,
            by,
        ),
    )


def _transactional(domain: str, work: Any) -> None:
    try:
        with schema.transaction() as conn:
            work(conn)
    except _DB_ERRORS as exc:
        note_failure("db", f"write {type(exc).__name__}: {exc}")
        raise ConfigUnavailable(f"配置库不可写：{type(exc).__name__}: {exc}") from exc
    invalidate(domain)


def patch(
    domain: str, incoming: dict[str, Any], *, expected: int | None = None, by: str = "local"
) -> Snapshot:
    spec = spec_of(domain)
    if not spec.writable:
        raise InvalidConfig(f"{spec.title} 在本接口只读")
    _check_keys(spec, incoming)
    _reject_env_locked(spec, incoming)
    _require_db()

    state: dict[str, Any] = {}

    def work(conn: sqlite3.Connection) -> None:
        layer = read_layer(conn, domain)
        if expected is not None and expected != layer.version:
            raise ConfigConflict(layer.version, _payload(build(spec, layer)))
        candidate = dict(layer.overrides)
        for key, value in incoming.items():
            if value is None:
                candidate.pop(key, None)
            else:
                candidate[key] = value
        normalized = _normalize(floor_flat(spec), candidate)
        build(spec, DbLayer(normalized, layer.at_write, layer.version))
        version, persisted = _write(conn, spec, layer, normalized, by=by)
        state["version"] = version
        state["persisted"] = persisted
        state["overrides"] = normalized
        state["at_write"] = layer.at_write

    _transactional(domain, work)

    snapshot = build(spec, DbLayer(state["overrides"], state["at_write"], int(state["version"])))
    return replace(snapshot, persisted=bool(state.get("persisted")))


def reset(
    domain: str, keys: list[str] | None = None, *, all_: bool = False, by: str = "local"
) -> Snapshot:
    spec = spec_of(domain)
    if not spec.writable:
        raise InvalidConfig(f"{spec.title} 在本接口只读")
    targets = list(keys or ())
    if not all_:
        _check_keys(spec, dict.fromkeys(targets))
    _require_db()

    state: dict[str, Any] = {}

    def work(conn: sqlite3.Connection) -> None:
        layer = read_layer(conn, domain)
        removed = set(layer.overrides) if all_ else set(targets)
        kept = {key: value for key, value in layer.overrides.items() if key not in removed}
        version, persisted = _write(conn, spec, layer, kept, by=by)
        state["version"] = version
        state["persisted"] = persisted
        state["overrides"] = kept
        state["at_write"] = layer.at_write

    _transactional(domain, work)
    snapshot = build(spec, DbLayer(state["overrides"], state["at_write"], int(state["version"])))
    return replace(snapshot, persisted=bool(state.get("persisted")))


def _write_layer(
    domain: str,
    incoming: dict[str, Any],
    *,
    expected: int | None,
    by: str,
    merge_existing: bool,
    writable_required: bool,
) -> Snapshot:
    spec = spec_of(domain)
    if writable_required and not spec.writable:
        raise InvalidConfig(f"{spec.title} 在本接口只读")
    _check_keys(spec, incoming)
    _reject_env_locked(spec, incoming)
    _require_db()

    state: dict[str, Any] = {}

    def work(conn: sqlite3.Connection) -> None:
        layer = read_layer(conn, domain)
        if expected is not None and expected != layer.version:
            raise ConfigConflict(layer.version, _payload(build(spec, layer)))
        if merge_existing:
            candidate = dict(layer.overrides)
            for key, value in incoming.items():
                if value is None:
                    candidate.pop(key, None)
                else:
                    candidate[key] = value
        else:
            candidate = {key: value for key, value in incoming.items() if value is not None}
        normalized = _normalize(floor_flat(spec), candidate)
        build(spec, DbLayer(normalized, layer.at_write, layer.version))
        version, persisted = _write(conn, spec, layer, normalized, by=by)
        state["version"] = version
        state["persisted"] = persisted
        state["overrides"] = normalized
        state["at_write"] = layer.at_write

    _transactional(domain, work)
    snapshot = build(spec, DbLayer(state["overrides"], state["at_write"], int(state["version"])))
    return replace(snapshot, persisted=bool(state.get("persisted")))


def patch_managed(
    domain: str, incoming: dict[str, Any], *, expected: int | None = None, by: str = "app"
) -> Snapshot:
    return _write_layer(
        domain, incoming, expected=expected, by=by, merge_existing=True, writable_required=False
    )


def replace_managed(
    domain: str, values: dict[str, Any], *, expected: int | None = None, by: str = "app"
) -> Snapshot:
    return _write_layer(
        domain, values, expected=expected, by=by, merge_existing=False, writable_required=False
    )


def export_yaml(domain: str) -> str:
    spec = spec_of(domain)
    layer = _strict_layer(domain)
    header = (
        f"# {spec.title}：{domain} 域的覆盖项（由配置中心导出，源：config.db）\n"
        "# 只有与基线不同的键才会出现；把它贴回 config/"
        f"{spec.section}.yaml 之前请先评审。\n"
    )
    payload = unflatten(layer.overrides)
    body = yaml.safe_dump(
        payload if spec.root else {spec.section: payload},
        allow_unicode=True,
        sort_keys=True,
    )
    return header + body


def _strict_layer(domain: str) -> DbLayer:
    if not schema.db_ready():
        return DbLayer({}, {}, 0)
    try:
        with schema.connect() as conn:
            return read_layer(conn, domain)
    except _DB_ERRORS as exc:
        note_failure("db", f"export {type(exc).__name__}: {exc}")
        raise ConfigUnavailable(f"配置库不可读：{type(exc).__name__}: {exc}") from exc


def iter_domains() -> Iterator[DomainSpec]:
    yield from BY_KEY.values()


__all__ = [
    "ConfigConflict",
    "ConfigUnavailable",
    "InvalidConfig",
    "Snapshot",
    "TTL_S",
    "UnknownDomain",
    "audit",
    "baseline",
    "bounds",
    "effective",
    "export_yaml",
    "flatten",
    "index",
    "invalidate",
    "iter_domains",
    "overrides",
    "patch",
    "patch_managed",
    "raw_overrides",
    "raw_version",
    "replace_managed",
    "reset",
    "resolved",
    "unflatten",
    "version",
]
