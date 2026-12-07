from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import Edit, Glob, Grep, Read, ToolChunk, Write

from devops_agent.permission import paths
from devops_agent.permission.compile import build_engine, compile_context
from devops_agent.permission.decide import bash_decision
from devops_agent.permission.model import DANGER_COMMANDS, INTERPRETER_FLAGS, PROFILES
from devops_agent.tooling.catalog import build_toolkit_for
from devops_agent.tooling.guard import SensitivePathGuard

_WORKDIR = Path.cwd()


def decide(profile_key: str, tool: Any, payload: dict[str, Any], workdir: Path) -> str:
    engine = build_engine(PROFILES[profile_key], workdir=workdir)
    return asyncio.run(engine.check_permission(tool, payload)).behavior.value


def _covered_by_our_lists(name: str) -> bool:
    if name in paths.SENSITIVE_FILES:
        return True
    head = name.split("/", 1)[0]
    if head in paths.SENSITIVE_DIRS or head in paths.WRITE_ONLY_DIRS:
        return True
    return name.rsplit("/", 1)[-1] in paths.SENSITIVE_FILES


def test_sensitive_lists_cover_framework_defaults() -> None:
    writer = Write()
    assert all(_covered_by_our_lists(name) for name in writer.dangerous_files)
    assert all(_covered_by_our_lists(name) for name in writer.dangerous_directories)


@pytest.mark.parametrize(
    "raw",
    [
        ".env",
        "./.env",
        "sub/../.env",
        ".ENV",
        ".env.local",
        "server.pem",
        "deploy.key",
        "id_rsa",
        "credentials",
        ".npmrc",
        "C:\\repo\\.env",
    ],
)
def test_any_spelling_of_a_secret_is_denied(raw: str) -> None:
    verdict = paths.check(raw, base=_WORKDIR, policy=paths.build_policy([_WORKDIR]))
    assert verdict.denied, raw


@pytest.mark.parametrize("raw", [".git/config", "/repo/.git/config", "C:\\repo\\.git\\config"])
def test_git_dir_is_denied_regardless_of_separator(raw: str) -> None:
    verdict = paths.check(raw, base=_WORKDIR, policy=paths.build_policy())
    assert verdict.denied and "git" in verdict.reason, raw


@pytest.mark.parametrize("raw", ["app.py", "app.env", "README.md", "src/main.py", ".gitignore"])
def test_ordinary_paths_are_not_denied(raw: str) -> None:
    assert not paths.check(raw, base=_WORKDIR, policy=paths.build_policy()).denied, raw


def test_engine_denies_sensitive_reads_in_every_profile(tmp_path: Path) -> None:
    for key in PROFILES:
        assert decide(key, Read(), {"file_path": str(tmp_path / ".env")}, tmp_path) == "deny", key


def test_engine_denies_sensitive_writes_in_every_profile(tmp_path: Path) -> None:
    target = str(tmp_path / ".git" / "config")
    for key in PROFILES:
        assert decide(key, Write(), {"file_path": target, "content": "x"}, tmp_path) == "deny", key
        assert (
            decide(
                key,
                Edit(),
                {"file_path": target, "old_string": "a", "new_string": "b"},
                tmp_path,
            )
            == "deny"
        ), key


def test_engine_denies_grep_inside_git_dir(tmp_path: Path) -> None:
    for key in PROFILES:
        payload = {"pattern": "token", "path": str(tmp_path / ".git")}
        assert decide(key, Grep(), payload, tmp_path) == "deny", key
        assert decide(key, Glob(), {"path": str(tmp_path / ".git")}, tmp_path) == "deny", key


def test_ordinary_files_still_work(tmp_path: Path) -> None:
    assert (
        decide(
            "workspace", Write(), {"file_path": str(tmp_path / "a.py"), "content": "x"}, tmp_path
        )
        == "allow"
    )
    assert decide("readonly", Read(), {"file_path": str(tmp_path / "a.py")}, tmp_path) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "cat .github/workflows/ci.yml",
        "cat .gitignore",
        "cat .dockerignore",
        "cat .env.example",
        "cat .env.template",
        "cat .environment",
        "cat app.env",
    ],
)
def test_engine_does_not_deny_names_that_only_start_with_a_sensitive_one(
    tmp_path: Path, command: str
) -> None:
    for key in PROFILES:
        assert bash_decision(PROFILES[key], command, tmp_path) != "deny", (key, command)


