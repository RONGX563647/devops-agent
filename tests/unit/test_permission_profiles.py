from __future__ import annotations

import asyncio
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from agentscope.permission import (
    PermissionBehavior,
    PermissionEngine,
    PermissionMode,
    PermissionRule,
)

from devops_agent.contract import GITOPS_TOOL_NAMES
from devops_agent.permission.compile import WORKDIRS_ENV, build_engine, compile_context
from devops_agent.permission.decide import bash_decision
from devops_agent.permission.model import (
    ALLOW_PREFIXES,
    AVAILABLE_ENV,
    DEFAULT_ENV,
    PROFILES,
    UnknownProfile,
    available,
    default_profile,
    resolve,
)
from devops_agent.tooling.catalog import (
    READONLY_TOOL_NAMES,
    WRITE_TOOL_NAMES,
    build_toolkit_for,
)
from devops_agent.tooling.guard import SensitivePathGuard


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (AVAILABLE_ENV, DEFAULT_ENV, WORKDIRS_ENV):
        monkeypatch.delenv(name, raising=False)


def test_profiles_bind_mode_tools_and_fallback() -> None:
    assert PROFILES["readonly"].mode == "explore"
    assert PROFILES["readonly"].fallback == "deny"
    assert PROFILES["workspace"].mode == "accept_edits"
    assert PROFILES["workspace"].fallback == "ask"
    assert PROFILES["auto"].mode == "dont_ask"
    assert PROFILES["unrestricted"].fallback == "hard_deny"


def test_every_profile_mode_is_a_framework_mode() -> None:
    for key, profile in PROFILES.items():
        assert PermissionMode(profile.mode) in set(PermissionMode), key


def test_scope_declares_capability_boundary() -> None:
    assert PROFILES["readonly"].scope == "readonly"
    assert PROFILES["workspace"].scope == "workspace"
    assert PROFILES["unrestricted"].scope == "container"


def test_writable_profiles_mount_write_tools() -> None:
    for key in ("workspace", "execute", "auto", "unrestricted"):
        extra = set(PROFILES[key].tools) - set(READONLY_TOOL_NAMES) - set(GITOPS_TOOL_NAMES)
        assert extra == set(WRITE_TOOL_NAMES), key
        assert PROFILES[key].can_write is True, key

    assert "write" not in PROFILES["readonly"].tools
    assert "edit" not in PROFILES["readonly"].tools
    assert PROFILES["readonly"].can_write is False


def test_publish_tools_skip_profiles_that_cannot_confirm() -> None:
    for key in ("workspace", "execute", "unrestricted"):
        assert set(GITOPS_TOOL_NAMES) <= set(PROFILES[key].tools), key

    for key in ("readonly", "auto"):
        assert not set(GITOPS_TOOL_NAMES) & set(PROFILES[key].tools), key


def test_publish_tools_need_confirmation_or_bypass() -> None:
    kwargs = {
        "git_push": {"branch": "feat/x"},
        "gh_pr_create": {"title": "t", "body": "b", "base": "main"},
    }

    async def decision(profile_key: str, tool_name: str) -> str:
        engine = build_engine(PROFILES[profile_key], workdir=Path.cwd())
        toolkit = build_toolkit_for((tool_name,), Path.cwd())
        tool = await toolkit.get_tool(tool_name)
        assert tool is not None
        return (await engine.check_permission(tool, kwargs[tool_name])).behavior.value

    assert asyncio.run(decision("workspace", "git_push")) == "ask"
    assert asyncio.run(decision("execute", "gh_pr_create")) == "ask"
    assert asyncio.run(decision("unrestricted", "git_push")) == "allow"


