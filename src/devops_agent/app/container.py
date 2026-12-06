"""应用容器 —— 显式注册、按类型解析，组合根唯一的事实源。

设计取舍（ADR-0009）：

- **不引入第三方 DI 框架**：依赖图很小，反射/装饰器注入会让「谁提供了什么」
  重新变成隐式知识。这里只有一张 `类型 → provider` 表，阅读成本为零；
- **不自动构造**：未注册的类型直接抛 `ServiceMissing`，而不是猜一个默认实现；
- **`AppState` 同时就是 `app.state`**：字段名与旧实现保持一致，消费方和既有测试
  按属性写入的就是容器读到的同一份对象，不存在「双写漂移」；
- **就绪状态收敛成 `Readiness`**：`sandbox_pending` 变成派生属性，旧测试仍可写，
  但内部只有一份状态；
- **跨环消费走 `ports` 里的协议**：`conversation` / `workspace` / `telemetry` 不能
  import 本模块（ring 5），它们只依赖 `ports.AppStatus` / `Container` 等只读契约。

装配顺序只有一条：先 `AppState`，再 `ApplicationContainer(state)`（构造时把
`state.container` 指回自己），最后把 `state` 装到 `app.state`。任何一步失败都是
编程错误，直接抛出——降级属于生命周期层，不属于容器。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

from fastapi import FastAPI

from devops_agent.capability import CapabilityService, CapabilityServiceFactory
from devops_agent.config import load_workspace
from devops_agent.conversation.ports import AgentRuntime, EchoRuntime
from devops_agent.conversation.sessions import SessionRegistry
from devops_agent.conversation.settings import Settings
from devops_agent.execution import ExecutionTarget, SandboxManager, SandboxUnavailable
from devops_agent.ports import (
    AppStatus,
    CapabilityHealth,
    Container,
    PendingRunStore,
    QualitySamples,
    Readiness,
    RunTrackerFactory,
    SandboxRecovery,
    ServiceMissing,
)
from devops_agent.telemetry import PendingStore, RunRecorder
from devops_agent.workspace import WorkspaceService


@dataclass
class AppState:
    """进程级应用状态；既是 `app.state`，也是容器的解析来源。

    字段顺序按「装配期固定 → 生命周期可变 → 内部缓存」排列。`sandbox_pending`
    不存成字段：它由 `Readiness` 派生，避免三处状态各说各话。
    """

    # 装配期固定
    runtime: AgentRuntime = field(default_factory=EchoRuntime)
    settings: Settings = field(default_factory=Settings)
    run_tracker_factory: RunTrackerFactory | None = None
    pending_store: PendingRunStore = field(default_factory=PendingStore)
    machine_samples: QualitySamples | None = None
    workspace_service: WorkspaceService | None = None
    capability_service_factory: CapabilityServiceFactory | None = None
    # 生命周期可变
    readiness: Readiness = Readiness.READY
    execution: ExecutionTarget | None = None
    sandbox_manager: SandboxManager | None = None
    sandbox_error: SandboxUnavailable | None = None
    # 执行面恢复入口（由生命周期注册）：重试要连应用级状态一起翻新，
    # 那是 `app` 的职责，别的模块只能按端口调用。
    sandbox_recovery: SandboxRecovery | None = None
    # 懒建缓存：注册表与它基于哪个 runtime 一起记，替换 runtime 后自动重建
    sessions: SessionRegistry | None = None
    sessions_base: object | None = None
    # 容器自身（不参与 repr，避免自引用刷屏）
    container: Container | None = field(default=None, repr=False)

    @property
    def sandbox_pending(self) -> bool:
        """执行面是否仍在初始化（兼容旧字段名，读的是 `Readiness`）。"""
        return self.readiness is Readiness.INITIALIZING

    @sandbox_pending.setter
    def sandbox_pending(self, value: bool) -> None:
        if value:
            self.readiness = Readiness.INITIALIZING
        else:
            self.readiness = Readiness.FAILED if self.sandbox_error else Readiness.READY


class ApplicationContainer:
    """`Container` + `AppStatus` 的具体实现；只做解析和状态转发。"""

    def __init__(self, state: AppState) -> None:
        self.state = state
        state.container = self

    # ------------------------------------------------------------ AppStatus

    @property
    def readiness(self) -> Readiness:
        return self.state.readiness

    @property
    def sandbox_pending(self) -> bool:
        return self.state.sandbox_pending

    @property
    def sandbox_error(self) -> object | None:
        return self.state.sandbox_error

    @property
    def sandbox_manager(self) -> object | None:
        return self.state.sandbox_manager

    @property
    def execution(self) -> object | None:
        return self.state.execution

    # ------------------------------------------------------------- resolve

    def _providers(self) -> dict[type[Any], Callable[[], Any]]:
        """类型 → provider。每次解析现读 `AppState`，因此生命周期替换立即生效。"""
        return {
            AgentRuntime: lambda: self.state.runtime,
            Settings: lambda: self.state.settings,
            RunTrackerFactory: lambda: self.state.run_tracker_factory,
            PendingRunStore: lambda: self.state.pending_store,
            QualitySamples: lambda: self.state.machine_samples,
            WorkspaceService: self._workspace_service,
            SandboxManager: lambda: self.state.sandbox_manager,
            SandboxRecovery: lambda: self.state.sandbox_recovery,
            CapabilityServiceFactory: lambda: self.state.capability_service_factory,
            # 返回 probe 本身（可调用对象），而不是立即求值：消费方决定何时读库
            CapabilityHealth: lambda: self._capability_probe,
            AppStatus: lambda: self,
            Container: lambda: self,
        }

    def resolve(self, service: type[Any] | object) -> Any:
        """取必需服务；provider 不存在或返回 None 都视为装配错误。"""
        value = self.resolve_optional(service)
        if value is None:
            raise ServiceMissing(f"容器缺少服务：{getattr(service, '__name__', service)}")
        return value

    def resolve_optional(self, service: type[Any] | object) -> Any:
        """取可选服务；缺失返回 None（例如尚未初始化的沙箱）。"""
        provider = self._providers().get(cast(type[Any], service))
        return provider() if provider is not None else None

    # ------------------------------------------------------------ providers

    def _workspace_service(self) -> WorkspaceService:
        """工作区服务：注入优先；未注入时按当前配置构造（不缓存，便于测试切配置）。"""
        return self.state.workspace_service or WorkspaceService(load_workspace())

    def _capability_probe(self) -> dict[str, object]:
        """能力中心健康摘要；组合根已注入工厂，这里只做类型收窄。"""
        factory = self.state.capability_service_factory
        if factory is None:
            raise ServiceMissing("capability_service_factory")
        service: CapabilityService = factory()
        return service.health()

    # -------------------------------------------------------------- 装配

    @classmethod
    def install(cls, app: FastAPI, **overrides: Any) -> ApplicationContainer:
        """建默认状态与容器并装到 `app.state`；测试/嵌入式入口共用这一条路径。"""
        state = AppState(**overrides)
        container = cls(state)
        # 强类型状态替代 Starlette State；消费方按属性读写，语义不变
        app.state = state  # type: ignore[assignment]
        return container


def build_state(*, runtime: AgentRuntime | None = None) -> AppState:
    """按部署配置构造状态；初始视为就绪，生命周期启动时再显式切到初始化中。

    不能在构造期置 `INITIALIZING`：`TestClient(app)` 不进入 lifespan，测试/嵌入式
    入口会永远停在「初始化中」。真正的 pending 只由 `ExecutionLifecycle` 在远程
    后台初始化窗口内设置。
    """
    return AppState(
        runtime=runtime or EchoRuntime(),
        settings=Settings.load(),
        # RunRecorder 的构造签名是 Mapping/ dict 的协变细节，运行时契约一致
        run_tracker_factory=cast(RunTrackerFactory, RunRecorder),
        pending_store=PendingStore(),
        readiness=Readiness.READY,
    )


__all__ = ["AppState", "ApplicationContainer", "build_state"]
