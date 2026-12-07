from __future__ import annotations

import ipaddress
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from devops_agent.config import config_dir, env_str, read_yaml
from devops_agent.model.catalog.schema import (
    DISCOVER_MODES,
    CatalogSettings,
    ManualModel,
    ProviderError,
    ProviderSpec,
)

logger = logging.getLogger(__name__)

PROVIDERS_FILE = "providers.yaml"
DEFAULT_ID = "default"
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


KIND_ENV = "DEVOPS_AGENT_PROVIDER_KIND"
BASE_URL_ENV = "DEVOPS_AGENT_BASE_URL"
API_KEY_ENV = "DEVOPS_AGENT_API_KEY"
MODEL_ENV = "DEVOPS_AGENT_MODEL"


DISCOVER_ENV = "DEVOPS_AGENT_DISCOVER"
DEFAULT_ANONYMOUS_DISCOVER = "models"

_LOOPBACK_NAMES = {"localhost", "localhost.localdomain"}


def is_loopback(host: str) -> bool:
    if not host:
        return False
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def _check_scheme(parts: Any) -> None:
    if parts.scheme not in {"http", "https"}:
        raise ProviderError("base_url", f"协议必须是 http/https，收到 {parts.scheme or '空'}")


def _check_credentials(parts: Any) -> None:
    if parts.username or parts.password:
        raise ProviderError("base_url", "不允许把凭据写在 URL 里（user:pass@host）")


def _check_host(parts: Any) -> None:
    if not parts.hostname:
        raise ProviderError("base_url", "缺少主机名")
    if parts.scheme == "http" and not is_loopback(parts.hostname):
        raise ProviderError(
            "base_url",
            f"明文 http 会把 key 发到 {parts.hostname}；改成 https，或让网关监听 127.0.0.1",
        )


def check_url(url: str) -> None:
    if not url:
        return
    parts = urlsplit(url)
    _check_scheme(parts)
    _check_credentials(parts)
    _check_host(parts)


def _require(raw: dict[str, Any], key: str, where: str) -> Any:
    if key not in raw or raw[key] in (None, ""):
        raise ProviderError(f"{where}.{key}", "必填项缺失")
    return raw[key]


def _parse_model_item(item: Any, spot: str) -> ManualModel | None:
    if isinstance(item, str):
        return ManualModel(name=item) if item else None
    if not isinstance(item, dict):
        raise ProviderError(spot, "应为字符串或映射")
    name = _require(item, "name", spot)
    size = item.get("context_size")
    if size is not None and not isinstance(size, int):
        raise ProviderError(f"{spot}.context_size", "应为整数")
    return ManualModel(name=str(name), context_size=size, label=str(item.get("label") or ""))


def _parse_models(raw: Any, where: str) -> tuple[ManualModel, ...]:
    if raw in (None, ""):
        return ()
    if not isinstance(raw, list):
        raise ProviderError(f"{where}.models", "应为列表")
    parsed: list[ManualModel] = []
    for index, item in enumerate(raw):
        model = _parse_model_item(item, f"{where}.models[{index}]")
        if model is not None:
            parsed.append(model)
    return tuple(parsed)


def _parse_discover(raw: Any, where: str) -> str:
    if raw is None or raw == "":
        return "models"
    if isinstance(raw, bool):
        return "models" if raw else "off"
    value = str(raw)
    if value not in DISCOVER_MODES:
        raise ProviderError(f"{where}.discover", f"可选值：{', '.join(DISCOVER_MODES)}")
    return value


def _provider_id(raw: dict[str, Any], where: str) -> str:
    pid = str(_require(raw, "id", where))
    if not ID_PATTERN.match(pid):
        raise ProviderError(
            f"{where}.id", f"{pid!r} 不合法（小写字母/数字/下划线/中划线，≤32 字符）"
        )
    return pid


def _provider_kind(raw: dict[str, Any], where: str) -> str:
    kind = str(_require(raw, "kind", where))
    from devops_agent.model.catalog.kinds import KINDS

    if kind not in KINDS:
        raise ProviderError(
            f"{where}.kind", f"未知协议 {kind!r}；合法值：{', '.join(sorted(KINDS))}"
        )
    return kind


def _provider_key(raw: dict[str, Any], where: str, pid: str) -> str:
    key = raw.get("api_key")
    if key in (None, ""):
        raise ProviderError(f"{where}.api_key", "必填（env:NAME / none / 字面量）")
    value = str(key)
    if not value.startswith("env:") and value != "none":
        logger.warning("providers.%s.api_key 是字面量，建议改为 env:NAME", pid)
    return value


def parse_provider(raw: Any, index: int) -> ProviderSpec:
    where = f"providers[{index}]"
    if not isinstance(raw, dict):
        raise ProviderError(where, "应为映射")
    pid = _provider_id(raw, where)
    kind = _provider_kind(raw, where)
    url = str(raw.get("base_url") or "")
    check_url(url)
    return ProviderSpec(
        id=pid,
        kind=kind,
        base_url=url,
        api_key=_provider_key(raw, where, pid),
        label=str(raw.get("label") or ""),
        discover=_parse_discover(raw.get("discover"), where),
        models=_parse_models(raw.get("models"), where),
    )


