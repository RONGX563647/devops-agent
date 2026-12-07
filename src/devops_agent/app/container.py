from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

from fastapi import FastAPI

from devops_agent.capability import CapabilityService, CapabilityServiceFactory
from devops_agent.config import load_workspace
from devops_agent.conversation.application.workflow_launch import WorkflowLauncher
from devops_agent.conversation.ports import AgentRuntime, EchoRuntime
from devops_agent.conversation.sessions import SessionRegistry, Settings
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
    runtime: AgentRuntime = field(default_factory=EchoRuntime)
    settings: Settings = field(default_factory=Settings)
    run_tracker_factory: RunTrackerFactory | None = None
    pending_store: PendingRunStore = field(default_factory=PendingStore)
    machine_samples: QualitySamples | None = None
    workspace_service: WorkspaceService | None = None
    capability_service_factory: CapabilityServiceFactory | None = None

    workflow_launcher: WorkflowLauncher | None = None
    workflow_refusal: str = ""

    readiness: Readiness = Readiness.READY
    execution: ExecutionTarget | None = None
    sandbox_manager: SandboxManager | None = None
    sandbox_error: SandboxUnavailable | None = None

    sandbox_recovery: SandboxRecovery | None = None

    sessions: SessionRegistry | None = None
    sessions_base: object | None = None

    container: Container | None = field(default=None, repr=False)

    @property
    def sandbox_pending(self) -> bool:
        return self.readiness is Readiness.INITIALIZING

    @sandbox_pending.setter
    def sandbox_pending(self, value: bool) -> None:
        if value:
            self.readiness = Readiness.INITIALIZING
        else:
            self.readiness = Readiness.FAILED if self.sandbox_error else Readiness.READY


class ApplicationContainer:
    def __init__(self, state: AppState) -> None:
        self.state = state
        state.container = self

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

    def _providers(self) -> dict[type[Any], Callable[[], Any]]:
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
            CapabilityHealth: lambda: self._capability_probe,
            AppStatus: lambda: self,
            Container: lambda: self,
        }

    def resolve(self, service: type[Any] | object) -> Any:
        value = self.resolve_optional(service)
        if value is None:
            raise ServiceMissing(f"容器缺少服务：{getattr(service, '__name__', service)}")
        return value

    def resolve_optional(self, service: type[Any] | object) -> Any:
        provider = self._providers().get(cast(type[Any], service))
        return provider() if provider is not None else None

    def _workspace_service(self) -> WorkspaceService:
        return self.state.workspace_service or WorkspaceService(load_workspace())

    def _capability_probe(self) -> dict[str, object]:
        factory = self.state.capability_service_factory
        if factory is None:
            raise ServiceMissing("capability_service_factory")
        service: CapabilityService = factory()
        return service.health()

    @classmethod
    def install(cls, app: FastAPI, **overrides: Any) -> ApplicationContainer:
        state = AppState(**overrides)
        container = cls(state)

        app.state = state  # type: ignore[assignment]
        return container


def build_state(*, runtime: AgentRuntime | None = None) -> AppState:
    return AppState(
        runtime=runtime or EchoRuntime(),
        settings=Settings.load(),
        run_tracker_factory=cast(RunTrackerFactory, RunRecorder),
        pending_store=PendingStore(),
        readiness=Readiness.READY,
    )


__all__ = ["AppState", "ApplicationContainer", "build_state"]
