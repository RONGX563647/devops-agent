from __future__ import annotations

import os

import pytest

from devops_agent.config import environment as env


def test_bool_semantics_are_unified(monkeypatch: pytest.MonkeyPatch) -> None:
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
    with pytest.raises(env.UnknownEnv):
        env.env_str("DEVOPS_AGENT_TOTALLY_UNKNOWN")


def test_dynamic_names_are_allowed() -> None:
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
