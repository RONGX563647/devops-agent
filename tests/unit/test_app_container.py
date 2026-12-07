"""应用容器：显式解析、状态单一事实源、缺失服务的错误形状。"""

from __future__ import annotations

import pytest
from fastapi import FastAPI

from devops_agent.app.container import ApplicationContainer, AppState, build_state
from devops_agent.conversation.ports import AgentRuntime, EchoRuntime
from devops_agent.conversation.runtime.bootstrap import Settings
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
    """provider 每次现读状态：生命周期替换 runtime 后解析立即生效。"""
    container = _container()
    first = container.resolve(AgentRuntime)
    replacement = EchoRuntime()
    container.state.runtime = replacement
    assert container.resolve(AgentRuntime) is replacement
    assert first is not replacement


def test_missing_required_service_raises() -> None:
    """未注册的服务是装配错误，不静默换默认实现。"""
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
    """旧的 `sandbox_pending` 字段名保留，但底下只有一份 `Readiness`。"""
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
    """测试/嵌入式入口共用 `install`：app.state 就是强类型状态，容器可被找到。"""
    app = FastAPI()
    container = ApplicationContainer.install(app, settings=Settings())
    assert isinstance(app.state, AppState)
    assert container_of(app) is container
    assert container.resolve(Settings) is app.state.settings


def test_container_of_reports_unassembled_app() -> None:
    """没有容器时给编程错误，而不是让消费方各自猜一个默认值。"""
    with pytest.raises(RuntimeError, match="依赖容器未装配"):
        container_of(FastAPI())


def test_build_state_starts_ready() -> None:
    """构造期必须就绪：`TestClient(app)` 不跑 lifespan，否则所有对话端点 503。"""
    state = build_state()
    assert state.readiness is Readiness.READY
    assert state.sandbox_pending is False
    assert isinstance(state.runtime, EchoRuntime)
