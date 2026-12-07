from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from typing import Any

from devops_agent.config import env_dynamic
from devops_agent.evaluation import store

MAX_CONCURRENCY = 4
MIN_TIMEOUT = 30.0
MAX_TIMEOUT = 900.0


DEFAULTS: dict[str, Any] = {
    "target_model": "",
    "judge_model": "",
    "judge": False,
    "concurrency": 2,
    "timeout": 180.0,
}


_NAME_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")


class SettingsError(ValueError):
    pass


def load(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    try:
        if conn is None:
            with closing(store.connect()) as own:
                store.init_db(own)
                return load(own)
        row = conn.execute("SELECT payload_json FROM oj_settings WHERE id = 1").fetchone()
    except (sqlite3.Error, OSError):
        return dict(DEFAULTS)
    if row is None:
        return dict(DEFAULTS)
    try:
        stored = json.loads(row["payload_json"] or "{}")
    except json.JSONDecodeError:
        return dict(DEFAULTS)
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


def validate(patch: dict[str, Any]) -> dict[str, Any]:
    unknown = set(patch) - set(DEFAULTS)
    if unknown:
        raise SettingsError(f"未知字段：{sorted(unknown)}")
    return {key: _CHECKERS[key](key, value) for key, value in patch.items()}


def _model_name(field: str, value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SettingsError(f"{field} 必须是字符串")
    name = value.strip()
    if name and not _NAME_RE.match(name):
        raise SettingsError(f"{field} 含非法字符（只允许字母数字与 . _ : / -，长度 ≤120）")
    return name


def _flag(field: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise SettingsError(f"{field} 必须是布尔值")
    return value


def _concurrency(field: str, value: Any) -> int:

    if not isinstance(value, int) or isinstance(value, bool):
        raise SettingsError(f"{field} 必须是整数")
    if not 1 <= value <= MAX_CONCURRENCY:
        raise SettingsError(f"{field} 必须在 1..{MAX_CONCURRENCY} 之间")
    return value


def _timeout(field: str, value: Any) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise SettingsError(f"{field} 必须是数字")
    if not MIN_TIMEOUT <= float(value) <= MAX_TIMEOUT:
        raise SettingsError(f"{field} 必须在 {MIN_TIMEOUT:.0f}..{MAX_TIMEOUT:.0f} 秒之间")
    return float(value)


_CHECKERS: dict[str, Callable[[str, Any], Any]] = {
    "target_model": _model_name,
    "judge_model": _model_name,
    "judge": _flag,
    "concurrency": _concurrency,
    "timeout": _timeout,
}


def save(patch: dict[str, Any], *, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    if conn is None:
        with closing(store.connect()) as own:
            store.init_db(own)
            return save(patch, conn=own)
    values = {**load(conn), **validate(patch)}
    conn.execute(
        """
        INSERT INTO oj_settings (id, payload_json, updated_at) VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json,
                                      updated_at = excluded.updated_at
        """,
        (json.dumps(values, ensure_ascii=False, sort_keys=True), store.now_iso()),
    )
    conn.commit()
    return values


def resolved(target_model: str = "", judge_model: str = "") -> dict[str, str]:
    values = load()
    env_model = _env("DEVOPS_AGENT_MODEL")
    target = target_model.strip() or values["target_model"] or _global_model() or env_model
    judge = (
        judge_model.strip() or values["judge_model"] or _env("DEVOPS_AGENT_JUDGE_MODEL") or target
    )
    return {"target_model": target, "judge_model": judge}


def _env(name: str) -> str:
    return env_dynamic(name, "").strip()


def _global_model() -> str:
    try:
        from devops_agent.model import effective_params

        return str(effective_params().name or "")
    except Exception:
        return ""
