from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from devops_agent.config import env_process
from devops_agent.workspace import errors
from devops_agent.workspace.models import RepoInfo

_TIMEOUT_ENV = "DEVOPS_AGENT_GIT_TIMEOUT"
_ASKPASS_SCRIPT = """#!/bin/sh
case "$1" in
  *sername*) echo x-access-token ;;
  *) printf '%s\\n' "$DEVOPS_AGENT_GIT_SECRET" ;;
esac
"""
_REMOTE_RE = re.compile(r"^git@[^:\s]+:[^\s]+$")


def git_available() -> bool:
    return shutil.which("git") is not None


def validate_remote_url(url: str) -> str:
    text = str(url or "").strip()
    if not text:
        raise errors.WorkspaceError(errors.SOURCE_INVALID, "remote_url 不能为空")
    if text.startswith("https://") or text.startswith("ssh://"):
        return text
    if _REMOTE_RE.match(text):
        return text
    raise errors.WorkspaceError(
        errors.SOURCE_INVALID, "只支持 https:// / ssh:// / git@host:path 三种远端形态"
    )


def _env_with_secret(secret: str, askpass: Path | None) -> dict[str, str]:
    env = env_process()
    env["GIT_TERMINAL_PROMPT"] = "0"
    if askpass is not None:
        env["GIT_ASKPASS"] = str(askpass)
        env["DEVOPS_AGENT_GIT_SECRET"] = secret
    return env


def _askpass(secret: str) -> Path:
    handle = tempfile.NamedTemporaryFile(
        "w", prefix="devops-agent-askpass-", suffix=".sh", delete=False, encoding="utf-8"
    )
    handle.write(_ASKPASS_SCRIPT)
    handle.close()
    path = Path(handle.name)
    path.chmod(0o700)
    return path


def _run(
    args: list[str], *, timeout: int, secret: str = "", askpass: Path | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=_env_with_secret(secret, askpass),
        )
    except FileNotFoundError as exc:
        raise errors.WorkspaceError(errors.GIT_FAILED, "部署环境缺少 git") from exc
    except subprocess.TimeoutExpired as exc:
        raise errors.WorkspaceError(errors.GIT_FAILED, f"git 超时（{timeout}s）") from exc


def _tail(text: str, limit: int = 800) -> str:
    return (text or "").strip()[-limit:]


def detect(root: Path, *, timeout: int = 10) -> RepoInfo:
    if not git_available():
        return RepoInfo()
    probe = _run(["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"], timeout=timeout)
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return RepoInfo()
    branch = _run(["git", "-C", str(root), "branch", "--show-current"], timeout=timeout)
    commit = _run(["git", "-C", str(root), "rev-parse", "HEAD"], timeout=timeout)
    return RepoInfo(
        detected_git=True,
        branch=branch.stdout.strip() if branch.returncode == 0 else "",
        commit=commit.stdout.strip() if commit.returncode == 0 else "",
    )


def _clone_args(url: str, dest: Path, branch: str, depth: int) -> list[str]:
    args = ["git", "clone", "--no-tags"]
    if branch:
        args += ["--single-branch", "--branch", branch]
    if depth and depth > 0:
        args += ["--depth", str(depth)]
    return [*args, url, str(dest)]


def _clone_repo(args: list[str], credential: str, timeout: int) -> subprocess.CompletedProcess[str]:
    askpass = _askpass(credential) if credential else None
    try:
        return _run(args, timeout=timeout, secret=credential, askpass=askpass)
    finally:
        if askpass is not None:
            askpass.unlink(missing_ok=True)


def clone(
    url: str,
    dest: Path,
    *,
    branch: str = "",
    depth: int = 1,
    credential: str = "",
    timeout: int = 120,
) -> RepoInfo:
    if not git_available():
        raise errors.WorkspaceError(errors.GIT_FAILED, "部署环境缺少 git")
    dest.parent.mkdir(parents=True, exist_ok=True)
    result = _clone_repo(_clone_args(url, dest, branch, depth), credential, timeout)
    if result.returncode != 0:
        shutil.rmtree(dest, ignore_errors=True)
        raise errors.WorkspaceError(errors.GIT_FAILED, f"git clone 失败: {_tail(result.stderr)}")
    _disable_hooks(dest, worktree_scoped=False, timeout=timeout)
    info = detect(dest)
    if not info.detected_git:
        shutil.rmtree(dest, ignore_errors=True)
        raise errors.WorkspaceError(errors.GIT_FAILED, "克隆结果不是可用的 git 工作区")
    return RepoInfo(
        detected_git=True,
        branch=info.branch or branch,
        commit=info.commit,
    )