def test_bypass_does_not_deny_github_listing_by_rule(tmp_path: Path) -> None:
    assert bash_decision(PROFILES["unrestricted"], r"dir /b .github\workflows", tmp_path) == "allow"
    assert bash_decision(PROFILES["workspace"], "dir /b .github/workflows", tmp_path) == "ask"


@pytest.mark.parametrize(
    "command",
    [
        "cat .env",
        "cat .env > out",
        "cp .env /tmp/x",
        "cat /repo/.env",
        r"type C:\repo\.env",
        "cat cert.pem",
        "cat /etc/cert.pem",
        "cat .git/config",
        "cat /repo/.git/config",
        "cd .git",
        r"type .git\config",
        "grep -r token .ssh/",
    ],
)
def test_guard_still_denies_real_sensitive_paths(tmp_path: Path, command: str) -> None:
    guard = SensitivePathGuard(workdir=tmp_path, scope="workspace")
    assert guard.verdict("Bash", {"command": command}).denied, command


@pytest.mark.parametrize(
    "command",
    [
        "find . -name '*.pem'",
        "grep -e '.env' file.txt",
        "find . -not -path '*/.git/*'",
        "grep -v '^./.git'",
        "rg --glob '!**/.env/**' pattern .",
        "find /workspace/repo -iname '*mcp*' -not -path '*/.git/*' 2>/dev/null | head -20",
        "grep -rliE 'mcp' --include='*.md' . | grep -v '^./.git' | head -15",
    ],
)
def test_engine_does_not_deny_pattern_arguments(tmp_path: Path, command: str) -> None:
    assert bash_decision(PROFILES["unrestricted"], command, tmp_path) == "allow", command
    assert bash_decision(PROFILES["workspace"], command, tmp_path) != "deny", command


def test_danger_commands_denied_only_in_bypass(tmp_path: Path) -> None:
    for command in DANGER_COMMANDS[:2]:
        assert bash_decision(PROFILES["unrestricted"], command, tmp_path) == "deny"
        assert bash_decision(PROFILES["workspace"], command, tmp_path) == "ask"


def test_interpreter_flags_denied_only_in_bypass(tmp_path: Path) -> None:
    for flag in INTERPRETER_FLAGS:
        assert bash_decision(PROFILES["unrestricted"], f"{flag} pass", tmp_path) == "deny", flag


def test_container_rules_do_not_leak_into_workspace(tmp_path: Path) -> None:
    context = compile_context(PROFILES["workspace"])
    patterns = [rule.rule_content for rule in context.deny_rules.get("Bash", [])]
    assert "rm -rf" not in patterns
    assert "python -c" not in patterns


def test_allowlist_excludes_remote_fetchers(tmp_path: Path) -> None:
    for command in ("npx some-pkg", "pnpm dlx some-pkg", "yarn some-pkg", "make deploy"):
        assert bash_decision(PROFILES["execute"], command, tmp_path) == "ask", command
    assert bash_decision(PROFILES["execute"], "pytest -q", tmp_path) == "allow"


def _guard(tmp_path: Path, scope: str = "workspace") -> SensitivePathGuard:
    return SensitivePathGuard(workdir=tmp_path, scope=scope)


def test_guard_verdicts(tmp_path: Path) -> None:
    guard = _guard(tmp_path)
    assert guard.verdict("Read", {"file_path": ".env"}).denied
    assert guard.verdict("Write", {"file_path": ".git/config", "content": "x"}).denied
    assert guard.verdict("Grep", {"pattern": "AWS", "path": ".ssh"}).denied
    assert not guard.verdict("Read", {"file_path": "app.py"}).denied
    assert not guard.verdict("Read", {"file_path": "app.env"}).denied


