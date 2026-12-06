"""patch 回灌：沙箱 → 宿主 artifacts（SPEC-0026 §6.3）。

回灌的是**补丁文件**，不是「同步」。三条理由写在这里，免得后来者想加双向同步：

- 沙箱会被平台 TTL 回收，双向同步的任何一端都可能是刚消失的那一端；
- 会话各自一棵工作树，双边同步需要一个跨树的合并策略与锁；
- `.git/index` 与工作树分离，双向覆盖极易把索引进坏。

所以：每轮把 worktree 的改动提交成一条 commit（patch 只含本轮增量），再把
`diff --cached HEAD` 取回宿主。**不自动 apply** —— 宿主可能被人改过，静默失败的
apply 比「没应用」更糟；patch 落到 artifacts 就是交付物，由人或显式操作触发。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.workspace import sandbox_transfer as transfer

# 截断时保留的正文大小：`--stat` 摘要 + 这么大的一截，足够看清改了什么
TRUNCATE_BYTES = 2 * 1024 * 1024

_PATCH = "/tmp/sync.patch"

# 每个 argv 元素是一条独立参数：`"add -A"` 拼成一个元素会让 git 把它当成子命令名
_ADD = ("add", "-A")


def patch_name(
    reason: str, session_id: str, stamp: str | None = None, *, partial: bool = False
) -> str:
    """`<reason>-<sid>-<ts>.patch`；截断文件加 `.partial`，禁止被误 apply。"""
    when = stamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    tag = _short(session_id)
    suffix = ".patch.partial" if partial else ".patch"
    return f"{reason or 'sync'}-{tag}-{when}{suffix}"


def _short(session_id: str) -> str:
    clean = "".join(ch for ch in session_id if ch.isalnum())[:12]
    return clean or "nosession"


async def sync_out(
    backend: Any,
    *,
    workdir: str,
    artifacts: Path,
    reason: str,
    session_id: str,
    max_bytes: int,
    timeout: float,
) -> dict[str, object]:
    """取回该工作树的改动；返回 `{path, bytes, truncated, committed}`。

    没有改动时 `path` 为空串（不是错误）：一轮纯查询不该产生空 patch 文件。
    """
    if not await _is_repo(backend, workdir):
        return _empty("sandbox_history_unavailable")
    if not await _has_head(backend, workdir):
        return _empty("sandbox_history_unavailable")

    await transfer.run(backend, ["git", "-C", workdir, *_ADD])
    has_diff = await transfer.run(
        backend,
        ["/bin/sh", "-c", f"git -C {workdir} diff --cached --quiet HEAD; echo $?"],
    )
    if has_diff.strip() not in ("1",):
        # 0 = 无差异；其它 = 命令失败。两种情况都不产出 patch。
        return _empty("")

    stat = await transfer.run(backend, ["git", "-C", workdir, "diff", "--cached", "--stat", "HEAD"])
    await transfer.run(
        backend,
        [
            "/bin/sh",
            "-c",
            f"git -C {workdir} diff --binary --cached HEAD > {_PATCH}.tmp"
            f" && mv {_PATCH}.tmp {_PATCH}",
        ],
        timeout=timeout,
    )
    size = int((await transfer.run(backend, ["/bin/sh", "-c", f"wc -c < {_PATCH}"])).strip() or 0)
    truncated = size > max_bytes
    if truncated:
        keep = min(TRUNCATE_BYTES, max_bytes)
        await transfer.run(
            backend,
            [
                "/bin/sh",
                "-c",
                f"head -c {keep} {_PATCH} > {_PATCH}.tmp && mv {_PATCH}.tmp {_PATCH}",
            ],
        )

    artifacts.mkdir(parents=True, exist_ok=True)
    target = artifacts / patch_name(reason, session_id, partial=truncated)
    staging = target.with_name(f"{target.name}.tmp")
    await transfer.pull_file(backend, _PATCH, staging)
    if truncated:
        _prepend_stat(staging, stat)
    staging.replace(target)

    committed = await _commit(backend, workdir, session_id)
    await transfer.run(backend, ["/bin/sh", "-c", f"rm -f {_PATCH}"])
    return {
        "path": str(target),
        "bytes": target.stat().st_size,
        "truncated": truncated,
        "committed": committed,
    }


def _prepend_stat(patch: Path, stat: str) -> None:
    """截断的 patch 前面补一段 `--stat`：没有它，读者只看到半截二进制 diff。"""
    body = patch.read_bytes()
    header = f"# truncated: stat follows\n{stat}\n".encode()
    patch.write_bytes(header + body)


def _empty(code: str) -> dict[str, object]:
    return {"path": "", "bytes": 0, "truncated": False, "committed": False, "code": code}


async def _is_repo(backend: Any, workdir: str) -> bool:
    out = await transfer.run(
        backend, ["/bin/sh", "-c", f"git -C {workdir} rev-parse --git-dir >/dev/null 2>&1; echo $?"]
    )
    return out.strip() == "0"


async def _has_head(backend: Any, workdir: str) -> bool:
    out = await transfer.run(
        backend,
        ["/bin/sh", "-c", f"git -C {workdir} rev-parse --verify HEAD >/dev/null 2>&1; echo $?"],
    )
    return out.strip() == "0"


async def _commit(backend: Any, workdir: str, session_id: str) -> bool:
    """提交本轮改动（作者固定 agent<agent@local>）；已无待提交内容则跳过。

    参数用 argv 直接传给 git，不拼 `/bin/sh -c`：`session_id` 来自请求，拼进
    单引号字符串就是一个命令注入面。
    """
    message = f"agent: session {session_id} turn"
    try:
        await transfer.run(
            backend,
            [
                "git",
                "-C",
                workdir,
                "-c",
                "user.name=devops-agent",
                "-c",
                "user.email=agent@local",
                "commit",
                "-q",
                "-m",
                message,
            ],
        )
    except transfer.SandboxTransferError:
        return False
    return True


__all__ = ["TRUNCATE_BYTES", "patch_name", "sync_out"]
