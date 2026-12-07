from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TypeVar

import yaml

from devops_agent.config import EnvWriteError, config_dir
from devops_agent.model.catalog import keyref
from devops_agent.model.catalog.registry import (
    ID_PATTERN,
    PROVIDERS_FILE,
    check_url,
    parse_provider,
)
from devops_agent.model.catalog.schema import ProviderError, ProviderSpec

_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class WriteResult:
    version: str
    key_env: str = ""


HEADER = """\
# 多网关注册表（SPEC-0018 / SPEC-0022）。
# 由设置页「模型与网关 › 网关」写入，也可以手改 —— 保存后按模板重排，手写注释会丢。
# api_key 只写环境变量名（env:NAME）或 none：本文件要能进 git。
# 界面上直接粘贴的密钥会被写进本地 .env（已 gitignore），这里只留变量名。
"""


class AdminError(Exception):
    def __init__(self, code: str, reason: str, status: int = 400, **extra: Any) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason
        self.status = status
        self.extra = extra


def path_of() -> Path:
    return config_dir() / PROVIDERS_FILE


def read_raw() -> dict[str, Any]:
    path = path_of()
    if not path.is_file():
        return {}
    try:
        with path.open(encoding="utf-8") as handle:
            raw = yaml.safe_load(handle) or {}
    except yaml.YAMLError as exc:
        raise AdminError("providers_unreadable", f"yaml 解析失败：{exc}", 500) from exc
    if not isinstance(raw, dict):
        raise AdminError("providers_unreadable", "顶层必须是映射", 500)
    return raw


def entries_of(raw: dict[str, Any]) -> list[dict[str, Any]]:
    items = raw.get("providers") or []
    if not isinstance(items, list):
        raise AdminError("providers_invalid", "providers 应为列表", 500)
    return [item for item in items if isinstance(item, dict)]


def _canonical(raw: dict[str, Any]) -> str:
    payload = {
        "providers": raw.get("providers") or [],
        "default": raw.get("default") or "",
        "catalog": raw.get("catalog") or {},
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)


def version_of(raw: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(raw).encode("utf-8")).hexdigest()[:12]


