from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast, get_args

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from devops_agent.config import environment
from devops_agent.config import schema as config_schema
from devops_agent.config.environment import ENV_SPECS
from devops_agent.config.registry import DOMAIN_META, ConfigClass
from devops_agent.config.store.errors import UnknownDomain

Hot = Literal["immediate", "next_turn", "restart"]


ENV_BACKENDS = ("auto", "mem0", "agentic", "local", "off")


@dataclass(frozen=True, slots=True)
class DomainSpec:
    key: str
    title: str
    section: str
    model: str
    writable: bool = True
    hot: Hot = "immediate"
    note: str = ""

    managed_by: str = ""

    root: bool = False


DOMAINS: tuple[DomainSpec, ...] = tuple(
    DomainSpec(
        key=meta.key,
        title=meta.title,
        section=meta.section,
        model=meta.model_cls.__name__ if meta.model_cls else "",
        writable=meta.writable,
        hot=meta.hot,  # type: ignore[arg-type]
        note=meta.note,
        managed_by=meta.managed_by,
        root=meta.root,
    )
    for meta in DOMAIN_META
    if meta.cls in (ConfigClass.RUNTIME, ConfigClass.REVIEWED)
)

BY_KEY: dict[str, DomainSpec] = {spec.key: spec for spec in DOMAINS}


_OVERLAY_DOMAINS: frozenset[str] = frozenset({"memory", "capability", "sandbox", "workspace"})


ENV_OVERLAY: dict[str, tuple[tuple[str, str, str, tuple[str, ...]], ...]] = {
    domain: tuple(
        (
            spec.config_key[len(domain) + 1 :],
            spec.name,
            spec.kind,
            spec.choices,
        )
        for spec in ENV_SPECS
        if spec.config_key.startswith(f"{domain}.")
    )
    for domain in _OVERLAY_DOMAINS
}


MODELS: dict[str, type[BaseModel]] = {
    "HealthPolicy": config_schema.HealthPolicy,
    "InputPolicy": config_schema.InputPolicy,
    "MemoryPolicy": config_schema.MemoryPolicy,
    "GatewayPolicy": config_schema.GatewayPolicy,
    "RuntimePolicy": config_schema.RuntimePolicy,
    "ModelSettings": config_schema.ModelSettings,
    "SandboxPolicy": config_schema.SandboxPolicy,
    "WorkspacePolicy": config_schema.WorkspacePolicy,
    "CapabilityPolicy": config_schema.CapabilityPolicy,
}


def model_for(spec: DomainSpec) -> type[BaseModel]:
    return MODELS[spec.model]


def yaml_segment(spec: DomainSpec) -> str | None:
    return None if spec.root else spec.section


def spec_of(domain: str) -> DomainSpec:
    spec = BY_KEY.get(domain)
    if spec is None:
        raise UnknownDomain(domain)
    return spec


def defaults_of(spec: DomainSpec) -> dict[str, Any]:
    return model_for(spec)().model_dump()


def _constraint(field: FieldInfo, name: str) -> float | int | None:
    for item in field.metadata:
        value = getattr(item, name, None)
        if value is not None:
            return cast(float | int, value)
    return None


def _leaf_bounds(annotation: Any) -> dict[str, Any]:
    bounds: dict[str, Any] = {}
    options = [arg for arg in get_args(annotation) if isinstance(arg, str)]
    if options:
        bounds["options"] = options
    return bounds


def _field_bounds(field: FieldInfo) -> dict[str, Any]:
    bounds = _leaf_bounds(field.annotation)
    for source, target in (
        ("ge", "min"),
        ("gt", "min_exclusive"),
        ("le", "max"),
        ("lt", "max_exclusive"),
    ):
        value = _constraint(field, source)
        if value is not None:
            bounds[target] = value
    return bounds


def bounds_of(spec: DomainSpec) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    _walk_bounds(model_for(spec), "", out)
    return out


def _walk_bounds(model: type[BaseModel], prefix: str, out: dict[str, dict[str, Any]]) -> None:
    for name, field in model.model_fields.items():
        key = f"{prefix}{name}"
        annotation = field.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            _walk_bounds(annotation, f"{key}.", out)
            continue
        bounds = _field_bounds(field)
        if bounds:
            out[key] = bounds


def _coerce_env(kind: str, raw: str, allowed: tuple[str, ...]) -> Any:
    if kind == "bool":
        return environment.parse_bool(raw)
    if kind == "list":
        items = environment.parse_list(raw)
        return items or None
    if kind == "int":
        return environment.parse_int(raw)
    if kind == "float":
        return environment.parse_float(raw)
    if not allowed or raw in allowed:
        return raw
    return None


def env_overlay(domain: str) -> dict[str, Any]:
    import os

    values: dict[str, Any] = {}
    for key, name, kind, allowed in ENV_OVERLAY.get(domain, ()):
        raw = os.environ.get(name)
        if raw is None or raw == "":
            continue
        value = _coerce_env(kind, raw, allowed)
        if value is not None:
            values[key] = value
    return values


__all__ = [
    "BY_KEY",
    "DOMAINS",
    "ENV_OVERLAY",
    "MODELS",
    "DomainSpec",
    "Hot",
    "bounds_of",
    "defaults_of",
    "env_overlay",
    "model_for",
    "spec_of",
    "yaml_segment",
]