def validate_branch(name: str) -> str:
    text = str(name or "").strip()
    if not text:
        raise errors.WorkspaceError(errors.SOURCE_INVALID, "branch 不能为空")
    result = _run(["git", "check-ref-format", "--branch", text], timeout=10)
    if result.returncode != 0:
        raise errors.WorkspaceError(errors.SOURCE_INVALID, f"分支名不合法: {text}")
    return text


def main_root(root: Path, *, timeout: int = 10) -> Path | None:
    if not git_available():
        return None
    result = _run(["git", "-C", str(root), "rev-parse", "--git-common-dir"], timeout=timeout)
    if result.returncode != 0:
        return None
    raw = result.stdout.strip()
    if not raw:
        return None
    common = Path(raw)
    if not common.is_absolute():
        common = (root / common).resolve()
    return common.parent if common.name == ".git" else None


def _disable_hooks(dest: Path, *, worktree_scoped: bool, timeout: int) -> None:
    """关掉目标目录的 git 钩子。

    `worktree_scoped=True` 时写**工作树自己的**配置（`config.worktree`），
    不写仓库的共享配置 —— 后者会连带关掉源仓库的钩子。

    为什么会有这个区别：`git worktree add` 建出来的是**链接工作树**，
    `git -C <dest> config ...` 写的是源仓库的 `.git/config`（所有工作树共享）。
    于是「给工作区禁钩子」变成了「给用户的仓库禁钩子」—— 用户在自己仓库里
    装了 `core.hooksPath = .githooks`，一次建工作区就把它的钩子全关了，
    而且现象是「提交时钩子突然不跑了」，极难联想到工作区功能。

    前置条件是 `extensions.worktreeConfig`：没有它 git 不读 `config.worktree`，
    `--worktree` 也会直接报错。这个开关只影响「是否读每个工作树自己的配置」，
    本身无害。
    """
    if worktree_scoped:
        _run(
            ["git", "-C", str(dest), "config", "extensions.worktreeConfig", "true"],
            timeout=timeout,
        )
        _run(
            ["git", "-C", str(dest), "config", "--worktree", "core.hooksPath", "/dev/null"],
            timeout=timeout,
        )
        return
    _run(["git", "-C", str(dest), "config", "core.hooksPath", "/dev/null"], timeout=timeout)


def worktree_add(
    repo_root: Path,
    dest: Path,
    *,
    branch: str,
    base: str = "HEAD",
    timeout: int = 120,
) -> RepoInfo:
    if not git_available():
        raise errors.WorkspaceError(errors.GIT_FAILED, "部署环境缺少 git")
    dest.parent.mkdir(parents=True, exist_ok=True)
    result = _run(
        ["git", "-C", str(repo_root), "worktree", "add", "-b", branch, str(dest), base],
        timeout=timeout,
    )
    if result.returncode != 0 and "already exists" in (result.stderr or ""):
        result = _run(
            ["git", "-C", str(repo_root), "worktree", "add", str(dest), branch],
            timeout=timeout,
        )
    if result.returncode != 0:
        shutil.rmtree(dest, ignore_errors=True)
        raise errors.WorkspaceError(
            errors.GIT_FAILED, f"git worktree add 失败: {_tail(result.stderr)}"
        )
    _disable_hooks(dest, worktree_scoped=True, timeout=timeout)
    info = detect(dest)
    return RepoInfo(detected_git=True, branch=info.branch or branch, commit=info.commit)


def worktree_remove(repo_root: Path, dest: Path, *, timeout: int = 60) -> None:
    if git_available() and repo_root.is_dir():
        _run(
            ["git", "-C", str(repo_root), "worktree", "remove", "--force", str(dest)],
            timeout=timeout,
        )
        _run(["git", "-C", str(repo_root), "worktree", "prune"], timeout=timeout)
    if dest.exists():
        remove_managed_dir(dest)


def status_porcelain(root: Path, *, timeout: int = 20) -> list[str]:
    result = _run(["git", "-C", str(root), "status", "--porcelain"], timeout=timeout)
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line.strip()]


