"""工作区 ↔ 沙箱绑定（SPEC-0026 §4/§5）—— 领域规则与登记的唯一入口。

三件事只在这里定义，别处不许各写一份：

1. **复用键**（`bind_key`）：新工作区直接用 `ws_xxx`，老记录保留迁移时写入的值；
   从 `sandbox_id` 反查工作区不需要再算一次路径哈希，日志里两者也能直接对上。
2. **状态机**：`none → provisioning → ready ⇄ paused`，`lost` 表示平台已回收。
   状态不是装饰：`lost` 要重建并 `epoch+1`，`paused` 直接 resume，处置完全不同。
3. **删除语义的判据**：`bounded`（state 非 none）意味着宿主不再是唯一副本，
   此时回落 local 会造出第二份真相 —— 红线在 `execution.manager` 里执行，
   判据从这里出。

本模块不 import agentscope / fastapi：状态流转要能在无框架环境里单测。
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from devops_agent.workspace import store
from devops_agent.workspace.models import Workspace, WorkspaceSandbox, now_iso

# 沙箱内的仓库根。为什么不直接用 /workspace：框架在那底下建 data/ skills/
# sessions/，而 `git clone` 要求目标目录为空；放子目录还顺带把这些系统目录
# 排除在 git 之外（SPEC-0026 §8.1）。
REPO_PATH = "/workspace/repo"

# 本地来源（原地引用 / 工作树）的文件只存在于宿主：远端沙箱看不到它们，
# 改动也不会自动回传。因此这两类工作区固定走本机执行面；只有 Git 克隆
# 才跟随部署的沙箱 / Docker 模式。这样同一进程里可以同时存在「沙箱工作区」
# 与「本地目录工作区」，不需要为本地目录单独起一个进程。
LOCAL_SOURCES = ("local", "worktree")


def execution_mode(source: str, global_mode: str) -> str:
    """按仓库来源决定该工作区的执行面。

    本地来源永远 local；Git 来源跟随部署的全局模式（local/docker/auto/opensandbox）。
    `auto` 保留原样，由 `SandboxManager` 探测后决定实际后端。
    """
    return "local" if source in LOCAL_SOURCES else global_mode


# 会话工作树的父目录：框架自己的 sessions/ 也在这个前缀下，但我们的目录名带
# `wt-` 前缀，不会与它写入的上下文文件同名。
SESSION_WORKTREE_ROOT = "/workspace/sessions"

STATE_NONE = "none"
STATE_PROVISIONING = "provisioning"
STATE_READY = "ready"
STATE_PAUSED = "paused"
STATE_LOST = "lost"
STATE_DELETING = "deleting"

STATES = (STATE_NONE, STATE_PROVISIONING, STATE_READY, STATE_PAUSED, STATE_LOST, STATE_DELETING)

# 关闭 / 回收后仍算「这台沙箱还在」的状态：只有 ready / paused 能被 attach。
ATTACHABLE = (STATE_READY, STATE_PAUSED)


def legacy_bind_key(root_path: str) -> str:
    """旧公式：`devops-agent-<sha256(realpath)[:16]>`。

    保留它是为了「老沙箱还能被找回来一次」：老记录的 `bind_key` 为空时，
    先按这个键 attach，命中就把旧值写回；未命中才用新键新建（旧实例留给平台 TTL）。
    """
    resolved = str(Path(root_path).expanduser().resolve())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()
    return f"devops-agent-{digest[:16]}"


def bind_key_for(workspace: Workspace) -> str:
    """新工作区的复用键：`ws_` + 12 位 base32（与工作区 id 同形）。

    OpenSandbox 把它写进沙箱 metadata（值只做字符串比对），长度与字符集都满足；
    这条由 `test_bind_key_shape` 钉住，不靠「看着没问题」。
    """
    return workspace.id or legacy_bind_key(workspace.root_path)


def ensure_row(
    conn: Any,
    workspace: Workspace,
    *,
    image: str = "",
    prefer_legacy: bool = False,
) -> WorkspaceSandbox:
    """读绑定行；没有就惰性插一条 `state=none`。

    `prefer_legacy` 只在「老记录升级」这一条路径上为真：先按旧哈希键试一次
    attach，命中即把旧值写回并强制重播 seed（老沙箱里本来就没代码）。
    """
    existing = store.get_sandbox(conn, workspace.id)
    if existing is not None:
        if not existing.bind_key:
            key = legacy_bind_key(workspace.root_path) if prefer_legacy else bind_key_for(workspace)
            return store.update_sandbox(
                conn,
                workspace.id,
                bind_key=key,
                seed_digest="",
                updated_at=now_iso(),
            )
        return existing
    sandbox = WorkspaceSandbox(
        workspace_id=workspace.id,
        bind_key=bind_key_for(workspace),
        state=STATE_NONE,
        image=image,
        updated_at=now_iso(),
    )
    store.insert_sandbox(conn, sandbox)
    return sandbox


def record_state(
    conn: Any,
    workspace_id: str,
    state: str,
    *,
    error_code: str = "",
    sandbox_id: str | None = None,
    image: str = "",
    epoch: int | None = None,
    seed_digest: str | None = None,
) -> WorkspaceSandbox:
    """写一次状态转移；未显式给出的字段保持原值（不做「全量覆盖」）。"""
    fields: dict[str, Any] = {"state": state, "updated_at": now_iso()}
    if error_code:
        fields["error_code"] = error_code
    elif state in (STATE_READY, STATE_PAUSED):
        # 成功路径清空原因码，否则界面会一直挂着上一次的失败原因
        fields["error_code"] = ""
    if sandbox_id is not None:
        fields["sandbox_id"] = sandbox_id
    if image:
        fields["image"] = image
    if epoch is not None:
        fields["epoch"] = int(epoch)
    if seed_digest is not None:
        fields["seed_digest"] = seed_digest
    if state == STATE_READY:
        fields["seeded_at"] = now_iso()
    return store.update_sandbox(conn, workspace_id, **fields)


def set_error(conn: Any, workspace_id: str, error_code: str) -> WorkspaceSandbox:
    """只改原因码，不动状态与 `seeded_at`。

    用于「宿主脏」这类不触发重播、但会随宿主状态变化的标记。
    """
    return store.update_sandbox(conn, workspace_id, error_code=error_code, updated_at=now_iso())


def claim(conn: Any, workspace_id: str, *, owner: str, ttl_seconds: float) -> bool:
    """抢收敛租约；跨进程互斥，进程崩溃后靠 `lease_until` 自动过期。"""
    now = datetime.now(UTC)
    until = (now + timedelta(seconds=max(float(ttl_seconds), 1.0))).isoformat(timespec="seconds")
    return store.claim_sandbox(
        conn,
        workspace_id,
        owner=owner,
        until=until,
        now=now.isoformat(timespec="seconds"),
    )


def release(conn: Any, workspace_id: str, *, owner: str) -> None:
    """释放自己持有的租约；别人的锁不会被误放。"""
    store.release_sandbox(conn, workspace_id, owner=owner, now=now_iso())


def clear_error(conn: Any, workspace_id: str) -> WorkspaceSandbox:
    """只清原因码，不动状态与 `seeded_at`。"""
    return set_error(conn, workspace_id, "")


def mark_lost(conn: Any, workspace_id: str, *, reason: str = "") -> WorkspaceSandbox:
    """平台回收 / 换镜像：`epoch+1` 并清空 seed 指纹，下次必须重播。"""
    current = store.get_sandbox(conn, workspace_id)
    epoch = (current.epoch if current is not None else 0) + 1
    row = record_state(
        conn,
        workspace_id,
        STATE_LOST,
        error_code=reason or "sandbox_lost",
        sandbox_id="",
        epoch=epoch,
        seed_digest="",
    )
    # 旧沙箱里的工作树随实例一起消失；不清理登记会让上限统计永远偏高。
    store.mark_worktrees_removed(conn, workspace_id)
    return row


def mark_seeded(
    conn: Any,
    workspace_id: str,
    *,
    digest: str,
    sandbox_id: str = "",
    epoch: int | None = None,
) -> WorkspaceSandbox:
    """seed 成功：只写指纹，**不动状态机**。

    为什么不复用 `record_state(READY)`：seed 是收敛过程里的一步，此时状态该由
    收敛末尾统一记账；这里顺手把 `provisioning` 推到 `ready` 会让「seed 成功
    但建工作树失败」的半成品看起来完全正常。指纹不落库的后果更直接 ——
    每轮都重播 seed，`_clone` 的 `rm -rf` 会把沙箱里的改动抹掉。
    """
    fields: dict[str, Any] = {
        "seed_digest": digest,
        "seeded_at": now_iso(),
        "error_code": "",
        "updated_at": now_iso(),
    }
    if sandbox_id:
        fields["sandbox_id"] = sandbox_id
    if epoch is not None:
        fields["epoch"] = int(epoch)
    return store.update_sandbox(conn, workspace_id, **fields)


def mark_deleting(conn: Any, workspace_id: str, *, reason: str = "") -> WorkspaceSandbox:
    """销毁请求已发出但平台未确认：唯一允许后台重试的中间态。"""
    return record_state(
        conn, workspace_id, STATE_DELETING, error_code=reason or "sandbox_destroying"
    )


def touch_sync(conn: Any, workspace_id: str) -> WorkspaceSandbox:
    """记一次 patch 回灌时间（`last_sync_at` 直接给前端展示）。"""
    return store.update_sandbox(conn, workspace_id, last_sync_at=now_iso())


def repo_path_of(sandbox: WorkspaceSandbox | None) -> str:
    """沙箱内的仓库根；未绑定时空串（提示词据此走宿主路径）。"""
    return REPO_PATH if sandbox is not None and sandbox.bounded else ""


def worktree_name(session_id: str) -> str:
    """会话工作树的目录名：`wt-` + 会话 id 的短哈希。

    不用「截前 4 位」：同一工作区的会话 id 前缀分布不均匀，20 条里撞一次
    就会让两棵工作树互相覆盖。取哈希前 8 位，碰撞概率可以忽略。
    """
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
    return f"wt-{digest[:8]}"


def worktree_path(session_id: str) -> str:
    """沙箱内该会话的工作树路径（也是 `tool_workdir`）。"""
    return f"{SESSION_WORKTREE_ROOT}/{worktree_name(session_id)}"


def branch_name(workspace_id: str, session_id: str) -> str:
    """沙箱内该会话的分支名；与工作树同名，便于人眼对照。"""
    return f"agent/{workspace_id}-{worktree_name(session_id)[3:]}"


def summary(workspace: Workspace, sandbox: WorkspaceSandbox | None) -> dict[str, object]:
    """详情接口的 `sandbox` 块；未绑定（local/docker）时给 `state=none` 的空壳。

    前端拿它决定「显不显示执行沙箱卡片」，所以字段必须齐全而不是 None：
    `none` 的人话是「首次对话时创建」，与「这个部署没有沙箱」是两件事，
    前者要显示卡片、后者不该显示 —— 由 `bound` 区分。
    """
    if sandbox is None:
        return {
            "state": STATE_NONE,
            "bound": False,
            "sandbox_id": "",
            "image": "",
            "epoch": 0,
            "bind_key": "",
            "repo_path": "",
            "seeded_at": None,
            "last_sync_at": None,
            "error_code": "",
        }
    return {
        "state": sandbox.state,
        "bound": sandbox.bounded,
        "sandbox_id": sandbox.sandbox_id,
        "image": sandbox.image,
        "epoch": sandbox.epoch,
        "bind_key": sandbox.bind_key,
        "repo_path": repo_path_of(sandbox),
        "seeded_at": sandbox.seeded_at,
        "last_sync_at": sandbox.last_sync_at,
        "error_code": sandbox.error_code,
    }


def counts(conn: Any) -> dict[str, object]:
    """`/health.sandbox` 的计数：绑定数 / 丢失数 / 是否有待确认销毁的孤儿。

    `orphan_risk` 是布尔而不是计数：它要回答的是「有没有可能还在计费的实例
    没被确认销毁」，一个 true 就够报警，几个并不改变处置。
    """
    from devops_agent.workspace.sandbox_seed import (  # noqa: PLC0415 - 避免包初始化环
        HOST_DIRTY,
        SEED_BEHIND,
    )

    payload = _tally(
        store.list_sandboxes(conn),
        store.count_orphans(conn),
        behind=SEED_BEHIND,
        dirty=HOST_DIRTY,
    )
    payload["leased_workspaces"] = store.count_leased(conn, now=now_iso())
    payload["worktrees_active"] = store.count_active_worktrees(conn)
    return payload


def _tally(
    rows: list[WorkspaceSandbox],
    open_orphans: int,
    *,
    behind: str,
    dirty: str,
) -> dict[str, object]:
    """逐行计数；循环而不是五个 `sum`，既省一遍遍历也压住分支复杂度。"""
    tally: dict[str, Any] = {
        "bound_workspaces": 0,
        "lost_workspaces": 0,
        "behind_workspaces": 0,
        "dirty_workspaces": 0,
        "orphan_risk": open_orphans > 0,
        "open_orphans": open_orphans,
    }
    for row in rows:
        tally["bound_workspaces"] += int(row.bounded)
        tally["lost_workspaces"] += int(row.state == STATE_LOST)
        tally["behind_workspaces"] += int(row.error_code == behind)
        tally["dirty_workspaces"] += int(row.error_code == dirty)
        # 绑定行之外的独立记录也要计入：删除工作区会级联删掉绑定行，
        # 只数 `deleting` 会把「已删工作区但沙箱没确认销毁」漏掉。
        if row.state == STATE_DELETING:
            tally["orphan_risk"] = True
    return tally


def health(enabled: bool, mode: str) -> dict[str, object]:
    """绑定自述（`/health.sandbox.binding`）：开关、计数与配置不一致标记。

    `config_inconsistent` 只标记不阻塞：回滚时人正需要「binding=false + 仍是
    opensandbox」这个组合能跑起来把开关关掉，拦在启动期会让人只能去改文件。
    但探针必须看得见 —— 否则 E-1 的「空沙箱」会静默复发。
    """
    payload: dict[str, object] = {
        "enabled": enabled,
        "config_inconsistent": mode == "opensandbox" and not enabled,
        "bound_workspaces": 0,
        "lost_workspaces": 0,
        "behind_workspaces": 0,
        "dirty_workspaces": 0,
        "leased_workspaces": 0,
        "worktrees_active": 0,
        "orphan_risk": False,
        "open_orphans": 0,
    }
    try:
        with store.connect() as conn:
            payload.update(counts(conn))
    except Exception:  # noqa: BLE001 - 表还没建 / 库不可读时按 0 报
        pass
    return payload


__all__ = [
    "ATTACHABLE",
    "LOCAL_SOURCES",
    "REPO_PATH",
    "SESSION_WORKTREE_ROOT",
    "STATES",
    "STATE_DELETING",
    "STATE_LOST",
    "STATE_NONE",
    "STATE_PAUSED",
    "STATE_PROVISIONING",
    "STATE_READY",
    "bind_key_for",
    "branch_name",
    "claim",
    "clear_error",
    "counts",
    "ensure_row",
    "execution_mode",
    "health",
    "legacy_bind_key",
    "mark_deleting",
    "mark_lost",
    "mark_seeded",
    "record_state",
    "release",
    "repo_path_of",
    "set_error",
    "summary",
    "touch_sync",
    "worktree_name",
    "worktree_path",
]
