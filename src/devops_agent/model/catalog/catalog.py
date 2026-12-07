from __future__ import annotations

import logging
from typing import Any

from devops_agent.model.catalog.cache import CatalogCache, shared
from devops_agent.model.catalog.cards import all_card_names, cards_for, match
from devops_agent.model.catalog.discover import discover
from devops_agent.model.catalog.kinds import kinds_payload
from devops_agent.model.catalog.merge import merge
from devops_agent.model.catalog.registry import Registry, load_registry
from devops_agent.model.catalog.schema import (
    Capability,
    DiscoveryItem,
    DiscoveryResult,
    ProviderError,
    ProviderSpec,
)

logger = logging.getLogger(__name__)


def cache_key(spec: ProviderSpec) -> tuple[str, str, str]:
    return (spec.id, spec.base_url, spec.key_fingerprint)


class Catalog:
    def __init__(self, cache: CatalogCache | None = None) -> None:
        self._cache = cache if cache is not None else shared()

    @property
    def registry(self) -> Registry:
        return load_registry()

    def default_context_auto(self) -> bool:
        registry = self.registry
        return registry.enabled and not registry.anonymous

    def _spec(self, provider_id: str) -> ProviderSpec:
        return self.registry.get(provider_id or None)

    def _manual_item(self, spec: ProviderSpec, model: str) -> DiscoveryItem | None:
        for item in spec.models:
            if item.name == model:
                return DiscoveryItem(
                    id=item.name,
                    label=item.label or item.name,
                    context_size=item.context_size,
                    origin="manual",
                )
        return None

    def _cached_item(self, spec: ProviderSpec, model: str) -> DiscoveryItem | None:
        if spec.discover == "manual":
            return self._manual_item(spec, model)
        if spec.discover == "off":
            return None
        result = self._cache.older(spec.id, cache_key(spec))
        if result is None:
            return None
        for item in result.items:
            if item.id == model:
                return item
        return None

    def capability(self, provider_id: str, model: str) -> Capability | None:
        registry = self.registry
        if not registry.enabled or not model:
            return None
        try:
            spec = self._spec(provider_id)
        except ProviderError:
            logger.warning("未知网关 %r，能力合并跳过", provider_id)
            return None
        card, matched_by = match(cards_for(spec.kind), model)
        return merge(
            spec.id,
            model,
            discovered=self._cached_item(spec, model),
            card=card,
            matched_by=matched_by,
        )

    def providers_payload(self) -> dict[str, Any]:
        registry = self.registry
        items: list[dict[str, Any]] = []
        for spec in registry.providers:
            result = self._cache.older(spec.id, cache_key(spec))
            items.append(
                {
                    "id": spec.id,
                    "kind": spec.kind,
                    "label": spec.display,
                    "base_url_host": spec.host,
                    "discover": spec.discover,
                    "has_key": spec.has_key,
                    "key_fingerprint": spec.key_fingerprint,
                    "models": len(result.items) if result else 0,
                    "last_check": (
                        {"at": result.fetched_at, "code": result.code} if result else None
                    ),
                }
            )
        return {
            "default": registry.default_id,
            "anonymous": registry.anonymous,
            "enabled": registry.enabled,
            "items": items,
            "kinds": kinds_payload(),
        }

    def known_models(self, provider_id: str) -> list[str]:
        spec = self._spec(provider_id)
        if spec.discover == "off":
            return list(all_card_names(spec.kind))
        if spec.discover == "manual":
            return [item.name for item in spec.models]
        result = self._cache.older(spec.id, cache_key(spec))
        return [item.id for item in result.items] if result else []

    def _items_for(self, spec: ProviderSpec, result: DiscoveryResult | None) -> list[DiscoveryItem]:
        if spec.discover == "off":
            return [
                DiscoveryItem(id=name, label=name, origin="card")
                for name in all_card_names(spec.kind)
            ]
        if spec.discover == "manual":
            return [
                DiscoveryItem(
                    id=item.name,
                    label=item.label or item.name,
                    context_size=item.context_size,
                    origin="manual",
                )
                for item in spec.models
            ]
        return list(result.items) if result else []

    def _decorate(self, spec: ProviderSpec, item: DiscoveryItem) -> dict[str, Any]:
        cap = self.capability(spec.id, item.id)
        payload = item.as_dict()
        payload["context_size"] = cap.context_size if cap else item.context_size
        payload["status"] = cap.status if cap else item.status
        payload["matched_by"] = cap.matched_by if cap else "none"
        return payload

    def _matching(self, items: list[DiscoveryItem], query: str) -> list[DiscoveryItem]:
        if not query:
            return items
        needle = query.lower()
        return [item for item in items if needle in item.id.lower() or needle in item.label.lower()]

    @staticmethod
    def _page(items: list[DiscoveryItem], offset: int, limit: int) -> list[DiscoveryItem]:
        if limit <= 0:
            return items[offset:]
        return items[offset : offset + limit]

    async def models(
        self,
        provider_id: str,
        *,
        query: str = "",
        limit: int = 200,
        offset: int = 0,
        result: DiscoveryResult | None = None,
    ) -> dict[str, Any]:
        spec = self._spec(provider_id)
        if result is None and spec.discover == "models":
            result = await discover(spec)
        items = self._matching(self._items_for(spec, result), query)
        total = len(items)
        page = self._page(items, offset, limit)
        return {
            "provider": spec.id,
            "fetched_at": result.fetched_at if result else "",
            "stale": bool(result.stale) if result else False,
            "code": result.code if result else "ok",
            "http_status": result.http_status if result else None,
            "total": total,
            "items": [self._decorate(spec, item) for item in page],
        }

    async def refresh(self, provider_id: str) -> dict[str, Any]:
        spec = self._spec(provider_id)
        if spec.discover != "models":
            return await self.models(provider_id)
        result = await discover(spec, force=True)
        return await self.models(provider_id, result=result)

    def card(self, provider_id: str, model: str) -> dict[str, Any]:
        spec = self._spec(provider_id)
        cap = self.capability(spec.id, model)
        if cap is None:
            cap = merge(spec.id, model, calibrated=False)
        return {
            "provider": spec.id,
            "model": model,
            "capability": cap.as_dict(),
            "sources": dict(cap.sources),
            "matched_by": cap.matched_by,
            "matched_card": cap.matched_card,
        }

    def status(self) -> dict[str, Any]:
        registry = self.registry
        codes: dict[str, str] = {}
        last = ""
        stale = False
        for spec in registry.providers:
            result = self._cache.older(spec.id, cache_key(spec))
            if result is None:
                continue
            codes[spec.id] = result.code
            last = max(last, result.fetched_at)
            stale = stale or result.stale
        return {
            "providers": len(registry.providers),
            "missing_key": registry.missing_key(),
            "last_refresh": last,
            "stale": stale,
            "codes": codes,
            "enabled": registry.enabled,
            "anonymous": registry.anonymous,
        }

    def has_any_key(self) -> bool:
        return self.registry.has_any_key()


_catalog: Catalog | None = None


def get_catalog() -> Catalog:
    global _catalog
    if _catalog is None:
        _catalog = Catalog()
    return _catalog


def reset(*, cache: CatalogCache | None = None) -> Catalog:
    global _catalog
    _catalog = Catalog(cache)
    return _catalog
