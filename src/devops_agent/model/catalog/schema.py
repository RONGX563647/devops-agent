from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from devops_agent.config import env_dynamic

DEFAULT_CONTEXT_SIZE = 128_000


DISCOVER_MODES: tuple[str, ...] = ("models", "manual", "off")


CODES: tuple[str, ...] = (
    "ok",
    "not_configured",
    "unauthorized",
    "unsupported",
    "rate_limited",
    "unavailable",
    "empty",
    "malformed",
)


class ProviderError(ValueError):
    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


@dataclass(frozen=True, slots=True)
class KindSpec:
    model_cls: type
    credential_cls: type
    family: str

    url_field: str | None = "base_url"


@dataclass(frozen=True, slots=True)
class ManualModel:
    name: str
    context_size: int | None = None
    label: str = ""


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    id: str
    kind: str
    base_url: str
    api_key: str
    label: str = ""
    discover: str = "models"
    models: tuple[ManualModel, ...] = ()

    @property
    def display(self) -> str:
        return self.label or self.id

    @property
    def key_env(self) -> str | None:
        return self.api_key[4:] if self.api_key.startswith("env:") else None

    @property
    def resolved_key(self) -> str | None:
        if self.api_key == "none":
            return ""
        if self.api_key.startswith("env:"):
            return env_dynamic(self.api_key[4:]) or None
        return self.api_key or None

    @property
    def has_key(self) -> bool:
        return self.resolved_key is not None

    @property
    def key_fingerprint(self) -> str:
        key = self.resolved_key
        if not key:
            return ""
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]

    @property
    def host(self) -> str:
        try:
            return urlsplit(self.base_url).hostname or ""
        except ValueError:
            return ""

    @property
    def safe_url(self) -> str:
        try:
            parts = urlsplit(self.base_url)
        except ValueError:
            return ""
        if not parts.scheme:
            return ""
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))

    @property
    def configured(self) -> bool:
        return bool(self.base_url) and self.has_key


@dataclass(frozen=True, slots=True)
class DiscoveryItem:
    id: str
    label: str = ""
    created_at: str = ""
    context_size: int | None = None
    output_size: int | None = None
    input_types: tuple[str, ...] = ()
    output_types: tuple[str, ...] = ()
    status: str = "implicitly_active"
    origin: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "label": self.label or self.id,
            "created_at": self.created_at or None,
            "context_size": self.context_size,
            "output_size": self.output_size,
            "input_types": list(self.input_types),
            "status": self.status,
            "origin": self.origin,
        }


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    items: tuple[DiscoveryItem, ...] = ()
    code: str = "ok"
    fetched_at: str = ""
    stale: bool = False
    http_status: int | None = None

    @property
    def ok(self) -> bool:
        return self.code == "ok"

    def as_dict(self) -> dict[str, object]:
        return {
            "fetched_at": self.fetched_at,
            "stale": self.stale,
            "code": self.code,
            "http_status": self.http_status,
            "total": len(self.items),
            "items": [item.as_dict() for item in self.items],
        }


@dataclass(frozen=True, slots=True)
class Capability:
    context_size: int
    output_size: int | None = None
    input_types: tuple[str, ...] = ("text/plain",)
    output_types: tuple[str, ...] = ("text/plain",)
    status: str = "implicitly_active"
    label: str = ""
    parameter_schema: dict[str, object] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    matched_by: str = "none"
    matched_card: str | None = None
    deprecated_at: str = ""

    def source_of(self, key: str) -> str:
        return self.sources.get(key, "")

    def as_dict(self) -> dict[str, object]:
        return {
            "context_size": self.context_size,
            "output_size": self.output_size,
            "input_types": list(self.input_types),
            "output_types": list(self.output_types),
            "status": self.status,
            "label": self.label,
            "parameter_schema": self.parameter_schema,
            "deprecated_at": self.deprecated_at or None,
        }


@dataclass(frozen=True, slots=True)
class CatalogSettings:
    enabled: bool = True
    health_check: bool = False
    default: str = ""