def test_only_readonly_profile_denies_writes(tmp_path: Path) -> None:
    from agentscope.tool import LocalBackend, Write

    inside = str(tmp_path / "sub" / "out.txt")
    outside = str(tmp_path.parent / "escape.txt")

    def decide(profile_key: str, target: str) -> str:
        engine = PermissionEngine(compile_context(PROFILES[profile_key], workdir=tmp_path))

        tool = Write(backend=LocalBackend())
        decision = asyncio.run(engine.check_permission(tool, {"file_path": target, "content": "x"}))
        return decision.behavior.value

    assert decide("readonly", inside) == "deny"
    for key in ("workspace", "execute", "auto", "unrestricted"):
        assert decide(key, inside) == "allow", key

    assert decide("workspace", outside) == "ask"
    assert decide("execute", outside) == "ask"
    assert decide("auto", outside) == "deny"
    assert decide("unrestricted", outside) == "allow"


def test_workdir_is_registered_so_writes_count_as_in_workspace(tmp_path: Path) -> None:
    context = compile_context(PROFILES["workspace"], workdir=tmp_path)
    assert str(tmp_path.resolve()) in context.working_directories


def test_extra_workdirs_come_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    extra = tmp_path / "extra"
    extra.mkdir()
    monkeypatch.setenv(WORKDIRS_ENV, os.pathsep.join([str(extra), str(tmp_path / "gone")]))
    context = compile_context(PROFILES["workspace"], workdir=tmp_path)
    assert str(extra.resolve()) in context.working_directories
    assert str((tmp_path / "gone").resolve()) in context.working_directories


def test_available_respects_env_and_skips_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(AVAILABLE_ENV, "readonly, bogus ,workspace")
    assert [item.key for item in available()] == ["readonly", "workspace"]


def test_available_defaults_include_unrestricted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(AVAILABLE_ENV, raising=False)
    keys = [item.key for item in available()]
    assert "unrestricted" in keys
    assert "workspace" in keys


def test_available_env_can_still_narrow_unrestricted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(AVAILABLE_ENV, "readonly,workspace,execute,auto")
    assert "unrestricted" not in [item.key for item in available()]


def test_default_profile_falls_back_to_strictest_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(AVAILABLE_ENV, "auto,unrestricted,workspace")
    monkeypatch.setenv(DEFAULT_ENV, "nope")
    assert default_profile().key == "workspace"

    monkeypatch.setenv(AVAILABLE_ENV, "auto,readonly")
    assert default_profile().key == "readonly"


def test_default_profile_honors_env_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(AVAILABLE_ENV, "readonly,workspace,auto")
    monkeypatch.setenv(DEFAULT_ENV, "auto")
    assert default_profile().key == "auto"


def test_resolve_rejects_unknown_and_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(AVAILABLE_ENV, "readonly,workspace")
    assert resolve(None).key == "workspace"
    assert resolve("readonly").key == "readonly"
    with pytest.raises(UnknownProfile):
        resolve("unrestricted")
    with pytest.raises(UnknownProfile):
        resolve("nope")


def test_resolve_is_stable_within_one_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(AVAILABLE_ENV, "readonly,workspace")
    assert resolve(None) is resolve(None)
    assert available() == available()


def test_builtin_deny_injected_in_every_mode() -> None:
    for key in ("readonly", "workspace", "execute", "unrestricted", "auto"):
        context = compile_context(PROFILES[key])
        assert context.deny_rules, f"{key} 档缺少 builtin deny"
        write_deny = [str(rule.rule_content) for rule in context.deny_rules.get("Write", [])]
        assert any(".env" in pattern for pattern in write_deny), f"{key} 档的 Write 未禁 .env"
        assert any(".git" in pattern for pattern in write_deny), f"{key} 档的 Write 未禁 .git"

        guard = SensitivePathGuard(workdir=Path.cwd(), scope=PROFILES[key].scope)
        assert guard.verdict("Bash", {"command": "cat .env"}).denied


def test_context_for_unrestricted_carries_profile_deny_rules() -> None:
    context = compile_context(PROFILES["unrestricted"])
    assert context.mode == PermissionMode.BYPASS
    contents = [str(rule.rule_content) for rule in context.deny_rules.get("Bash", [])]
    assert any("rm -rf" in pattern for pattern in contents)


