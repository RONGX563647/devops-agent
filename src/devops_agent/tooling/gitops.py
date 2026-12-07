from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from agentscope.message import TextBlock
from agentscope.tool import BackendBase, FunctionTool, ToolBase, ToolChunk, ToolMiddlewareBase

_BRANCH_RE = re.compile(r"[A-Za-z0-9._/-]+")
_REMOTE_RE = re.compile(r"[A-Za-z0-9._-]+")
_BRANCH_PREFIXES = ("feat/", "fix/", "docs/", "refactor/", "test/", "chore/")
_PROTECTED_BRANCHES = frozenset({"main", "master", "HEAD"})
_MAX_TITLE = 200
_MAX_BODY = 60000
_MAX_OUTPUT = 2000
_TIMEOUT = 120

_PUSH_DESCRIPTION = (
    "把当前工作区的提交推送到远端分支，只允许 feat/fix/docs/refactor/test/chore 前缀，"
    "拒绝 main/master/HEAD，不支持 force。"
)
_PR_DESCRIPTION = (
    "基于当前分支创建 GitHub Pull Request；base 与 head 不能相同，"
    "正文通过 stdin 传入以避免命令行长度与转义问题。"
)
_PUSH_SCHEMA = {
    "type": "object",
    "properties": {
        "branch": {"type": "string", "description": "要推送的分支名"},
        "remote": {"type": "string", "description": "远端名，默认 origin"},
        "set_upstream": {"type": "boolean", "description": "是否用 -u 设置上游"},
    },
    "required": ["branch"],
    "additionalProperties": False,
}
_PR_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "PR 标题，1-200 字符"},
        "body": {"type": "string", "description": "PR 正文，最多 60000 字符"},
        "base": {"type": "string", "description": "目标分支，默认 main"},
        "draft": {"type": "boolean", "description": "是否创建草稿 PR"},
    },
    "required": ["title", "body"],
    "additionalProperties": False,
}

_LOCAL_BINARIES: tuple[str, ...] = ("git", "gh")


def _probe_binaries(backend_factory: Callable[[], BackendBase] | None) -> tuple[str, ...]:
    if backend_factory is not None:
        return ()
    return tuple(name for name in _LOCAL_BINARIES if shutil.which(name) is None)


def validate_branch(branch: str) -> str | None:
    name = branch.strip()
    if not name:
        return "分支名不能为空。"
    if name in _PROTECTED_BRANCHES:
        return f"拒绝直接推送受保护分支 {name}；请使用 feat/fix/docs/refactor/test/chore 分支。"
    if not _BRANCH_RE.fullmatch(name):
        return "分支名只允许字母、数字、点、下划线、斜杠与短横线。"
    if not name.startswith(_BRANCH_PREFIXES):
        return "分支名必须以 feat/、fix/、docs/、refactor/、test/ 或 chore/ 开头。"
    return None


def validate_remote(remote: str) -> str | None:
    name = remote.strip()
    if not name:
        return "remote 名不能为空。"
    if name.startswith("-"):
        return "remote 名不能以短横线开头。"
    if not _REMOTE_RE.fullmatch(name):
        return "remote 名只允许字母、数字、点、下划线与短横线。"
    return None


def push_argv(branch: str, remote: str = "origin", set_upstream: bool = True) -> list[str]:
    argv = ["git", "push"]
    if set_upstream:
        argv.append("-u")
    return [*argv, remote, branch]


def pr_argv(title: str, *, base: str, head: str, draft: bool = False) -> list[str]:
    argv = [
        "gh",
        "pr",
        "create",
        "--base",
        base,
        "--head",
        head,
        "--title",
        title,
        "--body-file",
        "-",
    ]
    if draft:
        argv.append("--draft")
    return argv


def _validate_pr(title: str, body: str, base: str) -> str | None:
    if not title.strip():
        return "标题不能为空。"
    if len(title) > _MAX_TITLE:
        return f"标题长度不能超过 {_MAX_TITLE} 个字符。"
    if len(body) > _MAX_BODY:
        return f"正文长度不能超过 {_MAX_BODY} 个字符。"
    target = base.strip()
    if not target:
        return "base 分支不能为空。"
    if target.startswith("-"):
        return "base 分支名不能以短横线开头。"
    if not _BRANCH_RE.fullmatch(target):
        return "base 分支名只允许字母、数字、点、下划线、斜杠与短横线。"
    return None


def _text(text: str) -> ToolChunk:
    return ToolChunk(content=[TextBlock(text=text)])


def _tail(text: str | None, limit: int = _MAX_OUTPUT) -> str:
    raw = (text or "").strip()
    return raw if len(raw) <= limit else raw[-limit:]


def _describe(label: str, code: int, stdout: str, stderr: str) -> ToolChunk:
    status = "成功" if code == 0 else "失败"
    lines = [f"[{label}] {status} exit={code}"]
    tail_err = _tail(stderr)
    tail_out = _tail(stdout)
    if tail_err:
        lines.append(f"stderr:\n{tail_err}")
    if tail_out:
        lines.append(f"stdout:\n{tail_out}")
    return _text("\n".join(lines))


