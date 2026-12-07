from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from agentscope.tool import ToolChunk

from devops_agent.contract import GITOPS_TOOL_NAMES
from devops_agent.tooling import build_gitops_tools
from devops_agent.tooling.gitops import (
    pr_argv,
    push_argv,
    validate_branch,
    validate_remote,
)
from devops_agent.tooling.selection import display_name


class _Spy:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.calls: list[dict[str, Any]] = []
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(
            argv, self.returncode, stdout=self.stdout, stderr=self.stderr
        )


@pytest.fixture()
def workdir(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo


def _tools(workdir: Path) -> dict[str, Any]:
    return {tool.name: tool for tool in build_gitops_tools(workdir)}


def _text(chunk: Any) -> str:
    return chunk.content[0].text


def _install(monkeypatch: pytest.MonkeyPatch, spy: _Spy) -> None:
    monkeypatch.setattr("devops_agent.tooling.gitops.subprocess.run", spy)


def _allow(monkeypatch: pytest.MonkeyPatch, *commands: str) -> None:
    monkeypatch.setattr(
        "devops_agent.tooling.gitops.shutil.which",
        lambda name: f"/usr/bin/{name}" if name in commands else None,
    )


def test_git_push_argv_pushes_with_upstream(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x"))
    assert spy.calls[0]["argv"] == ["git", "push", "-u", "origin", "feat/x"]
    assert _text(chunk).startswith("[git] 成功 exit=0")


def test_git_push_without_upstream_drops_dash_u(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    asyncio.run(_tools(workdir)["git_push"](branch="fix/y", set_upstream=False))
    assert spy.calls[0]["argv"] == ["git", "push", "origin", "fix/y"]


@pytest.mark.parametrize("branch", ["main", "master", "HEAD", ""])
def test_protected_or_empty_branch_is_rejected_without_running_command(
    monkeypatch: pytest.MonkeyPatch, workdir: Path, branch: str
) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch=branch))
    assert "拒绝执行" in _text(chunk)
    assert spy.calls == []


def test_branch_without_allowed_prefix_is_rejected(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="random-branch"))
    assert "必须以" in _text(chunk)
    assert spy.calls == []


def test_branch_with_shell_metacharacters_is_rejected() -> None:
    assert validate_branch("feat/x; rm -rf /") is not None
    assert validate_branch("feat/x") is None


