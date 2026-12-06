"""应用级依赖容器与状态视图 —— 低环、零框架的稳定契约。

为什么协议在 `ports` 而不是 `app`：`app` 是 ring 5 的组合根，`conversation` /
`capability` / `workspace` / `telemetry` 都在更低环，按规则 D1 **不能反向 import
组合根**。它们需要「拿运行时、拿设置、看就绪状态」，只能依赖这里定义的只读契约，
具体容器由组合根构造后挂在 `app.state.container` 上。

四件事分开说清楚：

- `Readiness` 是跨模块共享的就绪词汇：初始化中 / 就绪 / 失败。原先它被拆成
  `sandbox_pending`、`sandbox_error`、`execution` 三个字段由消费方各自拼装，
  新增状态必然漏改一处；
- `Container` 是显式服务解析协议：只按类型取已注册的实现，没有反射、没有自动
  构造、没有第三方容器。测试可以塞替身，生产由组合根注册；
- `AppStatus` 是消费方需要的只读快照（就绪、执行面、沙箱错误），字段类型用
  `object` 是有意的——`ports` 不能 import 业务模块，具体类型由调用方按所在环
  自行收窄；
- `QualitySamples` / `CapabilityHealth` 是旁路供应者：`telemetry` 取质量样本、
  `conversation` 取能力健康，都不该反向依赖 `evaluation` / `capability`。

`container_of` 用 duck typing 读 `request.app.state`，因此本模块不需要 import
FastAPI/Starlette；拿不到容器时抛编程错误，而不是静默降级成一套默认实现。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, TypeVar, runtime_checkable

T = TypeVar("T")


class Readiness(StrEnum):
    """执行面就绪状态；消费方只认这三个值。"""

    INITIALIZING = "initializing"
    READY = "ready"
    FAILED = "failed"


class ServiceMissing(RuntimeError):
    """容器里没有这个服务的实现：属于装配错误，不是运行时业务失败。"""


@runtime_checkable
class Container(Protocol):
    """按类型解析已注册的进程级服务（显式注册，无自动构造）。"""

    def resolve(self, service: type[T] | object) -> T:
        """取一个必需服务；缺失时抛 `ServiceMissing`。

        参数刻意允许 `object`：注册键经常是 Protocol 类，而 mypy 的 `type[T]`
        不接受抽象类（`type-abstract`）。返回类型仍由 `type[T]` 分支推断。
        """
        ...

    def resolve_optional(self, service: type[T] | object) -> T | None:
        """取一个可选服务；缺失时返回 `None`（如尚未初始化的沙箱）。"""
        ...


@runtime_checkable
class AppStatus(Protocol):
    """跨模块可见的应用状态快照（只读）。"""

    readiness: Readiness
    sandbox_pending: bool
    sandbox_error: object | None
    sandbox_manager: object | None
    execution: object | None


class QualitySamples(Protocol):
    """健康分质量维度的机器样本：每项 `(通过率, 权重)`。"""

    def __call__(self) -> list[tuple[float, float]]: ...


class CapabilityHealth(Protocol):
    """能力中心的健康摘要；由组合根从能力服务上取。"""

    def __call__(self) -> dict[str, object]: ...


class SandboxRecovery(Protocol):
    """执行面恢复：重试初始化，并把就绪状态写回应用状态。

    为什么需要单独一个端口：`SandboxManager.retry()` 只清缓存重探沙箱，而
    「启动失败后对话端点还要 503」这件事由应用级状态（`sandbox_error` /
    `runtime`）决定 —— 两者都在 `execution` 之外，只能由组合根那段代码一起改。

    实现住在 `app`（ring 5，能同时看见 execution 与 conversation）；消费方在
    `execution` 的 HTTP 适配器里，靠容器按类型解析，不反向 import 组合根。
    """

    async def recover(self) -> None:
        """重试执行面初始化；成功则就绪，失败则把原因写进应用状态。"""
        ...


def container_of(host: object) -> Container:
    """从 FastAPI 的 Request/App（或任意带 `.app.state` 的对象）取依赖容器。

    参数用 `object` 而不是 `Request`：`ports` 是框架无关层，不能为了一个类型注解
    把 starlette 拉进所有导入 `ports` 的单测。
    """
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