Runner = Callable[[list[str], str | None], Awaitable[tuple[int, str, str]]]

BranchProbe = Callable[[], Awaitable[str | None]]


@dataclass(frozen=True, slots=True)
class GitopsTarget:
    run: Runner
    branch: BranchProbe
    missing: tuple[str, ...] = ()


def _local_run(argv: list[str], cwd: Path, stdin: str | None) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=_TIMEOUT,
            check=False,
            input=stdin,
        )
    except subprocess.TimeoutExpired:
        return -1, "", f"命令超时（{_TIMEOUT} 秒）：{' '.join(argv)}"
    except OSError as exc:
        return 127, "", f"命令执行失败：{exc}"
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _current_branch(cwd: Path) -> str | None:
    code, stdout, _ = _local_run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd, None)
    return (stdout.strip() or None) if code == 0 else None


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


async def _backend_run(
    backend: BackendBase, cwd: str, argv: list[str], stdin: str | None
) -> tuple[int, str, str]:
    args = list(argv)
    body_path = ""
    if stdin is not None and args and args[-1] == "-":
        body_path = f"{cwd.rstrip('/')}/.devops-agent-body-{uuid.uuid4().hex}.txt"
        await backend.write_file(body_path, stdin.encode("utf-8"))
        args[-1] = body_path
    try:
        result = await backend.exec_shell(args, cwd=cwd, timeout=_TIMEOUT)
    finally:
        if body_path:
            with contextlib.suppress(Exception):
                await backend.delete_path(body_path)
    return result.exit_code, _decode(result.stdout), _decode(result.stderr)


async def _backend_branch(backend: BackendBase, cwd: str) -> str | None:
    code, stdout, _ = await _backend_run(
        backend, cwd, ["git", "rev-parse", "--abbrev-ref", "HEAD"], None
    )
    return (stdout.strip() or None) if code == 0 else None


def _target_for(
    cwd: str,
    backend_factory: Callable[[], BackendBase] | None,
    missing: tuple[str, ...],
) -> GitopsTarget:
    if backend_factory is not None:

        async def run(argv: list[str], stdin: str | None) -> tuple[int, str, str]:
            return await _backend_run(backend_factory(), cwd, argv, stdin)

        async def branch() -> str | None:
            return await _backend_branch(backend_factory(), cwd)

    else:
        root = Path(cwd)

        async def run(argv: list[str], stdin: str | None) -> tuple[int, str, str]:
            return await asyncio.to_thread(_local_run, argv, root, stdin)

        async def branch() -> str | None:
            return await asyncio.to_thread(_current_branch, root)

    return GitopsTarget(run=run, branch=branch, missing=missing)


def build_gitops_tools(
    workdir: str | os.PathLike[str],
    middlewares: Sequence[ToolMiddlewareBase] | None = None,
    *,
    backend_factory: Callable[[], BackendBase] | None = None,
) -> list[ToolBase]:
    target = _target_for(str(workdir), backend_factory, _probe_binaries(backend_factory))
    mws = list(middlewares or [])

    async def git_push(
        branch: str = "",
        remote: str = "origin",
        set_upstream: bool = True,
    ) -> ToolChunk:
        reason = validate_branch(branch) or validate_remote(remote)
        if reason:
            return _text(f"[git_push] 拒绝执行：{reason}")
        if "git" in target.missing:
            return _text("[git_push] 未找到命令 git，请确认已安装且在 PATH 中。")
        argv = push_argv(branch.strip(), remote.strip(), set_upstream)
        return _describe("git", *await target.run(argv, None))

    async def gh_pr_create(
        title: str = "",
        body: str = "",
        base: str = "main",
        draft: bool = False,
    ) -> ToolChunk:
        reason = _validate_pr(title, body, base)
        if reason:
            return _text(f"[gh_pr_create] 拒绝执行：{reason}")
        if target.missing:
            return _text(
                f"[gh_pr_create] 未找到命令 {target.missing[0]}，请确认已安装且在 PATH 中。"
            )
        head = await target.branch()
        if head is None:
            return _text("[gh_pr_create] 无法确定当前分支，请在 git 仓库内执行。")
        reason = validate_branch(head)
        if reason:
            return _text(f"[gh_pr_create] 拒绝执行：{reason}")
        if head == base.strip():
            return _text("[gh_pr_create] 拒绝执行：base 与 head 不能相同。")
        argv = pr_argv(title, base=base.strip(), head=head, draft=draft)
        return _describe("gh", *await target.run(argv, body))

    return [
        FunctionTool(
            git_push,
            name="git_push",
            description=_PUSH_DESCRIPTION,
            input_schema=_PUSH_SCHEMA,
            is_concurrency_safe=False,
            middlewares=mws,
        ),
        FunctionTool(
            gh_pr_create,
            name="gh_pr_create",
            description=_PR_DESCRIPTION,
            input_schema=_PR_SCHEMA,
            is_concurrency_safe=False,
            middlewares=mws,
        ),
    ]


__all__ = [
    "build_gitops_tools",
    "GitopsTarget",
    "pr_argv",
    "push_argv",
    "validate_branch",
    "validate_remote",
]