def test_invalid_remote_is_rejected(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x", remote="origin; rm -rf /"))
    assert "remote" in _text(chunk)
    assert spy.calls == []
    assert validate_remote("origin-2") is None


def test_gh_pr_create_argv_and_body_on_stdin(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy(returncode=0, stdout="https://github.com/o/r/pull/1")
    monkeypatch.setattr("devops_agent.tooling.gitops._current_branch", lambda _cwd: "feat/x")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git", "gh")
    chunk = asyncio.run(_tools(workdir)["gh_pr_create"](title="标题", body="正文", base="main"))
    assert spy.calls[0]["argv"] == [
        "gh",
        "pr",
        "create",
        "--base",
        "main",
        "--head",
        "feat/x",
        "--title",
        "标题",
        "--body-file",
        "-",
    ]
    assert spy.calls[0]["input"] == "正文"
    assert "pull/1" in _text(chunk)


def test_gh_pr_create_draft_appends_flag() -> None:
    assert pr_argv("t", base="main", head="feat/x", draft=True)[-1] == "--draft"
    assert "--draft" not in pr_argv("t", base="main", head="feat/x", draft=False)


def test_gh_pr_create_base_equal_head_is_rejected(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    monkeypatch.setattr("devops_agent.tooling.gitops._current_branch", lambda _cwd: "feat/x")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git", "gh")
    chunk = asyncio.run(_tools(workdir)["gh_pr_create"](title="标题", body="正文", base="feat/x"))
    assert "不能相同" in _text(chunk)
    assert spy.calls == []


def test_gh_pr_create_rejects_oversized_title_and_body(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    _allow(monkeypatch, "git", "gh")
    tool = _tools(workdir)["gh_pr_create"]
    assert "标题长度" in _text(asyncio.run(tool(title="a" * 201, body="正文", base="main")))
    assert "正文长度" in _text(asyncio.run(tool(title="标题", body="b" * 60001, base="main")))


def test_gh_pr_create_rejects_protected_head(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    monkeypatch.setattr("devops_agent.tooling.gitops._current_branch", lambda _cwd: "main")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git", "gh")
    chunk = asyncio.run(_tools(workdir)["gh_pr_create"](title="标题", body="正文", base="develop"))
    assert "受保护分支" in _text(chunk)
    assert spy.calls == []


def test_missing_command_is_reported_not_raised(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch)
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x"))
    assert "未找到" in _text(chunk)
    assert spy.calls == []


def test_gh_pr_create_missing_gh_is_reported(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    monkeypatch.setattr("devops_agent.tooling.gitops._current_branch", lambda _cwd: "feat/x")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["gh_pr_create"](title="标题", body="正文", base="main"))
    assert "未找到命令 gh" in _text(chunk)
    assert spy.calls == []


def test_nonzero_exit_reports_code_and_stderr(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy(returncode=128, stderr="fatal: no upstream configured")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    text = _text(asyncio.run(_tools(workdir)["git_push"](branch="feat/x")))
    assert "失败" in text
    assert "exit=128" in text
    assert "no upstream configured" in text


def test_timeout_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    def _raise(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(argv, 120)

    monkeypatch.setattr("devops_agent.tooling.gitops.subprocess.run", _raise)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x"))
    assert "超时" in _text(chunk)


def test_returned_chunk_is_toolchunk_with_text(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy(returncode=0, stdout="ok")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x"))
    assert isinstance(chunk, ToolChunk)
    assert "成功" in chunk.content[0].text


def test_tool_names_and_contract_constants(workdir: Path) -> None:
    tools = build_gitops_tools(workdir)
    assert [tool.name for tool in tools] == list(GITOPS_TOOL_NAMES)
    assert GITOPS_TOOL_NAMES == ("git_push", "gh_pr_create")
    assert push_argv("feat/x")[0] == "git"


def test_display_names_are_registered() -> None:
    assert display_name("git_push") == "GitPush"
    assert display_name("gh_pr_create") == "PRCreate"


def test_cwd_is_the_workdir(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    asyncio.run(_tools(workdir)["git_push"](branch="feat/x"))
    assert os.fspath(spy.calls[0]["cwd"]) == os.fspath(workdir)


def test_empty_remote_is_rejected(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x", remote="  "))
    assert "remote 名不能为空" in _text(chunk)
    assert spy.calls == []


def test_stderr_and_stdout_are_truncated_to_tail(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy(returncode=1, stdout="O" * 3000 + "TAIL", stderr="E" * 3000 + "TAIL")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    text = _text(asyncio.run(_tools(workdir)["git_push"](branch="feat/x")))
    assert "exit=1" in text
    assert text.count("E" * 3000) == 0
    assert text.count("O" * 3000) == 0
    assert text.count("TAIL") == 2


def test_os_error_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    def _raise(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise OSError("boom")

    monkeypatch.setattr("devops_agent.tooling.gitops.subprocess.run", _raise)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x"))
    assert "命令执行失败" in _text(chunk)


def test_empty_title_is_rejected(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    _allow(monkeypatch, "git", "gh")
    chunk = asyncio.run(_tools(workdir)["gh_pr_create"](title="  ", body="正文", base="main"))
    assert "标题不能为空" in _text(chunk)


def test_empty_or_invalid_base_is_rejected(monkeypatch: pytest.MonkeyPatch, workdir: Path) -> None:
    _allow(monkeypatch, "git", "gh")
    tool = _tools(workdir)["gh_pr_create"]
    assert "base 分支不能为空" in _text(asyncio.run(tool(title="标题", body="正文", base="  ")))
    assert "base 分支名只允许" in _text(
        asyncio.run(tool(title="标题", body="正文", base="bad base"))
    )


def test_gh_pr_create_rejects_bad_current_branch(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    monkeypatch.setattr("devops_agent.tooling.gitops._current_branch", lambda _cwd: "random")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git", "gh")
    chunk = asyncio.run(_tools(workdir)["gh_pr_create"](title="标题", body="正文", base="main"))
    assert "拒绝执行" in _text(chunk)
    assert spy.calls == []


def test_gh_pr_create_reports_unresolvable_branch(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy(returncode=1, stderr="not a git repo")
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git", "gh")
    chunk = asyncio.run(_tools(workdir)["gh_pr_create"](title="标题", body="正文", base="main"))
    assert "无法确定当前分支" in _text(chunk)
    assert spy.calls[0]["argv"] == ["git", "rev-parse", "--abbrev-ref", "HEAD"]


def test_current_branch_os_error_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    from devops_agent.tooling.gitops import _current_branch

    def _raise(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise OSError("no git")

    monkeypatch.setattr("devops_agent.tooling.gitops.subprocess.run", _raise)
    assert _current_branch(Path(".")) is None


def test_current_branch_empty_stdout_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from devops_agent.tooling.gitops import _current_branch

    spy = _Spy(returncode=0, stdout="  \n")
    _install(monkeypatch, spy)
    assert _current_branch(Path(".")) is None


@pytest.mark.parametrize("remote", ["-f", "--force", "-", "-o", "--mirror"])
def test_remote_that_looks_like_git_option_is_rejected(
    monkeypatch: pytest.MonkeyPatch, workdir: Path, remote: str
) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git")
    chunk = asyncio.run(_tools(workdir)["git_push"](branch="feat/x", remote=remote))
    assert "短横线" in _text(chunk)
    assert spy.calls == []


def test_base_that_looks_like_gh_option_is_rejected(
    monkeypatch: pytest.MonkeyPatch, workdir: Path
) -> None:
    spy = _Spy()
    _install(monkeypatch, spy)
    _allow(monkeypatch, "git", "gh")
    chunk = asyncio.run(
        _tools(workdir)["gh_pr_create"](title="标题", body="正文", base="--repo evil/repo")
    )
    assert "短横线" in _text(chunk)
    assert spy.calls == []


def test_gitops_tools_are_reachable_through_the_catalog(workdir: Path) -> None:
    from devops_agent.tooling import build_toolkit_for

    names = ("read", *GITOPS_TOOL_NAMES)
    toolkit = build_toolkit_for(names, workdir)
    registered = {schema["function"]["name"] for schema in asyncio.run(toolkit.get_tool_schemas())}
    assert set(GITOPS_TOOL_NAMES) <= registered


def test_catalog_rejects_unknown_tool_but_accepts_gitops(workdir: Path) -> None:
    from devops_agent.tooling import build_toolkit_for

    with pytest.raises(ValueError, match="未知工具"):
        build_toolkit_for(("teleport",), workdir)

    assert build_toolkit_for(GITOPS_TOOL_NAMES, workdir) is not None


def test_catalog_shares_tool_middlewares_with_gitops(workdir: Path) -> None:
    from unittest.mock import MagicMock

    from devops_agent.tooling import build_toolkit_for

    middleware = MagicMock()
    toolkit = build_toolkit_for(GITOPS_TOOL_NAMES, workdir, [middleware])
    for name in GITOPS_TOOL_NAMES:
        tool = asyncio.run(toolkit.get_tool(name))
        assert tool is not None, name
        assert middleware in tool._middlewares, name


def test_sandbox_target_runs_through_the_backend(workdir: Path) -> None:
    from agentscope.tool import LocalBackend

    class _RecordingBackend(LocalBackend):
        def __init__(self) -> None:
            super().__init__(workdir=str(workdir))
            self.calls: list[list[str]] = []

        async def exec_shell(
            self, command: list[str], *, cwd: str | None = None, timeout: float | None = None
        ) -> Any:
            self.calls.append(list(command))
            from agentscope.tool import ExecResult

            return ExecResult(exit_code=0, stdout=b"ok", stderr=b"")

    backend = _RecordingBackend()
    tools = {
        tool.name: tool for tool in build_gitops_tools(workdir, backend_factory=lambda: backend)
    }
    chunk = asyncio.run(tools["git_push"](branch="feat/x"))
    assert "成功" in _text(chunk)
    assert backend.calls == [["git", "push", "-u", "origin", "feat/x"]]


def test_sandbox_pr_body_goes_through_a_backend_file(workdir: Path) -> None:
    from agentscope.tool import ExecResult, LocalBackend

    class _RecordingBackend(LocalBackend):
        def __init__(self) -> None:
            super().__init__(workdir=str(workdir))
            self.commands: list[list[str]] = []
            self.written: dict[str, bytes] = {}

        async def exec_shell(
            self, command: list[str], *, cwd: str | None = None, timeout: float | None = None
        ) -> Any:
            self.commands.append(list(command))
            if command[1:4] == ["rev-parse", "--abbrev-ref", "HEAD"]:
                return ExecResult(exit_code=0, stdout=b"feat/x\n", stderr=b"")
            return ExecResult(exit_code=0, stdout=b"created", stderr=b"")

        async def write_file(self, path: str, data: bytes) -> None:
            self.written[path] = data

        async def delete_path(self, path: str) -> None:
            self.written.pop(path, None)

    backend = _RecordingBackend()
    tools = {
        tool.name: tool for tool in build_gitops_tools(workdir, backend_factory=lambda: backend)
    }
    chunk = asyncio.run(tools["gh_pr_create"](title="标题", body="正文", base="main"))

    assert "成功" in _text(chunk)
    pr_call = backend.commands[-1]
    assert pr_call[:2] == ["gh", "pr"]
    assert pr_call[pr_call.index("--head") + 1] == "feat/x"
    body_path = pr_call[-1]
    assert body_path.endswith(".txt")
    assert "--body-file" in pr_call
    assert backend.written == {}
