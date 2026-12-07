from __future__ import annotations

import pytest
from pydantic import ValidationError

from devops_agent import config
from devops_agent.config import WorkspacePolicy
from devops_agent.config.store import registry
from devops_agent.config.store.layers import yaml_layer


def test_domain_registered_and_takes_yaml_baseline() -> None:
    spec = registry.spec_of("workspace")
    assert spec.section == "workspaces"
    assert spec.model == "WorkspacePolicy"
    assert spec.hot == "restart"

    assert WorkspacePolicy().enabled is False
    config.clear_cache()
    baseline = yaml_layer(spec)
    assert config.load_workspace().enabled is bool(baseline.get("enabled", False))


def test_out_of_range_values_rejected() -> None:
    with pytest.raises(ValidationError):
        WorkspacePolicy(max_workspaces=0)
    with pytest.raises(ValidationError):
        WorkspacePolicy(git_clone_timeout_sec=5)
    assert WorkspacePolicy().max_workspaces == 10


def test_env_overlay_including_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_WORKSPACES_ENABLED", "1")
    monkeypatch.setenv("DEVOPS_AGENT_WORKSPACE_ALLOW_LOCAL", "true")
    monkeypatch.setenv("DEVOPS_AGENT_WORKSPACE_LOCAL_ROOTS", "/data/a, /data/b ,")
    overlay = registry.env_overlay("workspace")
    assert overlay["enabled"] is True
    assert overlay["allow_local_import"] is True
    assert overlay["allowed_local_roots"] == ["/data/a", "/data/b"]
    config.clear_cache()
    policy = config.load_workspace()
    assert policy.enabled is True
    assert policy.allowed_local_roots == ["/data/a", "/data/b"]


def test_bounds_exposed_for_panel() -> None:
    bounds = registry.bounds_of(registry.spec_of("workspace"))
    assert bounds["max_workspaces"]["min"] == 1
    assert bounds["max_workspaces"]["max"] == 200
