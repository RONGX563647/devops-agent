from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from devops_agent.model.catalog.schema import DiscoveryItem, DiscoveryResult

logger = logging.getLogger(__name__)


TTL_OK = 300.0

TTL_FAIL = 30.0

TTL_UNSUPPORTED = 3600.0


DISK_KEYS = ("id", "label", "created_at")

_CACHE_ROOT = Path(__file__).resolve().parents[4] / "workspace" / "model_catalog"


def ttl_for(code: str) -> float:
    if code == "ok":
        return TTL_OK
    if code == "unsupported":
        return TTL_UNSUPPORTED
    return TTL_FAIL


@dataclass(frozen=True, slots=True)
class _Entry:
    result: DiscoveryResult
    expires_at: float


def _disk_path(provider_id: str, root: Path) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in provider_id)
    return root / f"{safe}.json"


def _to_disk(result: DiscoveryResult) -> dict[str, Any]:
    return {
        "fetched_at": result.fetched_at,
        "code": result.code,
        "items": [{key: item.as_dict()[key] for key in DISK_KEYS} for item in result.items],
    }


def _cache_item(item: Any, provider_id: str) -> DiscoveryItem | None:
    if not isinstance(item, dict) or not item.get("id"):
        return None
    return DiscoveryItem(
        id=str(item["id"]),
        label=str(item.get("label") or ""),
        created_at=str(item.get("created_at") or ""),
        origin=provider_id,
    )


def _as_mapping(raw: Any) -> dict[str, Any] | None:
    return raw if isinstance(raw, dict) else None


def _items_of(raw: dict[str, Any]) -> list[Any] | None:
    items = raw.get("items")
    return items if isinstance(items, list) else None


def _cache_items(items: list[Any], provider_id: str) -> tuple[DiscoveryItem, ...]:
    parsed = [_cache_item(item, provider_id) for item in items]
    return tuple(entry for entry in parsed if entry is not None)


def _from_disk(provider_id: str, raw: Any) -> DiscoveryResult | None:
    payload = _as_mapping(raw)
    if payload is None:
        return None
    items = _items_of(payload)
    if items is None:
        return None
    return DiscoveryResult(
        items=_cache_items(items, provider_id),
        code=str(payload.get("code") or "ok"),
        fetched_at=str(payload.get("fetched_at") or ""),
        stale=True,
    )


class CatalogCache:
    def __init__(self, root: Path | None = None) -> None:
        self._root = root if root is not None else _CACHE_ROOT
        self._entries: dict[tuple[str, str, str], _Entry] = {}

        self._last_good: dict[tuple[str, str, str], DiscoveryResult] = {}

        self._etags: dict[tuple[str, str, str], str] = {}
        self._disk_loaded: set[str] = set()

    def etag(self, key: tuple[str, str, str]) -> str:
        return self._etags.get(key, "")

    def set_etag(self, key: tuple[str, str, str], value: str) -> None:
        if value:
            self._etags[key] = value
        else:
            self._etags.pop(key, None)

    def fresh(
        self, key: tuple[str, str, str], *, now: float | None = None
    ) -> DiscoveryResult | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if (now if now is not None else time.monotonic()) >= entry.expires_at:
            return None
        return entry.result

    def older(self, provider_id: str, key: tuple[str, str, str]) -> DiscoveryResult | None:
        good = self._last_good.get(key)
        if good is not None:
            return replace(good, stale=True)
        entry = self._entries.get(key)
        if entry is not None and entry.result.code in {"ok", "empty"}:
            return replace(entry.result, stale=True)
        return self.from_disk(provider_id)

    def put(self, key: tuple[str, str, str], result: DiscoveryResult) -> None:
        ttl = ttl_for(result.code)
        self._entries[key] = _Entry(result=result, expires_at=time.monotonic() + ttl)

        if result.code in {"ok", "empty"}:
            self._last_good[key] = result
            self.save_disk(key[0], result)

    def clear(self) -> None:
        self._entries.clear()
        self._last_good.clear()
        self._etags.clear()
        self._disk_loaded.clear()

    def from_disk(self, provider_id: str) -> DiscoveryResult | None:
        if provider_id in self._disk_loaded and provider_id not in {k[0] for k in self._entries}:
            pass
        path = _disk_path(provider_id, self._root)
        if not path.is_file():
            self._disk_loaded.add(provider_id)
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("模型列表缓存损坏，忽略：%s", path, exc_info=True)
            return None
        return _from_disk(provider_id, raw)

    def save_disk(self, provider_id: str, result: DiscoveryResult) -> None:
        path = _disk_path(provider_id, self._root)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(_to_disk(result), ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
        except OSError:
            logger.warning("模型列表缓存写入失败：%s", path, exc_info=True)


_shared: CatalogCache | None = None


def shared() -> CatalogCache:
    global _shared
    if _shared is None:
        _shared = CatalogCache()
    return _shared
