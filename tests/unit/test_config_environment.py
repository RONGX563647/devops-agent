"""环境变量 Broker：统一解析、声明完备、非法值可见、密钥脱敏。

这一层存在的理由是「能不能回答『有哪些变量、怎么解析、能不能读』」——
原先 52 个变量散在 31 个模块里直读 `os.environ`，三个问题都答不上来。
"""

from __future__ import annotations

import os

import pytest

from devops_agent.config import environment as env


def test_bool_semantics_are_unified(monkeypatch: pytest.MonkeyPatch) -> None:
    """`1/true/yes/on` 都算真；空串与其它值算假。"""
    for raw in ("1", "true", "TRUE", "yes", "on"):
        monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", raw)
        assert env.env_bool("DEVOPS_AGENT_ENABLE_SEARCH") is True, raw
    for raw in ("0", "false", "no", "off", ""):
        monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", raw)
        assert env.env_bool("DEVOPS_AGENT_ENABLE_SEARCH") is False, raw


def test_unset_bool_uses_declared_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)
    assert env.env_bool("DEVOPS_AGENT_ENABLE_SEARCH") is False


def test_list_and_path_split(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_WORKSPACE_LOCAL_ROOTS", " /a , /b ")
    assert env.env_list("DEVOPS_AGENT_WORKSPACE_LOCAL_ROOTS") == ["/a", "/b"]
    # 路径列表按平台分隔符拆：Windows 是 `;`，POSIX 是 `:`（与 permission.compile 一致）
    monkeypatch.setenv("DEVOPS_AGENT_WORKDIRS", f"/x{os.pathsep}/y")
    assert env.env_paths("DEVOPS_AGENT_WORKDIRS") == ["/x", "/y"]


def test_optional_distinguishes_unset_from_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEVOPS_AGENT_SEARCH_FORCED", raising=False)
    assert env.env_optional("DEVOPS_AGENT_SEARCH_FORCED") is None
    monkeypatch.setenv("DEVOPS_AGENT_SEARCH_FORCED", "")
    assert env.env_optional("DEVOPS_AGENT_SEARCH_FORCED") is None
    monkeypatch.setenv("DEVOPS_AGENT_SEARCH_FORCED", "0")
    assert env.env_optional("DEVOPS_AGENT_SEARCH_FORCED") == "0"


def test_undeclared_variable_raises() -> None:
    """读未声明的变量是编程错误，不能静默返回空串。"""
    with pytest.raises(env.UnknownEnv):
        env.env_str("DEVOPS_AGENT_TOTALLY_UNKNOWN")


def test_dynamic_names_are_allowed() -> None:
    """provider 的 `env:NAME` 指向任意变量名：允许，但只能通过 Broker 读。"""
    assert env.env_dynamic("DEVOPS_AGENT_KEY_SOMETHING") == ""
    assert env.env_dynamic("DEVOPS_AGENT_API_KEY") == env.env_str("DEVOPS_AGENT_API_KEY")


def test_invalid_values_are_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_SANDBOX_MODE", "k8s")
    monkeypatch.setenv("DEVOPS_AGENT_GIT_TIMEOUT", "not-a-number")
    bad = {item["name"] for item in env.invalid_values()}
    assert "DEVOPS_AGENT_SANDBOX_MODE" in bad
    assert "DEVOPS_AGENT_GIT_TIMEOUT" in bad


def test_snapshot_masks_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-secret-value")
    rows = {row["name"]: row for row in env.snapshot(include_values=True)}
    assert rows["DEVOPS_AGENT_API_KEY"]["value"] == "******"
    assert rows["DEVOPS_AGENT_API_KEY"]["secret"] is True
    assert rows["DEVOPS_AGENT_API_KEY"]["set"] is True


def test_non_secret_values_are_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_MEMORY_ENABLED", "true")
    rows = {row["name"]: row for row in env.snapshot(include_values=True)}
    assert rows["DEVOPS_AGENT_MEMORY_ENABLED"]["value"] is True


def test_every_declared_variable_has_a_kind() -> None:
    assert env.ENV_SPECS
    for spec in env.ENV_SPECS:
        assert spec.kind in ("str", "bool", "int", "float", "list", "pathlist")
        assert spec.scope in ("bootstrap", "runtime", "cluster", "secret")
        assert spec.name.startswith("DEVOPS_AGENT_")
