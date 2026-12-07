from __future__ import annotations

import pytest

from devops_agent.app import app, create_app
from devops_agent.config import (
    ConfirmPolicy,
    GatewayPolicy,
    GatewayStreamPolicy,
    load_gateway,
    load_policy,
)
from devops_agent.conversation.application.orchestrate import RunLimits
from devops_agent.conversation.ports import EchoRuntime
from devops_agent.conversation.sessions import DEFAULT_DOMAIN, ENV_DOMAIN, ENV_MODEL, Settings


def test_gateway_loads_after_deployment_yaml_removed() -> None:
    assert load_gateway() == GatewayPolicy()


def test_checked_in_policy_yaml_matches_confirm_defaults() -> None:
    assert load_policy().confirm == ConfirmPolicy()


def test_env_values_are_read_at_request_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_DOMAIN, "delivery")
    monkeypatch.setenv(ENV_MODEL, "qwen-max")
    settings = Settings()
    assert settings.domain() == "delivery"
    assert settings.model() == "qwen-max"

    monkeypatch.delenv(ENV_DOMAIN)
    monkeypatch.delenv(ENV_MODEL)
    assert Settings().domain() == DEFAULT_DOMAIN
    assert Settings().model() == ""


def test_empty_domain_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_DOMAIN, "")
    assert Settings().domain() == DEFAULT_DOMAIN


def test_injected_policy_changes_behavior_without_monkeypatch() -> None:
    settings = Settings(policy=GatewayPolicy(stream=GatewayStreamPolicy(ask_limit=1)))
    assert RunLimits.from_policy(settings.stream).ask_limit == 1

    assert RunLimits.from_policy(Settings().stream).ask_limit == 3


def test_create_app_isolates_runtime_and_settings() -> None:
    runtime = EchoRuntime()
    built = create_app(runtime=runtime)

    assert built.state.runtime is runtime, "显式注入的运行时不能被 select_runtime 覆盖"
    assert built.state.settings.stream.ask_limit == 3, "设置随实例装配，来自 gateway.yaml"
    assert built.state.sessions is None, "注册表懒建：替换 runtime 后下一次请求才建工厂"
    assert built.state.sessions_base is None
    assert built is not app, "每次调用都是一个独立实例"
