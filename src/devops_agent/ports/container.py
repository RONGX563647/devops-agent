from __future__ import annotations

from enum import StrEnum
from typing import Protocol, TypeVar, runtime_checkable

T = TypeVar("T")


class Readiness(StrEnum):
    INITIALIZING = "initializing"
    READY = "ready"
    FAILED = "failed"


class ServiceMissing(RuntimeError):
    pass


@runtime_checkable
class Container(Protocol):
    def resolve(self, service: type[T] | object) -> T: ...

    def resolve_optional(self, service: type[T] | object) -> T | None: ...


@runtime_checkable
class AppStatus(Protocol):
    readiness: Readiness
    sandbox_pending: bool
    sandbox_error: object | None
    sandbox_manager: object | None
    execution: object | None


class QualitySamples(Protocol):
    def __call__(self) -> list[tuple[float, float]]: ...


class CapabilityHealth(Protocol):
    def __call__(self) -> dict[str, object]: ...


class SandboxRecovery(Protocol):
    async def recover(self) -> None: ...


def container_of(host: object) -> Container:
    app = getattr(host, "app", host)
    state = getattr(app, "state", None)
    container = getattr(state, "container", None)
    if not isinstance(container, Container):
        raise RuntimeError(
            "依赖容器未装配：请通过 create_app() 或 ApplicationContainer.install() 启动应用"
        )
    return container


__all__ = [
    "AppStatus",
    "CapabilityHealth",
    "Container",
    "QualitySamples",
    "Readiness",
    "SandboxRecovery",
    "ServiceMissing",
    "container_of",
]
