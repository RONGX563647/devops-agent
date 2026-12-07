from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent.config import (
    DEFAULT_AGENT_KEY,
    AgentDefinition,
    UnknownAgent,
    clear_agent_cache,
    default_agent,
    definition_prompt,
    effective_tools,
    list_agents,
    load_agent,
)
from devops_agent.config import files as config_files
from devops_agent.contract import GITOPS_TOOL_NAMES

ROLE_KEYS = ("orchestrator", "product", "test", "dev", "review", "ops")


@pytest.fixture(autouse=True)
def _fresh_agent_cache() -> None:
    clear_agent_cache()
    yield
    clear_agent_cache()


def test_default_agent_is_documented_fallback() -> None:
    definition = default_agent()
    assert isinstance(definition, AgentDefinition)
    assert definition.key == DEFAULT_AGENT_KEY == "dev"
    assert definition.tools is not None


def test_list_agents_contains_spec_0030_roles() -> None:
    keys = {definition.key for definition in list_agents()}
    assert keys == set(ROLE_KEYS)
    assert DEFAULT_AGENT_KEY in keys


@pytest.mark.parametrize("key", ("product", "test", "dev", "review", "ops"))
def test_load_agent_reads_role_definition(key: str) -> None:
    definition = load_agent(key)
    assert definition.key == key
    assert definition.name == key
    assert definition.system_prompt
    assert definition.tools
    assert all(
        tool in {"bash", "read", "glob", "grep", "write", "edit", "git_push", "gh_pr_create"}
        for tool in definition.tools
    )


def test_dev_role_can_deliver_through_gitops() -> None:
    definition = load_agent("dev")
    assert set(GITOPS_TOOL_NAMES) <= set(definition.tools or ())
    assert "GitPush" in (definition.system_prompt or "")
    assert "PRCreate" in (definition.system_prompt or "")


def test_read_only_roles_never_get_publish_tools() -> None:
    for key in ("product", "test", "review", "ops"):
        definition = load_agent(key)
        assert not set(GITOPS_TOOL_NAMES) & set(definition.tools or ()), key


def test_orchestrator_is_leader_without_tools() -> None:
    definition = load_agent("orchestrator")
    assert definition.key == "orchestrator"
    assert definition.tools == ()
    assert definition.system_prompt
    assert definition != default_agent()


def test_ops_role_has_explicit_iteration_budget() -> None:
    definition = load_agent("ops")
    assert definition.max_iters == 12
    assert definition.tools == ("bash", "read", "glob", "grep")


def test_load_agent_none_returns_default() -> None:
    assert load_agent(None) == default_agent()
    assert load_agent("") == default_agent()


def test_load_agent_unknown_raises() -> None:
    with pytest.raises(UnknownAgent) as exc:
        load_agent("no-such-agent")
    assert exc.value.key == "no-such-agent"


def test_missing_config_dir_falls_back_to_builtin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "config"
    empty.mkdir()
    monkeypatch.setenv(config_files.CONFIG_DIR_ENV, str(empty))

    definition = default_agent()
    assert definition.key == DEFAULT_AGENT_KEY
    assert definition.system_prompt is None
    assert definition.max_iters is None
    assert list_agents() == (definition,)
    with pytest.raises(UnknownAgent):
        load_agent("ops")


def test_cache_reads_disk_once_and_can_be_cleared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "config" / "agents"
    root.mkdir(parents=True)
    (root / "first.yaml").write_text("key: first\nname: first\n", encoding="utf-8")
    monkeypatch.setenv(config_files.CONFIG_DIR_ENV, str(tmp_path / "config"))

    assert load_agent("first").key == "first"
    (root / "second.yaml").write_text("key: second\nname: second\n", encoding="utf-8")
    assert {item.key for item in list_agents()} == {DEFAULT_AGENT_KEY, "first"}

    clear_agent_cache()
    assert {item.key for item in list_agents()} == {DEFAULT_AGENT_KEY, "first", "second"}


def test_malformed_yaml_entries_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "config" / "agents"
    root.mkdir(parents=True)
    (root / "custom.yaml").write_text(
        "key: custom\nname: Custom\ntools: [read, read, '']\nmax_iters: 0\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(config_files.CONFIG_DIR_ENV, str(tmp_path / "config"))

    definition = load_agent("custom")
    assert definition.name == "Custom"
    assert definition.tools == ("read",)
    assert definition.max_iters is None
    keys = {item.key for item in list_agents()}
    assert "custom" in keys and DEFAULT_AGENT_KEY in keys


def test_definition_uses_file_stem_when_key_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "config" / "agents"
    root.mkdir(parents=True)
    (root / "ops2.yaml").write_text("name: ops2\ntools: [bash]\n", encoding="utf-8")
    monkeypatch.setenv(config_files.CONFIG_DIR_ENV, str(tmp_path / "config"))

    assert load_agent("ops2").key == "ops2"


def test_definition_prompt_prepends_role_prompt() -> None:
    definition = AgentDefinition(key="review", name="review", system_prompt="评审")
    assert definition_prompt(definition, "base") == "评审\n\nbase"


def test_definition_prompt_without_role_prompt_keeps_base() -> None:
    definition = AgentDefinition(key="review", name="review")
    assert definition_prompt(definition, "base") == "base"


def test_effective_tools_intersects_with_profile() -> None:
    definition = AgentDefinition(key="review", name="review", tools=("read", "bash", "write"))
    assert effective_tools(definition, ("read", "write", "glob")) == ("read", "write")


def test_effective_tools_falls_back_to_profile_when_unset() -> None:
    definition = AgentDefinition(key="dev", name="dev")
    assert effective_tools(definition, ("bash", "read")) == ("bash", "read")