@dataclass(frozen=True, slots=True)
class Registry:
    providers: tuple[ProviderSpec, ...]
    default_id: str
    settings: CatalogSettings

    @property
    def anonymous(self) -> bool:
        return len(self.providers) == 1 and self.providers[0].id == DEFAULT_ID

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    def ids(self) -> list[str]:
        return [item.id for item in self.providers]

    def find(self, provider_id: str | None) -> ProviderSpec | None:
        if not provider_id:
            return None
        return next((item for item in self.providers if item.id == provider_id), None)

    def get(self, provider_id: str | None = None) -> ProviderSpec:
        if not provider_id:
            return self.get(self.default_id)
        found = self.find(provider_id)
        if found is None:
            raise ProviderError(
                "provider", f"未知网关 {provider_id!r}；可用：{', '.join(self.ids()) or '（无）'}"
            )
        return found

    def missing_key(self) -> list[str]:
        return [item.id for item in self.providers if item.base_url and not item.has_key]

    def has_any_key(self) -> bool:
        return any(item.configured for item in self.providers)


def _anonymous_discover() -> str:
    raw = (env_str(DISCOVER_ENV) or "").strip().lower()
    if not raw:
        return DEFAULT_ANONYMOUS_DISCOVER
    if raw not in DISCOVER_MODES:
        logger.warning(
            "%s=%r 不认识（可选 %s），按 %s 处理",
            DISCOVER_ENV,
            raw,
            ", ".join(DISCOVER_MODES),
            DEFAULT_ANONYMOUS_DISCOVER,
        )
        return DEFAULT_ANONYMOUS_DISCOVER
    return raw


def anonymous_provider() -> ProviderSpec:
    return ProviderSpec(
        id=DEFAULT_ID,
        kind=env_str(KIND_ENV) or "openai_chat",
        label="默认网关",
        base_url=env_str(BASE_URL_ENV, ""),
        api_key=f"env:{API_KEY_ENV}",
        discover=_anonymous_discover(),
    )


def _parse_all(entries: list[Any]) -> tuple[ProviderSpec, ...]:
    specs: list[ProviderSpec] = []
    seen: set[str] = set()
    for index, item in enumerate(entries):
        spec = parse_provider(item, index)
        if spec.id in seen:
            raise ProviderError(f"providers[{index}].id", f"重复的 id {spec.id!r}")
        seen.add(spec.id)
        specs.append(spec)
    return tuple(specs)


def _settings(catalog_raw: dict[str, Any], default: str) -> CatalogSettings:
    return CatalogSettings(
        enabled=bool(catalog_raw.get("enabled", True)),
        health_check=bool(catalog_raw.get("health_check", False)),
        default=default,
    )


def _registry_entries(raw: dict[str, Any]) -> list[Any]:
    entries = raw.get("providers") or []
    if not isinstance(entries, list):
        raise ProviderError("providers", "应为列表")
    return entries


def _default_id(
    raw: dict[str, Any], catalog_raw: dict[str, Any], specs: tuple[ProviderSpec, ...]
) -> str:
    default = str(raw.get("default") or catalog_raw.get("default") or specs[0].id)
    known = {spec.id for spec in specs}
    if default not in known:
        raise ProviderError(
            "default", f"{default!r} 不在 providers 里；可用：{', '.join(sorted(known))}"
        )
    return default


def _catalog_settings(raw: dict[str, Any]) -> dict[str, Any]:
    catalog_raw = raw.get("catalog") or {}
    if not isinstance(catalog_raw, dict):
        raise ProviderError("catalog", "应为映射")
    return catalog_raw


def _build(raw: dict[str, Any]) -> Registry:
    entries = _registry_entries(raw)
    if not entries:
        return Registry((anonymous_provider(),), DEFAULT_ID, CatalogSettings())
    specs = _parse_all(entries)
    catalog_raw = _catalog_settings(raw)
    default = _default_id(raw, catalog_raw, specs)
    return Registry(specs, default, _settings(catalog_raw, default))


@lru_cache(maxsize=8)
def _load_cached(directory: str, mtime: float, base_url: str, kind: str) -> Registry:
    _ = directory, mtime, base_url, kind
    return _build(read_yaml(PROVIDERS_FILE))


def load_registry() -> Registry:
    path: Path = config_dir() / PROVIDERS_FILE
    mtime = path.stat().st_mtime if path.is_file() else 0.0
    try:
        return _load_cached(
            str(config_dir()),
            mtime,
            env_str(BASE_URL_ENV, ""),
            env_str(KIND_ENV, ""),
        )
    except ProviderError:
        raise
    except Exception as exc:  # noqa: BLE001 - yaml 结构错误转成可读的配置错误
        raise ProviderError(PROVIDERS_FILE, f"加载失败：{type(exc).__name__}: {exc}") from exc


def invalidate() -> None:
    _load_cached.cache_clear()