def diff(root: Path, *, timeout: int = 20) -> str:
    result = _run(["git", "-C", str(root), "diff"], timeout=timeout)
    return result.stdout if result.returncode == 0 else ""


def artifacts_dir(workspace_id: str) -> Path:
    path = Path(__file__).resolve().parents[3] / "workspace" / "artifacts" / workspace_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_delete_patch(root: Path, workspace_id: str, *, timeout: int = 20) -> Path:
    target = artifacts_dir(workspace_id) / f"delete-{int(time.time())}.patch"

    target.write_text(diff(root, timeout=timeout), encoding="utf-8", newline="")
    return target


def _relax_permissions(root: Path) -> None:
    if not root.exists():
        return
    file_mode = stat.S_IREAD | stat.S_IWRITE
    dir_mode = stat.S_IRWXU
    for dirpath, dirnames, filenames in os.walk(root):
        for name in filenames:
            os.chmod(os.path.join(dirpath, name), file_mode)
        for name in dirnames:
            os.chmod(os.path.join(dirpath, name), dir_mode)
    os.chmod(root, dir_mode)


def remove_managed_dir(root: Path) -> None:
    _relax_permissions(root)
    shutil.rmtree(root)


_PARTIAL_SUFFIX = ".patch.partial"
_PATCH_SUFFIX = ".patch"


def _patch_files(workspace_id: str) -> list[Path]:
    root = artifacts_dir(workspace_id)
    return [
        path
        for path in root.iterdir()
        if path.is_file()
        and (path.name.endswith(_PATCH_SUFFIX) or path.name.endswith(_PARTIAL_SUFFIX))
    ]


def list_artifacts(workspace_id: str) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for path in _patch_files(workspace_id):
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(
                    timespec="seconds"
                ),
                "partial": path.name.endswith(_PARTIAL_SUFFIX),
            }
        )
    return sorted(items, key=lambda item: str(item["modified_at"]), reverse=True)


def _resolve_patch(workspace_id: str, name: str) -> Path:
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise errors.WorkspaceError(errors.SANDBOX_PATCH_NOT_FOUND, "patch 不存在")
    path = artifacts_dir(workspace_id) / name
    if not path.is_file():
        raise errors.WorkspaceError(errors.SANDBOX_PATCH_NOT_FOUND, "patch 不存在")
    if name.endswith(_PARTIAL_SUFFIX):
        raise errors.WorkspaceError(
            errors.SANDBOX_PATCH_PARTIAL, "截断的 patch 不能直接应用", name=name
        )
    return path


def apply_artifact(
    workspace_id: str, name: str, root: Path, *, timeout: int = 60
) -> dict[str, object]:
    patch = _resolve_patch(workspace_id, name)
    if not root.is_dir():
        raise errors.WorkspaceError(errors.ROOT_MISSING, "工作区目录不存在")
    check = _run(["git", "-C", str(root), "apply", "--check", str(patch)], timeout=min(timeout, 30))
    if check.returncode != 0:
        raise errors.WorkspaceError(
            errors.SANDBOX_PATCH_CONFLICT,
            "宿主工作树与 patch 冲突，先用 git apply --check 检查",
            stderr=(check.stderr or "").strip()[-1000:],
        )
    done = _run(["git", "-C", str(root), "apply", str(patch)], timeout=timeout)
    if done.returncode != 0:
        raise errors.WorkspaceError(
            errors.SANDBOX_PATCH_CONFLICT,
            "patch 应用失败",
            stderr=(done.stderr or "").strip()[-1000:],
        )
    return {"name": name, "applied": True, "bytes": patch.stat().st_size}


def prune_artifacts(workspace_id: str, *, older_than_days: int) -> list[str]:
    cutoff = time.time() - older_than_days * 86400
    removed: list[str] = []
    for path in _patch_files(workspace_id):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed.append(path.name)
        except OSError:
            continue
    return removed


__all__ = [
    "apply_artifact",
    "artifacts_dir",
    "list_artifacts",
    "prune_artifacts",
    "clone",
    "detect",
    "diff",
    "git_available",
    "main_root",
    "remove_managed_dir",
    "status_porcelain",
    "validate_branch",
    "validate_remote_url",
    "worktree_add",
    "worktree_remove",
    "write_delete_patch",
]
