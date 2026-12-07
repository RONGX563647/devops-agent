from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import httpx

from devops_agent.model.catalog.cache import CatalogCache, shared
from devops_agent.model.catalog.kinds import kind_of
from devops_agent.model.catalog.normalize import normalize
from devops_agent.model.catalog.schema import DiscoveryItem, DiscoveryResult, ProviderSpec

logger = logging.getLogger(__name__)


TIMEOUT = httpx.Timeout(connect=2.0, read=3.0, write=2.0, pool=2.0)


MAX_CONCURRENCY = 4


BODY_SNIPPET = 200

_semaphore = asyncio.Semaphore(MAX_CONCURRENCY)


def _no_transport() -> httpx.AsyncBaseTransport | None:
    return None


_transport_factory: Callable[[], httpx.AsyncBaseTransport | None] = _no_transport


def set_transport(factory: Callable[[], httpx.AsyncBaseTransport | None]) -> None:
    global _transport_factory
    _transport_factory = factory


CacheKey = tuple[str, str, str]


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _api_url(base: str, path: str) -> str:
    base = base.rstrip("/")
    if base.endswith("/v1") and path.startswith("/v1/"):
        return base + path[len("/v1") :]
    return base + path


def request_parts(spec: ProviderSpec) -> tuple[str, dict[str, str], dict[str, str]]:
    family = kind_of(spec).family
    base = spec.base_url.rstrip("/")
    key = spec.resolved_key or ""
    if family == "ollama":
        return f"{base}/api/tags", {}, {}
    if family == "gemini":
        return _api_url(base, "/models"), {"x-goog-api-key": key}, {}
    if family == "anthropic":
        return (
            _api_url(base, "/v1/models"),
            {"x-api-key": key, "anthropic-version": "2023-06-01"},
            {},
        )
    return _api_url(base, "/models"), {"Authorization": f"Bearer {key}"}, {}


def _code_for(status: int) -> str:
    if status in {401, 403}:
        return "unauthorized"
    if status == 404:
        return "unsupported"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "unavailable"
    return "malformed"


def _payload_code(items: list[DiscoveryItem] | None) -> str:
    if items is None:
        return "malformed"
    return "ok" if items else "empty"


def _snippet(text: str) -> str:
    return text[:BODY_SNIPPET].replace("\n", " ")


async def _request(spec: ProviderSpec, headers: dict[str, str]) -> httpx.Response:
    url, base_headers, params = request_parts(spec)
    merged = {**base_headers, **headers}
    async with httpx.AsyncClient(
        timeout=TIMEOUT, follow_redirects=False, transport=_transport_factory()
    ) as client:
        return await client.get(url, headers=merged, params=params)


def _failure(spec: ProviderSpec, response: httpx.Response) -> DiscoveryResult:
    code = _code_for(response.status_code)
    if code == "malformed":
        logger.warning(
            "模型列表形状异常 %s：HTTP %s %s",
            spec.id,
            response.status_code,
            _snippet(response.text),
        )
    return DiscoveryResult(code=code, fetched_at=now_iso(), http_status=response.status_code)


def _revalidated(spec: ProviderSpec, cache: CatalogCache, key: CacheKey) -> DiscoveryResult | None:
    cached = cache.fresh(key) or cache.older(spec.id, key)
    if cached is None:
        return None
    return replace(cached, code="ok", fetched_at=now_iso(), stale=False)


def _log_payload(spec: ProviderSpec, code: str, response: httpx.Response) -> None:
    if code == "malformed":
        logger.warning("模型列表形状不认识：%s %s", spec.id, _snippet(response.text))
    elif code == "empty":
        logger.info("网关 %s 未返回任何模型", spec.id)


def _success(
    spec: ProviderSpec, cache: CatalogCache, key: CacheKey, response: httpx.Response
) -> DiscoveryResult:
    result = _payload_result(spec, response)

    if result.code == "ok":
        cache.set_etag(key, response.headers.get("etag", ""))
    return result


def _payload_result(spec: ProviderSpec, response: httpx.Response) -> DiscoveryResult:
    status = response.status_code
    try:
        payload: Any = response.json()
    except ValueError:
        logger.warning("模型列表不是 JSON：%s %s", spec.id, _snippet(response.text))
        return DiscoveryResult(code="malformed", fetched_at=now_iso(), http_status=status)
    items = normalize(payload, kind_of(spec).family)
    code = _payload_code(items)
    _log_payload(spec, code, response)
    return DiscoveryResult(
        items=tuple(items or ()), code=code, fetched_at=now_iso(), http_status=status
    )


async def _fetch(spec: ProviderSpec, cache: CatalogCache, key: CacheKey) -> DiscoveryResult:
    etag = cache.etag(key)
    response = await _request(spec, {"If-None-Match": etag} if etag else {})
    if response.status_code == 304:
        revalidated = _revalidated(spec, cache, key)
        if revalidated is not None:
            return revalidated
        response = await _request(spec, {})
    if response.status_code != 200:
        return _failure(spec, response)
    return _success(spec, cache, key, response)


async def _fetch_guarded(spec: ProviderSpec, store: CatalogCache, key: CacheKey) -> DiscoveryResult:
    try:
        async with _semaphore:
            return await _fetch(spec, store, key)
    except httpx.HTTPError as exc:
        logger.warning("模型发现失败 %s：%s: %s", spec.id, type(exc).__name__, exc)
    except Exception:  # noqa: BLE001 - 发现永不抛：一个网关的异常不该让面板 500
        logger.warning("模型发现异常 %s", spec.id, exc_info=True)
    return DiscoveryResult(code="unavailable", fetched_at=now_iso())


def _fallback(
    store: CatalogCache, spec: ProviderSpec, key: CacheKey, result: DiscoveryResult
) -> DiscoveryResult:
    fallback = store.older(spec.id, key)
    if fallback is not None and fallback.items:
        return replace(fallback, code=result.code, stale=True, http_status=result.http_status)
    return result


async def discover(
    spec: ProviderSpec, *, force: bool = False, cache: CatalogCache | None = None
) -> DiscoveryResult:
    store = cache if cache is not None else shared()
    if not spec.configured:
        return DiscoveryResult(code="not_configured", fetched_at=now_iso())
    key: CacheKey = (spec.id, spec.base_url, spec.key_fingerprint)
    if not force:
        hit = store.fresh(key)
        if hit is not None:
            return hit
    result = await _fetch_guarded(spec, store, key)
    store.put(key, result)
    if result.code in {"ok", "empty"}:
        return result
    return _fallback(store, spec, key, result)


async def probe(spec: ProviderSpec) -> DiscoveryResult:
    if not spec.configured:
        return DiscoveryResult(code="not_configured", fetched_at=now_iso())
    try:
        async with _semaphore:
            response = await _request(spec, {})
    except httpx.HTTPError as exc:
        logger.warning("探活失败 %s：%s: %s", spec.id, type(exc).__name__, exc)
        return DiscoveryResult(code="unavailable", fetched_at=now_iso())
    except Exception:  # noqa: BLE001 - 与 discover 同口径：探活不该让面板 500
        logger.warning("探活异常 %s", spec.id, exc_info=True)
        return DiscoveryResult(code="unavailable", fetched_at=now_iso())
    if response.status_code != 200:
        return _failure(spec, response)
    return _payload_result(spec, response)


async def discover_many(
    specs: list[ProviderSpec], *, force: bool = False, cache: CatalogCache | None = None
) -> dict[str, DiscoveryResult]:
    results = await asyncio.gather(*(discover(spec, force=force, cache=cache) for spec in specs))
    return {spec.id: result for spec, result in zip(specs, results, strict=True)}
