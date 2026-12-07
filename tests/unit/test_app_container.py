from __future__ import annotations

import pytest
from fastapi import FastAPI

from devops_agent.app.container import ApplicationContainer, AppState, build_state
from devops_agent.conversation.ports import AgentRuntime, EchoRuntime
from devops_agent.conversation.sessions import Settings
from devops_agent.execution import SandboxManager
from devops_agent.ports import (
    AppStatus,
    CapabilityHealth,
    Container,
    QualitySamples,
    Readiness,
    ServiceMissing,
    container_of,
)


def _container() -> ApplicationContainer:
    return ApplicationContainer(AppState())


def test_resolve_reads_current_state() -> None:
    container = _container()
    first = container.resolve(AgentRuntime)
    replacement = EchoRuntime()
    container.state.runtime = replacement
    assert container.resolve(AgentRuntime) is replacement
    assert first is not replacement


def test_missing_required_service_raises() -> None:
    container = _container()
    with pytest.raises(ServiceMissing, match="SandboxManager"):
        container.resolve(SandboxManager)


def test_missing_optional_service_returns_none() -> None:
    container = _container()
    assert container.resolve_optional(SandboxManager) is None


def test_container_is_app_status_and_self_resolvable() -> None:
    container = _container()
    assert container.resolve(AppStatus) is container
    assert container.resolve(Container) is container
    assert container.resolve(AppStatus).readiness is Readiness.READY


def test_sandbox_pending_is_derived_from_readiness() -> None:
    state = AppState()
    state.sandbox_pending = True
    assert state.readiness is Readiness.INITIALIZING
    assert state.sandbox_pending is True
    state.sandbox_pending = False
    assert state.readiness is Readiness.READY


def test_capability_health_uses_registered_factory() -> None:
    class _Service:
        def health(self) -> dict[str, object]:
            return {"enabled": 1}

    container = _container()
    container.state.capability_service_factory = lambda: _Service()  # type: ignore[assignment,return-value]
    assert container.resolve(CapabilityHealth)() == {"enabled": 1}


def test_quality_samples_are_optional() -> None:
    container = _container()
    assert container.resolve_optional(QualitySamples) is None
    container.state.machine_samples = lambda: [(0.5, 0.7)]
    assert container.resolve(QualitySamples)() == [(0.5, 0.7)]


def test_install_replaces_app_state_and_enables_lookup() -> None:
    app = FastAPI()
    container = ApplicationContainer.install(app, settings=Settings())
    assert isinstance(app.state, AppState)
    assert container_of(app) is container
    assert container.resolve(Settings) is app.state.settings


def test_container_of_reports_unassembled_app() -> None:
    with pytest.raises(RuntimeError, match="依赖容器未装配"):
        container_of(FastAPI())


def test_build_state_starts_ready() -> None:
    state = build_state()
    assert state.readiness is Readiness.READY
    assert state.sandbox_pending is False
    assert isinstance(state.runtime, EchoRuntime)