def test_context_for_execute_injects_command_allowlist() -> None:
    context = compile_context(PROFILES["execute"])
    assert context.mode == PermissionMode.ACCEPT_EDITS
    prefixes = [rule.rule_content for rule in context.allow_rules.get("Bash", [])]
    assert any(str(prefix).endswith(":*") for prefix in prefixes)
    assert "pytest:*" in prefixes


def test_whitelist_belongs_to_execute_only() -> None:
    for key in PROFILES:
        context = compile_context(PROFILES[key])
        if key == "execute":
            assert context.allow_rules.get("Bash")
        else:
            assert not context.allow_rules, key
    assert set(ALLOW_PREFIXES) == {"execute"}


def test_custom_deny_appends_to_builtin() -> None:
    whole_tool = PermissionRule(
        tool_name="Bash",
        rule_content=None,
        behavior=PermissionBehavior.DENY,
        source="caller",
    )
    context = compile_context(PROFILES["auto"], extra_deny={"Bash": [whole_tool]})
    write_deny = [rule.rule_content for rule in context.deny_rules["Write"]]
    assert any(pattern and ".env" in pattern for pattern in write_deny)
    assert any(pattern and ".git" in pattern for pattern in write_deny)
    raw = [rule.rule_content for rule in context.deny_rules["Bash"]]
    assert None in raw


def test_custom_deny_overrides_same_rule_only() -> None:
    override = PermissionRule(
        tool_name="Write",
        rule_content=".env",
        behavior=PermissionBehavior.DENY,
        source="caller",
    )
    context = compile_context(PROFILES["workspace"], extra_deny={"Write": [override]})
    env_rules = [rule for rule in context.deny_rules["Write"] if rule.rule_content == ".env"]
    assert len(env_rules) == 1
    assert env_rules[0].source == "caller"
    assert any(rule.rule_content == ".git" for rule in context.deny_rules["Write"])

    assert context.deny_rules["Write"]


def test_build_engine_returns_engine(tmp_path: Path) -> None:
    assert isinstance(build_engine(PROFILES["workspace"], workdir=tmp_path), PermissionEngine)


def test_bash_decision_reuses_engine(tmp_path: Path) -> None:
    from devops_agent.permission import decide

    decide._engine_for.cache_clear()
    first = bash_decision(PROFILES["workspace"], "ls", tmp_path)
    second = bash_decision(PROFILES["workspace"], "ls", tmp_path)
    assert first == second == "allow"
    assert decide._engine_for.cache_info().hits >= 1


def test_build_toolkit_for_mounts_profile_tools(tmp_path: Path) -> None:
    def registered(names: tuple[str, ...]) -> set[str]:
        toolkit = build_toolkit_for(names, tmp_path)
        schemas = asyncio.run(toolkit.get_tool_schemas())
        return {schema["function"]["name"] for schema in schemas}

    assert registered(PROFILES["readonly"].tools) == {"Bash", "Read", "Glob", "Grep"}
    assert {"Write", "Edit"} <= registered(PROFILES["workspace"].tools)
    assert set(GITOPS_TOOL_NAMES) <= registered(PROFILES["workspace"].tools)


def test_readonly_profile_cannot_publish(tmp_path: Path) -> None:
    toolkit = build_toolkit_for(PROFILES["readonly"].tools, tmp_path)
    names = {schema["function"]["name"] for schema in asyncio.run(toolkit.get_tool_schemas())}
    assert not set(GITOPS_TOOL_NAMES) & names


def test_build_toolkit_for_rejects_unknown_tool(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="未知工具"):
        build_toolkit_for(("bash", "teleport"), tmp_path)


def test_build_toolkit_for_passes_middlewares_to_every_tool(tmp_path: Path) -> None:
    middleware = MagicMock()
    names = READONLY_TOOL_NAMES + WRITE_TOOL_NAMES
    toolkit = build_toolkit_for(names, tmp_path, [middleware])
    for name in names:
        tool = asyncio.run(toolkit.get_tool(name.capitalize()))
        assert middleware in tool._middlewares, name
