from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path

from devops_agent.workspace import sandbox_transfer as transfer

BUNDLE = "/tmp/seed.bundle"
SNAPSHOT = "/tmp/seed.tar"


AGENT_NAME = "devops-agent"
AGENT_EMAIL = "agent@local"


NO_COMMITS = "no-commits"


SHALLOW = "shallow-snapshot"


SEED_BEHIND = "sandbox_seed_behind"


HOST_DIRTY = "workspace_dirty"


class SeedError(RuntimeError):
    def __init__(self, code: str, message: str = "", **extra: object) -> None:
        self.code = code
        self.message = message or code
        self.extra = extra
        super().__init__(self.message)


def _git(root: Path, *args: str, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def is_git_repo(root: Path) -> bool:
    if not root.is_dir():
        return False
    return _git(root, "rev-parse", "--git-dir").returncode == 0


def has_commits(root: Path) -> bool:
    return _git(root, "rev-parse", "--verify", "HEAD").returncode == 0


def is_shallow(root: Path) -> bool:
    result = _git(root, "rev-parse", "--is-shallow-repository")
    return result.returncode == 0 and result.stdout.strip().lower() == "true"


def leak_paths(root: Path, patterns: list[str]) -> list[str]:
    result = _git(root, "ls-files", "-z")
    if result.returncode != 0:
        return []
    names = [name for name in result.stdout.split("\0") if name]
    return [name for name in names if _match(name, patterns)]


_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")


def _is_env_template(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith(".env") and lowered.endswith(_TEMPLATE_SUFFIXES)


def _match(path: str, patterns: list[str]) -> bool:
    normalized = path.replace("\\", "/")
    base = normalized.rsplit("/", 1)[-1]
    template = _is_env_template(base)
    for pattern in patterns:
        if not (fnmatch.fnmatch(normalized, pattern) or fnmatch.fnmatch(base, pattern)):
            continue
        if template and pattern in (".env.*", ".env*"):
            continue
        return True
    return False


def digest_of(root: Path) -> str:
    head = _git(root, "rev-parse", "HEAD")
    commit = head.stdout.strip() if head.returncode == 0 else "no-head"
    return hashlib.sha256(commit.encode("utf-8")).hexdigest()[:16]


def is_dirty(root: Path) -> bool:
    result = _git(root, "status", "--porcelain", "--untracked-files=all")
    return result.returncode == 0 and bool(result.stdout.strip())


def create_bundle(root: Path, dest: Path, *, timeout: float = 120.0, ref: str = "") -> int:
    if not has_commits(root):
        return 0
    target = ref or _upstream(root)
    result = _git(root, "bundle", "create", str(dest), target, timeout=timeout)
    if result.returncode != 0:
        raise SeedError("sandbox_seed_failed", (result.stderr or "").strip()[-500:])
    return dest.stat().st_size


async def require_git(backend: object) -> None:
    try:
        await transfer.run(backend, ["git", "--version"])
    except transfer.SandboxTransferError as exc:
        raise SeedError(
            "sandbox_seed_failed",
            "沙箱内没有 git：请用带 git 的黄金镜像（见 docker/sandbox.Dockerfile）",
            detail=exc.stderr,
        ) from exc


async def _check_seed_inputs(
    backend: object,
    root: Path,
    patterns: list[str],
    *,
    check_git: bool,
) -> None:
    if check_git:
        await require_git(backend)
    leaks = await asyncio.to_thread(leak_paths, root, patterns)
    if leaks:
        raise SeedError(
            "sandbox_seed_contains_secret",
            "仓库里有已提交的敏感文件，seed 会把它们送进远端沙箱",
            paths=leaks[:20],
            total=len(leaks),
        )


def _ensure_size(size: int, max_bytes: int, message: str) -> None:
    if size > max_bytes:
        raise SeedError("sandbox_seed_too_large", message, bytes=size, limit=max_bytes)


async def _push_archive(
    backend: object,
    root: Path,
    *,
    filename: str,
    writer: Callable[[Path, Path], object],
    remote: str,
    max_bytes: int,
    timeout: float,
    size_message: str,
) -> None:
    workdir = Path(tempfile.mkdtemp(prefix="devops-seed-"))
    archive = workdir / filename
    try:
        await asyncio.wait_for(asyncio.to_thread(writer, root, archive), timeout=timeout)
        _ensure_size(archive.stat().st_size, max_bytes, size_message)
        await transfer.push_file(backend, archive, remote)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def _repo_exists(backend: object, repo_path: str) -> bool:
    result = await transfer.run(
        backend,
        ["/bin/sh", "-c", f"test -d {repo_path}/.git && echo yes || echo no"],
    )
    return "yes" in result


async def _repo_ready(backend: object, repo_path: str) -> bool:
    """仓库是否已经 seed 过：有 `.git` 且 HEAD 指向一个提交。

    只看 `.git` 存在不够：上一次 seed 中途失败会留下一个**空仓**（`.git` 在、
    HEAD 未出生）。那种仓库走 fetch 路径只会拿到「远程 HEAD 不存在」的警告，
    最后在 checkout 时以「HEAD is not a commit」炸掉 —— 现场难懂。空仓应当
    当作「没 seed 过」重新 clone。
    """
    result = await transfer.run(
        backend,
        [
            "/bin/sh",
            "-c",
            f"test -d {repo_path}/.git"
            f" && git -C {repo_path} rev-parse --verify HEAD >/dev/null 2>&1"
            " && echo yes || echo no",
        ],
    )
    return "yes" in result


async def seed_git(
    backend: object,
    root: Path,
    *,
    repo_path: str,
    patterns: list[str],
    max_bytes: int,
    timeout: float,
    strategy: str = "ff-only",
    check_git: bool = True,
) -> tuple[str, bool, bool]:
    await _check_seed_inputs(backend, root, patterns, check_git=check_git)
    if not await asyncio.to_thread(has_commits, root):
        await _ensure_empty_repo(backend, repo_path)
        return NO_COMMITS, False, True

    upstream = await asyncio.to_thread(_upstream, root)
    await _push_archive(
        backend,
        root,
        filename="seed.bundle",
        writer=lambda source, dest: create_bundle(source, dest, ref=upstream),
        remote=BUNDLE,
        max_bytes=max_bytes,
        timeout=timeout,
        size_message="seed 包超过上限：改用沙箱内直连 clone，或调大 workspace.seed_max_bytes",
    )

    advanced = True
    try:
        if await _repo_ready(backend, repo_path):
            advanced = await _fetch(
                backend,
                repo_path,
                strategy=strategy,
                upstream=upstream,
            )
        else:
            await _clone(backend, repo_path, branch=upstream)
        await _checkout_agent_branch(backend, repo_path)
    finally:
        await transfer.run(backend, ["/bin/sh", "-c", f"rm -f {BUNDLE}"])
    return await asyncio.to_thread(digest_of, root), True, advanced


def _upstream(root: Path) -> str:
    name = _git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    return name if name and name != "HEAD" else "main"


async def _clone(backend: object, repo_path: str, *, branch: str) -> None:
    """从 bundle 克隆；`-b` 必须显式给分支。

    bundle 只含 `refs/heads/<branch>`、**没有 HEAD 条目**（只推当前分支是为了
    不把无关分支与潜在密钥送进沙箱）。此时 `git clone` 无法确定默认分支：
    git ≥ 2.5 会自己挑唯一那条分支，较老的 git（如沙箱镜像里的 2.47）会退回
    `master` 并给出「remote HEAD refers to nonexistent ref」，建出一个**空仓**，
    紧接着的 `checkout -B agent/workspace HEAD` 就以「HEAD is not a commit」失败。
    `-b` 把分支说清楚，两种 git 都稳。
    """
    await transfer.run(backend, ["/bin/sh", "-c", f"rm -rf {repo_path}"])
    await transfer.run(
        backend,
        ["git", "clone", "--no-hardlinks", "-b", branch, BUNDLE, repo_path],
    )


async def _fetch(backend: object, repo_path: str, *, strategy: str, upstream: str) -> bool:
    await transfer.run(
        backend,
        ["git", "-C", repo_path, "fetch", BUNDLE, "+refs/heads/*:refs/remotes/seed/*"],
    )
    merge = "reset --hard" if strategy == "reset" else "merge --ff-only"
    argv = ["/bin/sh", "-c", f"git -C {repo_path} {merge} refs/remotes/seed/{upstream}"]
    try:
        await transfer.run(backend, argv)
    except transfer.SandboxTransferError:
        return False
    return True


async def _checkout_agent_branch(backend: object, repo_path: str) -> None:
    await transfer.run(
        backend,
        ["/bin/sh", "-c", f"git -C {repo_path} checkout -B agent/workspace HEAD"],
    )


async def _ensure_empty_repo(backend: object, repo_path: str) -> None:
    if await _repo_exists(backend, repo_path):
        return
    await transfer.run(backend, ["/bin/sh", "-c", f"rm -rf {repo_path} && mkdir -p {repo_path}"])
    await transfer.run(backend, ["git", "-C", repo_path, "init"])


async def seed_snapshot(
    backend: object,
    root: Path,
    *,
    repo_path: str,
    patterns: list[str],
    max_bytes: int,
    timeout: float,
) -> tuple[str, bool, bool]:
    await _push_archive(
        backend,
        root,
        filename="seed.tar",
        writer=lambda source, dest: _write_tar(source, dest, patterns),
        remote=SNAPSHOT,
        max_bytes=max_bytes,
        timeout=timeout,
        size_message="快照超过上限",
    )
    try:
        await transfer.run(
            backend, ["/bin/sh", "-c", f"rm -rf {repo_path} && mkdir -p {repo_path}"]
        )
        await transfer.run(backend, ["tar", "-xf", SNAPSHOT, "-C", repo_path])
    finally:
        await transfer.run(backend, ["/bin/sh", "-c", f"rm -f {SNAPSHOT}"])
    return await asyncio.to_thread(digest_of, root), False, True


async def seed_shallow(
    backend: object,
    root: Path,
    *,
    repo_path: str,
    patterns: list[str],
    max_bytes: int,
    timeout: float,
    check_git: bool = True,
) -> tuple[str, bool, bool]:
    await _check_seed_inputs(backend, root, patterns, check_git=check_git)
    await seed_snapshot(
        backend,
        root,
        repo_path=repo_path,
        patterns=patterns,
        max_bytes=max_bytes,
        timeout=timeout,
    )
    await transfer.run(
        backend,
        [
            "/bin/sh",
            "-c",
            f"git -C {repo_path} init -q"
            f" && git -C {repo_path} add -A"
            f" && git -C {repo_path} -c user.name={AGENT_NAME} -c user.email={AGENT_EMAIL}"
            f" commit -q --allow-empty -m 'seed snapshot (shallow source)'"
            f" && git -C {repo_path} checkout -B agent/workspace",
        ],
    )
    return SHALLOW, True, True


_SKIP_DIRS = frozenset(
    {".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", ".pytest_cache"}
)


def _write_tar(root: Path, dest: Path, patterns: list[str]) -> None:
    try:
        with tarfile.open(dest, "w:gz") as tar:
            for path in sorted(root.rglob("*")):
                rel = path.relative_to(root)
                if any(part in _SKIP_DIRS for part in rel.parts):
                    continue
                name = rel.as_posix()
                if _match(name, patterns):
                    continue
                tar.add(path, arcname=name, recursive=False)
    except (OSError, tarfile.TarError) as exc:
        raise SeedError("sandbox_seed_failed", f"打包失败：{exc}") from exc


async def ensure_worktree(backend: object, repo_path: str, *, path: str, branch: str) -> None:
    exists = await transfer.run(
        backend, ["/bin/sh", "-c", f"test -d {path} && echo yes || echo no"]
    )
    if "yes" in exists:
        return
    probe = f"git -C {repo_path} rev-parse --verify {branch} >/dev/null 2>&1 && echo yes || echo no"
    has_branch = await transfer.run(backend, ["/bin/sh", "-c", probe])
    if "yes" in has_branch:
        await transfer.run(backend, ["git", "-C", repo_path, "worktree", "add", path, branch])
        return
    await transfer.run(
        backend, ["git", "-C", repo_path, "worktree", "add", "-b", branch, path, "HEAD"]
    )


async def repo_head(backend: object, repo_path: str) -> str:
    return (await transfer.run(backend, ["git", "-C", repo_path, "rev-parse", "HEAD"])).strip()


async def worktree_is_idle(backend: object, *, path: str, base_commit: str) -> bool:
    if not base_commit:
        return False
    dirty = await transfer.run(backend, ["/bin/sh", "-c", f"git -C {path} status --porcelain"])
    if dirty.strip():
        return False
    count = await transfer.run(
        backend,
        [
            "/bin/sh",
            "-c",
            f"git -C {path} rev-list --count {base_commit}..HEAD 2>/dev/null || echo x",
        ],
    )
    return count.strip() == "0"


async def remove_worktree(backend: object, *, repo_path: str, path: str, branch: str = "") -> None:
    await transfer.run(backend, ["git", "-C", repo_path, "worktree", "remove", "--force", path])
    if not branch:
        return
    try:
        await transfer.run(backend, ["git", "-C", repo_path, "branch", "-D", branch])
    except transfer.SandboxTransferError:
        pass


__all__ = [
    "AGENT_EMAIL",
    "AGENT_NAME",
    "BUNDLE",
    "HOST_DIRTY",
    "NO_COMMITS",
    "SEED_BEHIND",
    "SHALLOW",
    "SeedError",
    "create_bundle",
    "digest_of",
    "ensure_worktree",
    "has_commits",
    "is_dirty",
    "is_git_repo",
    "is_shallow",
    "leak_paths",
    "remove_worktree",
    "repo_head",
    "require_git",
    "seed_git",
    "seed_shallow",
    "seed_snapshot",
    "worktree_is_idle",
]