def summarize(raw: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, item in enumerate(entries_of(raw)):
        spec = parse_provider(item, index)
        out.append(
            {
                "id": spec.id,
                "kind": spec.kind,
                "label": spec.display,
                "base_url_host": spec.host,
                "api_key_ref": spec.key_env or ("none" if spec.api_key == "none" else ""),
                "discover": spec.discover,
            }
        )
    return out


def _guarded(call: Callable[[], _T]) -> _T:
    try:
        return call()
    except keyref.KeyInputError as exc:
        raise AdminError("invalid_provider", str(exc)) from exc
    except EnvWriteError as exc:
        raise AdminError(
            "env_file_unwritable",
            f"{exc}；可以改为在部署环境里设置该变量，再在界面上填变量名",
            503,
        ) from exc


def _key_pair(value: str, *, source: str = "auto", provider_id: str = "") -> tuple[str, str]:
    return _guarded(
        lambda: keyref.to_ref(keyref.classify(value, source=source), provider_id=provider_id)
    )


def _clean_id(provider_id: str | None, body: dict[str, Any]) -> str:
    pid = str(provider_id or body.get("id") or "")
    if not ID_PATTERN.match(pid):
        raise AdminError(
            "invalid_provider",
            f"{pid!r} 不合法（小写字母/数字/下划线/中划线，2–32 字符）",
        )
    return pid


def _as_body(body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise AdminError("invalid_provider", "provider 应为映射")
    return body


def _clean(body: dict[str, Any], *, provider_id: str | None = None) -> tuple[dict[str, Any], str]:
    body = _as_body(body)
    pid = _clean_id(provider_id, body)
    raw_key = str(body.get("api_key_ref") or body.get("api_key") or "")
    api_key, key_env = _key_pair(
        raw_key,
        source=str(body.get("api_key_source") or "auto"),
        provider_id=pid,
    )
    item = {
        "id": pid,
        "kind": str(body.get("kind") or ""),
        "label": str(body.get("label") or ""),
        "base_url": _clean_url(str(body.get("base_url") or "")),
        "api_key": api_key,
        "discover": _discover(body.get("discover")),
    }

    _parsed(item)
    return item, key_env


def draft_item(body: dict[str, Any], *, provider_id: str = "probe") -> ProviderSpec:
    body = _as_body(body)
    key = _guarded(
        lambda: keyref.classify(
            str(body.get("api_key_ref") or ""),
            source=str(body.get("api_key_source") or "auto"),
        )
    )
    item = {
        "id": _clean_id(provider_id, body),
        "kind": str(body.get("kind") or ""),
        "label": str(body.get("label") or ""),
        "base_url": _clean_url(str(body.get("base_url") or "")),
        "api_key": "none" if not key.is_env else f"env:{key.value}",
        "discover": _discover(body.get("discover")),
    }
    spec = _parsed(item)
    return replace(spec, api_key=_guarded(lambda: keyref.preview(key, provider_id=provider_id)))


def _parsed(item: dict[str, Any]) -> ProviderSpec:
    try:
        return parse_provider(item, 0)
    except ProviderError as exc:
        raise AdminError(exc.field, exc.reason) from exc


def _clean_url(base_url: str) -> str:
    try:
        check_url(base_url)
    except ProviderError as exc:
        raise AdminError(exc.field, exc.reason) from exc
    return base_url


def _discover(value: Any) -> str:
    return "off" if value is False else str(value or "models")


def _check_default(raw: dict[str, Any], wanted: str | None) -> str:
    ids = [str(item.get("id") or "") for item in entries_of(raw)]
    if not ids:
        return ""
    current = str(raw.get("default") or ids[0])
    value = current if wanted is None else str(wanted)
    if value and value not in ids:
        raise AdminError("invalid_default", f"默认网关 {value!r} 不在 providers 里")
    return value


def _write(raw: dict[str, Any]) -> str:
    if not raw.get("providers"):
        raw.pop("default", None)
    text = HEADER + yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)
    path = path_of()
    temp = path.with_suffix(".yaml.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, path)
    except OSError as exc:
        raise AdminError("not_persisted", f"无法写入 {path}：{exc}", 503) from exc
    _refresh_catalog()
    return version_of(raw)


def _refresh_catalog() -> None:
    from devops_agent.model.catalog import reset_catalog

    reset_catalog()


def _guard_version(raw: dict[str, Any], expected: str | None) -> None:
    if not expected:
        raise AdminError("version_required", "改动网关必须带 expected_version", 400)
    current = version_of(raw)
    if expected != current:
        raise AdminError(
            "providers_version_conflict",
            "文件已被别人改过，请刷新后重试",
            409,
            version=current,
            providers=summarize(raw),
        )


def create(body: dict[str, Any], *, expected: str | None, default: str | None) -> WriteResult:
    raw = read_raw()
    _guard_version(raw, expected)

    pid = _clean_id(None, _as_body(body))
    items = entries_of(raw)
    if any(str(entry.get("id") or "") == pid for entry in items):
        raise AdminError("duplicate_id", f"网关 {pid!r} 已存在", 409)
    item, key_env = _clean(body, provider_id=pid)
    raw["providers"] = [*items, item]
    raw["default"] = _check_default(raw, default or pid)
    return WriteResult(_write(raw), key_env)


def update(
    provider_id: str, body: dict[str, Any], *, expected: str | None, default: str | None
) -> WriteResult:
    raw = read_raw()
    _guard_version(raw, expected)
    items = entries_of(raw)
    index = next(
        (pos for pos, entry in enumerate(items) if str(entry.get("id") or "") == provider_id),
        None,
    )
    if index is None:
        raise AdminError("unknown_provider", f"未知网关 {provider_id!r}", 404)
    items[index], key_env = _clean(body, provider_id=provider_id)
    raw["providers"] = items
    raw["default"] = _check_default(raw, default)
    return WriteResult(_write(raw), key_env)


def _was_default(raw: dict[str, Any], provider_id: str) -> bool:
    return str(raw.get("default") or "") == provider_id or not raw.get("default")


def _reassign_target(remaining: list[dict[str, Any]], reassign_to: str | None) -> str:
    ids = [str(item.get("id") or "") for item in remaining]
    if not reassign_to:
        raise AdminError(
            "reassign_required",
            "删的是默认网关，必须指定 reassign_to",
            400,
            available=ids,
        )
    if reassign_to not in ids:
        raise AdminError("invalid_default", f"{reassign_to!r} 不在剩余网关里")
    return reassign_to


def _reassign(
    raw: dict[str, Any],
    provider_id: str,
    remaining: list[dict[str, Any]],
    reassign_to: str | None,
) -> None:
    if not (_was_default(raw, provider_id) and remaining):
        return
    raw["default"] = _reassign_target(remaining, reassign_to)


def delete(provider_id: str, *, expected: str | None, reassign_to: str | None) -> str:
    raw = read_raw()
    _guard_version(raw, expected)
    items = entries_of(raw)
    remaining = [entry for entry in items if str(entry.get("id") or "") != provider_id]
    if len(remaining) == len(items):
        raise AdminError("unknown_provider", f"未知网关 {provider_id!r}", 404)
    raw["providers"] = remaining
    _reassign(raw, provider_id, remaining, reassign_to)
    return _write(raw)


__all__ = [
    "AdminError",
    "HEADER",
    "WriteResult",
    "create",
    "delete",
    "draft_item",
    "entries_of",
    "path_of",
    "read_raw",
    "summarize",
    "update",
    "version_of",
]