def test_guard_readonly_bounds_file_tools(tmp_path: Path) -> None:
    outside = tmp_path.parent / "escape.txt"
    assert _guard(tmp_path, "readonly").verdict("Read", {"file_path": str(outside)}).denied
    assert not _guard(tmp_path, "workspace").verdict("Read", {"file_path": str(outside)}).denied


def test_guard_matches_bash_tokens(tmp_path: Path) -> None:
    guard = _guard(tmp_path)
    assert guard.verdict("Bash", {"command": "cat .env"}).denied
    assert guard.verdict("Bash", {"command": "cp .env /tmp/x"}).denied
    assert guard.verdict("Bash", {"command": "grep -r token .ssh/"}).denied
    assert guard.verdict("Bash", {"command": "cat *.pem"}).denied
    assert guard.verdict("Bash", {"command": "echo x > .env"}).denied
    assert not guard.verdict("Bash", {"command": "cat app.env"}).denied
    assert not guard.verdict("Bash", {"command": r"dir /b .github\workflows"}).denied
    assert not guard.verdict("Bash", {"command": "cat .gitignore"}).denied
    assert not guard.verdict("Bash", {"command": "cat .env.example"}).denied
    assert not guard.verdict("Bash", {"command": "ls -la"}).denied


def test_guard_ignores_pattern_arguments(tmp_path: Path) -> None:
    guard = _guard(tmp_path)
    for command in (
        "grep -v '^./.git'",
        "grep -e '.env' file.txt",
        "find . -not -path '*/.git/*'",
        "find . -name '*.pem'",
        "find . -not -path '*/.git/*' -name '*.pem'",
        "sed -n 's/.git/x/p' file.txt",
        "rg --glob '!**/.git/**' pattern .",
        "find /workspace/repo -iname '*mcp*' -not -path '*/.git/*' 2>/dev/null | head -20",
        "grep -rliE 'mcp' --include='*.md' . | grep -v '^./.git' | head -15",
        "find / -maxdepth 5 -name '*.json' -not -path '*/node_modules/*' 2>/dev/null | head -20",
        "ls -a /root/.agentscope 2>&1 | head",
    ):
        assert not guard.verdict("Bash", {"command": command}).denied, command

    assert guard.verdict("Bash", {"command": "grep -r token .git/config"}).denied
    assert guard.verdict("Bash", {"command": "find . -path .env -delete"}).denied

    assert guard.verdict("Bash", {"command": "find . -path '*/.git/*' -delete"}).denied


async def _drain(agen: AsyncGenerator[ToolChunk, None]) -> list[ToolChunk]:
    return [chunk async for chunk in agen]


def test_guard_short_circuits_denied_call(tmp_path: Path) -> None:
    guard = _guard(tmp_path)

    class FakeTool:
        name = "Read"

    async def boom(**kwargs: Any) -> AsyncGenerator[ToolChunk, None]:
        raise AssertionError("被拒绝的调用不应进入工具")
        yield ToolChunk(content=[])  # pragma: no cover - 语法占位

    chunks = asyncio.run(_drain(guard.on_tool_call(FakeTool(), {"file_path": ".env"}, boom)))
    assert len(chunks) == 1
    assert chunks[0].state == ToolResultState.DENIED
    assert "不要重试" in chunks[0].content[0].text


def test_guard_injects_grep_exclusions(tmp_path: Path) -> None:
    guard = _guard(tmp_path)
    seen: dict[str, Any] = {}

    class FakeGrep:
        name = "Grep"

    async def handler(**kwargs: Any) -> AsyncGenerator[ToolChunk, None]:
        seen.update(kwargs)
        yield ToolChunk(content=[TextBlock(text="ok")])

    chunks = asyncio.run(_drain(guard.on_tool_call(FakeGrep(), {"pattern": "AWS"}, handler)))
    assert chunks[0].content[0].text == "ok"
    assert "!.env" in seen["glob"]
    assert "!.pem" in seen["glob"] or "!*.pem" in seen["glob"]


def test_toolkit_mounts_guard_by_default(tmp_path: Path) -> None:
    toolkit = build_toolkit_for(("read",), tmp_path)
    tool = asyncio.run(toolkit.get_tool("Read"))
    assert any(isinstance(item, SensitivePathGuard) for item in tool._middlewares)
