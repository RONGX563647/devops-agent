"""seed 通道：宿主 → 沙箱（SPEC-0026 §6.1）。

三条不变量：

1. **单向**。seed 只推过去，永不回流；回灌走 `sandbox_sync`，那是有名有姓的
   patch 文件，不是「同步」。
2. **先过密钥闸**。`.gitignore` 只挡未跟踪文件，**已提交**的 `.env` 会被 bundle
   原样送进远端沙箱 —— 而沙箱在远端，事后清理不可验证。所以命中即 400，
   不生成 bundle。
3. **失败要能分级**。缺 git、包太大、clone 超时是三种不同的处置（换镜像 /
   改配置 / 重试），错误码必须分开，否则前端只能给一句「失败了」。

非 git 工作区退化为 tar 快照：能干活、能看文件，但没有历史，也就不支持 patch
回灌（`history=false`，前端明示「只做单向快照」）。
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from devops_agent.workspace import sandbox_transfer as transfer

# 沙箱内 seed 的落地位置（与 REPO_PATH 同源，这里只作为中转文件名）
BUNDLE = "/tmp/seed.bundle"
SNAPSHOT = "/tmp/seed.tar"

# 打包时固定使用的身份：沙箱内的 commit 不该冒充用户
AGENT_NAME = "devops-agent"
AGENT_EMAIL = "agent@local"

# 「有 .git 但没有提交」的指纹哨兵：`bundle --all` 对空仓无从下手，可空指纹又
# 会让每轮都判定「还没 seed」——而重播的第一件事是 `rm -rf` 仓库。
NO_COMMITS = "no-commits"

# 浅克隆的指纹哨兵：沙箱里是「快照 + 合成提交」，没有宿主的真实增量历史。
# 指纹固定后不再每轮重播（重播会 `rm -rf` 掉沙箱里的改动）；宿主有新提交时
# 需要显式 rebuild 才能重新播。
SHALLOW = "shallow-snapshot"

# 增量追不上：宿主有新提交，但沙箱根分支的 ff-only 合并失败（通常是有未回灌
# 的改动）。这不是 seed 失败 —— 代码已经播过，只是沙箱停在旧基线。必须显式
# 记录，否则界面会一直显示 ready，用户以为模型看到的是最新代码。
SEED_BEHIND = "sandbox_seed_behind"

# 宿主工作树有未提交改动：bundle 只播已提交状态，沙箱看不到这些改动。
# 这不是 seed 失败，但必须显式标记，否则模型会把「旧代码」当成当前代码回答。
HOST_DIRTY = "workspace_dirty"


class SeedError(RuntimeError):
    """seed 失败：带稳定错误码，由适配层翻成 HTTP。"""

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
    """是否 git 仓库；路径不存在 / 没有 .git 都返回 False（不抛）。"""
    if not root.is_dir():
        return False
    return _git(root, "rev-parse", "--git-dir").returncode == 0


def has_commits(root: Path) -> bool:
    """空仓库（只有 .git 没有提交）不能 `bundle --all`，要单独处理。"""
    return _git(root, "rev-parse", "--verify", "HEAD").returncode == 0


def is_shallow(root: Path) -> bool:
    """浅克隆（`git clone --depth=N`）不能用 `bundle --all` 复原。

    浅仓的 HEAD 提交记录着不存在的父提交，bundle 不带父对象，接收端
    `git clone` 会报 `remote did not send all necessary objects`。
    """
    result = _git(root, "rev-parse", "--is-shallow-repository")
    return result.returncode == 0 and result.stdout.strip().lower() == "true"


def leak_paths(root: Path, patterns: list[str]) -> list[str]:
    """列出**已提交**且命中排除模式的文件；空列表表示可以安全 seed。"""
    result = _git(root, "ls-files", "-z")
    if result.returncode != 0:
        return []
    names = [name for name in result.stdout.split("\0") if name]
    return [name for name in names if _match(name, patterns)]


# 模板文件不是密钥：`.env.example` / `.env.sample` / `.env.template` / `.env.dist`
# 都会被 `.env.*` 命中，但里面只有占位符。已提交的模板不应阻止 seed —— 否则
# 带 `.env.example` 的仓库（包括本仓库自己）永远进不了沙箱。
_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")


def _is_env_template(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith(".env") and lowered.endswith(_TEMPLATE_SUFFIXES)


def _match(path: str, patterns: list[str]) -> bool:
    """按「整路径」与「任一路径段之后」两种口径匹配排除模式。

    只比 basename 会漏掉 `secrets/prod.yaml`（模式是 `secrets/**`）；
    只比整路径会漏掉任何一级目录下的 `.env` —— 两种都要试。

    `.env.*` 对 `.env.example` 这类模板放行；如果用户显式把模板名写进
    patterns，仍然按显式规则拦截（显式 > 默认）。
    """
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
    """seed 指纹：只取 `HEAD`。

    bundle 只带 refs，**不带工作树**；把脏文件数算进指纹会造出「指纹变了、
    内容没进去」的假同步。未提交改动由 `HOST_DIRTY` 显式标记，宿主提交后
    HEAD 变化才触发下一次 seed。
    """
    head = _git(root, "rev-parse", "HEAD")
    commit = head.stdout.strip() if head.returncode == 0 else "no-head"
    return hashlib.sha256(commit.encode("utf-8")).hexdigest()[:16]


def is_dirty(root: Path) -> bool:
    """宿主工作树是否有未提交改动（含未跟踪、不含被忽略）；非 git 返回 False。"""
    result = _git(root, "status", "--porcelain", "--untracked-files=all")
    return result.returncode == 0 and bool(result.stdout.strip())


def create_bundle(root: Path, dest: Path, *, timeout: float = 120.0, ref: str = "") -> int:
    """生成当前分支的 bundle；返回字节数。空仓库按「无提交」返回 0。

    只带 `ref`（默认宿主当前分支）而不是 `--all`：沙箱只需要这条线上的历史，
    其它分支 / 标签既不参与 worktree，也不该被顺带送进远端。历史里的旧密钥
    仍会随这条分支的祖先提交进入 bundle，这是 seed 的已知边界（见 SPEC-0026）。
    """
    if not has_commits(root):
        return 0
    target = ref or _upstream(root)
    result = _git(root, "bundle", "create", str(dest), target, timeout=timeout)
    if result.returncode != 0:
        raise SeedError("sandbox_seed_failed", (result.stderr or "").strip()[-500:])
    return dest.stat().st_size


async def require_git(backend: object) -> None:
    """黄金镜像必须装 git（E-6）；缺了就在 seed 之前给出可行动的错误。"""
    try:
        await transfer.run(backend, ["git", "--version"])
    except transfer.SandboxTransferError as exc:
        raise SeedError(
            "sandbox_seed_failed",
            "沙箱内没有 git：请用带 git 的黄金镜像（见 docker/sandbox.Dockerfile）",
            detail=exc.stderr,
        ) from exc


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
    """把宿主仓库推成沙箱里的 `repo_path`；返回 `(digest, history, advanced)`。

    `history=True` 表示有完整 git 历史（可以 patch 回灌）；空仓库/非 git 为 False。
    `advanced=False` 表示沙箱已存在但 ff-only 没追上宿主（有未回灌改动），
    上层必须记 `SEED_BEHIND`，不能把宿主指纹当成已同步。
    """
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
    if not await asyncio.to_thread(has_commits, root):
        await _ensure_empty_repo(backend, repo_path)
        return NO_COMMITS, False, True

    workdir = Path(tempfile.mkdtemp(prefix="devops-seed-"))
    bundle = workdir / "seed.bundle"
    upstream = await asyncio.to_thread(_upstream, root)
    try:
        size = await asyncio.wait_for(
            asyncio.to_thread(create_bundle, root, bundle, ref=upstream), timeout=timeout
        )
        if size > max_bytes:
            raise SeedError(
                "sandbox_seed_too_large",
                "seed 包超过上限：改用沙箱内直连 clone，或调大 workspace.seed_max_bytes",
                bytes=size,
                limit=max_bytes,
            )
        await transfer.push_file(backend, bundle, BUNDLE)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    advanced = True
    try:
        exists = await transfer.run(
            backend, ["/bin/sh", "-c", f"test -d {repo_path}/.git && echo yes || echo no"]
        )
        if "yes" not in exists:
            await _clone(backend, repo_path)
        else:
            advanced = await _fetch(backend, repo_path, strategy=strategy, upstream=upstream)
        await _checkout_agent_branch(backend, repo_path)
    finally:
        await transfer.run(backend, ["/bin/sh", "-c", f"rm -f {BUNDLE}"])
    return await asyncio.to_thread(digest_of, root), True, advanced


def _upstream(root: Path) -> str:
    """宿主当前分支名：fetch 之后要按它找远端跟踪引用。

    不能用沙箱里的 HEAD 分支（那是 `agent/workspace`）——bundle 只带宿主的
    `refs/heads/*`，`refs/remotes/seed/agent/workspace` 永远不存在，merge 会失败
    且被静默吞掉，表现为「宿主新提交永远进不去沙箱」。
    """
    name = _git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    return name if name and name != "HEAD" else "main"


async def _clone(backend: object, repo_path: str) -> None:
    """`git clone` 要求目标目录为空 —— 已存在但为空时先删掉再 clone。"""
    await transfer.run(backend, ["/bin/sh", "-c", f"rm -rf {repo_path}"])
    await transfer.run(backend, ["git", "clone", "--no-hardlinks", BUNDLE, repo_path])


async def _fetch(backend: object, repo_path: str, *, strategy: str, upstream: str) -> bool:
    """已 seed 的沙箱增量更新：只允许 fast-forward，不静默 reset。

    reset 会把沙箱里没回灌的改动直接抹掉 —— 那比「宿主新提交没进去」糟得多。
    返回是否真的追上了；`False` 时上层必须把 `SEED_BEHIND` 写进绑定行，而不是
    假装同步成功（旧实现会吞掉异常并继续写宿主指纹，沙箱永久落后且无告警）。
    """
    await transfer.run(
        backend,
        ["git", "-C", repo_path, "fetch", BUNDLE, "+refs/heads/*:refs/remotes/seed/*"],
    )
    merge = "reset --hard" if strategy == "reset" else "merge --ff-only"
    argv = ["/bin/sh", "-c", f"git -C {repo_path} {merge} refs/remotes/seed/{upstream}"]
    try:
        await transfer.run(backend, argv)
    except transfer.SandboxTransferError:
        # 沙箱里有未回灌的改动：保留现状，等回灌后再合并。
        return False
    return True


async def _checkout_agent_branch(backend: object, repo_path: str) -> None:
    """把 clone 出来的 HEAD 换到 agent 分支，避免模型直接改「上游分支」。"""
    await transfer.run(
        backend,
        ["/bin/sh", "-c", f"git -C {repo_path} checkout -B agent/workspace HEAD"],
    )


async def _ensure_empty_repo(backend: object, repo_path: str) -> None:
    """空仓库：建一个带初始分支的空仓，让后续 worktree / diff 命令都成立。

    已存在就不动：这个方法会被重复 seed 撞上，而 `rm -rf` 会把沙箱里已经有
    的改动抹掉（空仓 + 模型写了文件，正是「还没有第一次提交」的常态）。
    """
    exists = await transfer.run(
        backend, ["/bin/sh", "-c", f"test -d {repo_path}/.git && echo yes || echo no"]
    )
    if "yes" in exists:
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
    """非 git / 浅克隆：tar 快照单向推过去，`history=False`。

    快照不是 git 对象，`leak_paths()` 的「已跟踪文件」闸门管不到它；因此
    打包时必须逐条按 `patterns` 过滤，否则未跟踪的 `.env` / 私钥会被原样
    送进远端。`.git` 与 `node_modules` / `.venv` 这类可重建目录直接跳过。
    """
    workdir = Path(tempfile.mkdtemp(prefix="devops-seed-"))
    archive = workdir / "seed.tar"
    try:
        await asyncio.wait_for(
            asyncio.to_thread(_write_tar, root, archive, patterns), timeout=timeout
        )
        size = archive.stat().st_size
        if size > max_bytes:
            raise SeedError("sandbox_seed_too_large", "快照超过上限", bytes=size, limit=max_bytes)
        await transfer.push_file(backend, archive, SNAPSHOT)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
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
    """浅克隆：快照 + 沙箱内合成一个提交，保留 worktree / patch 能力。

    浅仓的 HEAD 指向不存在的父提交，`bundle --all` 生成的文件无法被 clone；
    这里改为把当前工作树打成快照，在沙箱里 `git init` 后提交一次，形成
    `agent/workspace` 分支。宿主真实历史不完整，因此返回 `SHALLOW` 哨兵：
    上层不会每轮重播（重播会 `rm -rf` 掉沙箱改动），宿主有新提交时由显式
    rebuild 重新播种。
    """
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
    """打包工作树（跳过可重建目录与敏感路径）；失败按 seed_failed 归类。

    过滤必须在打包时做，而不是靠 `git ls-files`：快照里可能有未跟踪的 `.env`。
    `arcname` 一律走 posix：Windows 上 `str(rel)` 带反斜杠，tar 解出来会是一个
    名字里含反斜杠的文件（在 Linux 侧看着像目录，实际不是）。
    """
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
    """给会话开一棵独立工作树（已存在则复用）。

    `-B` 会重置已有分支，等于抹掉该会话的回灌基线；所以先看分支在不在，
    在就直接 attach，不在才新建。
    """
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
    """沙箱仓库当前 HEAD；登记工作树基线时用。"""
    return (await transfer.run(backend, ["git", "-C", repo_path, "rev-parse", "HEAD"])).strip()


async def worktree_is_idle(backend: object, *, path: str, base_commit: str) -> bool:
    """工作树是否「没有未提交改动，也没有超出基线的提交」。

    只有这种树可以被上限回收；有改动的树宁可让新会话报错，也不静默丢弃。
    """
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
    """移除工作树并尽量删掉对应分支；分支删除失败不影响树已移除。"""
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
