"""工作区执行面编排：绑定 → 建沙箱 → seed → 会话工作树 → 回灌（SPEC-0026）。

分层：`execution` 不认识工作区，`workspace` 不认识 agentscope。桥只能架在适配层，
也就是这里 —— 它拿到 `app.state.sandbox_manager`（duck-typed）与工作区服务，
把「哪台沙箱 / 哪棵树 / 要不要重播」翻译成执行面参数。

三条必须在同一处收口的顺序：

1. **先 initialize 再回读 `sandbox_id`**：`initialize()` 之前 property 恒为 None，
   任何「上次记的 ready 所以现在一定 ready」的短路都会在平台已回收时骗过自己。
2. **seed 在 worktree 之前**：仓库不存在时 `git worktree add` 无从谈起。
3. **删除要先把改动取回来**：`sync_out` 失败就不许销毁（`sandbox_sync_conflict`），
   否则沙箱里那轮改动连 patch 都不留。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any

from devops_agent.config import env_str, load_sandbox, load_workspace
from devops_agent.ports import AppStatus, container_of
from devops_agent.workspace import (
    errors,
    git,
    sandbox,
    sandbox_lifecycle,
    sandbox_seed,
    sandbox_sync,
    sandbox_transfer,
    store,
)
from devops_agent.workspace.models import (
    Repository,
    Workspace,
    WorkspaceRef,
    WorkspaceSandbox,
    WorkspaceWorktree,
    now_iso,
)
from devops_agent.workspace.service import WorkspaceService

logger = logging.getLogger(__name__)

# 每工作区一把锁：进程内并发会话同时首轮时，只允许一个去 seed
_LOCKS: dict[str, asyncio.Lock] = {}

# 跨进程租约：模块级 owner 让同一进程内所有请求共享身份；`uuid` 后缀避免
# 多进程同 pid（容器里常见）互相认成自己。租约时长覆盖一次 seed 的最坏耗时。
_LEASE_OWNER = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
_LEASE_WAIT_S = 5.0
_LEASE_POLL_S = 0.5

# 孤儿收敛的节流：它是后台语义，不该每轮请求都扫一遍表
_REAP_EVERY_S = 600.0
_last_reap = 0.0

# 缓存里的 opensandbox 句柄不会自己失效：平台按 TTL 回收后，进程仍可能把它
# 当成 ready 复用。复用前做一次轻量探测；同一 (工作区, sandbox_id) 30 秒内只探一次。
_PROBE_TTL_S = 30.0
_PROBED: dict[tuple[str, str], float] = {}


def _lock(workspace_id: str) -> asyncio.Lock:
    return _LOCKS.setdefault(workspace_id, asyncio.Lock())


async def _claim(service: WorkspaceService, workspace_id: str) -> bool:
    """尝试拿跨进程租约；拿不到短暂轮询，仍失败就交给调用方报 503。

    租约覆盖 ensure + seed + worktree 的整段时间；进程崩溃时靠 `lease_until`
    过期，不依赖 finally 一定跑到。
    """
    ttl = float(load_workspace().seed_timeout_sec) + 120.0
    deadline = time.monotonic() + _LEASE_WAIT_S
    while True:
        with store.connect(service.db_path) as conn:
            if sandbox.claim(conn, workspace_id, owner=_LEASE_OWNER, ttl_seconds=ttl):
                return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(_LEASE_POLL_S)


def _release(service: WorkspaceService, workspace_id: str) -> None:
    with store.connect(service.db_path) as conn:
        sandbox.release(conn, workspace_id, owner=_LEASE_OWNER)


async def _probe_alive(workspace_id: str, target: Any) -> bool:
    """沙箱是否还能执行命令；非 opensandbox 或没有 backend 时按存活处理。"""
    if getattr(target, "mode", "") != "opensandbox":
        return True
    backend = getattr(target, "backend", None)
    if backend is None:
        return True
    key = (workspace_id, str(getattr(target, "sandbox_id", "")))
    now = time.monotonic()
    if now - _PROBED.get(key, 0.0) < _PROBE_TTL_S:
        return True
    try:
        await asyncio.wait_for(
            sandbox_transfer.run(backend, ["/bin/sh", "-c", "true"]),
            timeout=10,
        )
    except Exception:  # noqa: BLE001 - 任何失败都按失联处理
        _PROBED.pop(key, None)
        logger.warning("沙箱探活失败 workspace=%s sandbox=%s", workspace_id, key[1], exc_info=True)
        return False
    _PROBED[key] = now
    return True


def manager_of(request: Any) -> Any | None:
    return container_of(request).resolve(AppStatus).sandbox_manager


def _service(request: Any) -> WorkspaceService:
    """取工作区服务；延迟导入，避免与 `bindings` 互相 import（它要用 `prepare`）。"""
    from devops_agent.workspace.adapters.bindings import workspace_service_of  # noqa: PLC0415

    return workspace_service_of(request)


def binding_active(service: WorkspaceService, manager: Any | None) -> bool:
    """是否走「一工作区一沙箱」：功能开关 + 请求模式可能是远端。

    只看 `policy.mode` 不看实际生效模式：`auto` 在探测前不知道会落到哪，
    但绑定行必须先读出来才能把 `bind_key` 带进 `ensure()`。实际是不是沙箱，
    由 `target.mode` 二次确认。
    """
    policy = getattr(service, "policy", None)
    if policy is None or not getattr(policy, "sandbox_binding", False):
        return False
    mode = getattr(getattr(manager, "policy", None), "mode", "local")
    return mode in ("opensandbox", "auto")


def _image() -> str:
    return load_sandbox().opensandbox.image


def _per_session_worktree() -> bool:
    return bool(load_sandbox().opensandbox.per_session_worktree)


def workspace_of(service: WorkspaceService, workspace_id: str) -> Workspace:
    with store.connect(service.db_path) as conn:
        workspace = store.get_workspace(conn, workspace_id)
    if workspace is None:
        raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
    return workspace


def repository_of(service: WorkspaceService, workspace_id: str) -> Repository | None:
    with store.connect(service.db_path) as conn:
        return store.get_repository(conn, workspace_id)


def execution_mode_for(service: WorkspaceService, workspace_id: str, global_mode: str) -> str:
    """该工作区实际该走哪种执行面：本地来源固定 local，Git 来源跟随部署模式。"""
    repository = repository_of(service, workspace_id)
    return sandbox.execution_mode(repository.source if repository else "", global_mode)


def binding_of(service: WorkspaceService, workspace: Workspace) -> WorkspaceSandbox:
    """读绑定行；没有就惰性插一条 `state=none`（首次真正要跑时才建沙箱）。"""
    with store.connect(service.db_path) as conn:
        return sandbox.ensure_row(conn, workspace, image=_image())


def ref_of(service: WorkspaceService, workspace: Workspace) -> WorkspaceRef:
    """把登记行拼成运行期投影（含沙箱状态，供提示词使用）。

    本地来源不投影沙箱字段：即使库里还留着上一次远端模式的绑定行，提示词也
    不能声称「代码在 /workspace/repo」—— 那会让模型去一个不存在的路径找文件。
    """
    with store.connect(service.db_path) as conn:
        repository = store.get_repository(conn, workspace.id)
        row = store.get_sandbox(conn, workspace.id)
    local = repository is not None and repository.source in sandbox.LOCAL_SOURCES
    return WorkspaceRef(
        id=workspace.id,
        root_path=workspace.root_path,
        name=workspace.name,
        source=repository.source if repository is not None else "",
        remote_url=repository.remote_url if repository is not None else "",
        branch=repository.branch if repository is not None else "",
        **_sandbox_fields(local, row),
    )


def _sandbox_fields(local: bool, row: WorkspaceSandbox | None) -> dict[str, str]:
    """投影的沙箱字段；本地来源或未绑定时全部给空串（提示词据此走宿主路径）。"""
    if local or row is None:
        return {"sandbox_state": "", "sandbox_id": "", "repo_path": "", "sandbox_error": ""}
    return {
        "sandbox_state": row.state,
        "sandbox_id": row.sandbox_id,
        "repo_path": sandbox.repo_path_of(row),
        "sandbox_error": row.error_code,
    }


async def prepare(request: Any, workspace: Any, session_id: str = "") -> Any | None:
    """把工作区换成可执行的执行面；远端模式下顺带完成 seed 与会话工作树。

    执行面按**工作区来源**决定：本地目录 / 工作树固定走本机（沙箱看不到宿主
    文件，回灌也没有意义）；Git 克隆才跟随部署的沙箱模式。这样同一进程里
    「沙箱工作区」与「本地目录工作区」可以并存。
    """
    manager = manager_of(request)
    if manager is None or workspace is None:
        return None
    service = _service(request)
    root = Path(workspace.root_path)
    if not root.is_dir():
        from devops_agent.contract import workspace_http  # noqa: PLC0415 - 避免环依赖

        raise workspace_http(errors.ROOT_MISSING)
    workspace_id = _workspace_id(service, workspace, root)
    global_mode = getattr(getattr(manager, "policy", None), "mode", "local")
    if execution_mode_for(service, workspace_id, global_mode) == "local":
        # 部署侧注入的自定义 manager 可能还没有 ensure_local（duck typing 兼容）；
        # 有就强制本机，没有则退回它自己的 ensure，不在这里制造 AttributeError。
        ensure_local = getattr(manager, "ensure_local", None)
        if callable(ensure_local):
            return await ensure_local(root)
        return await manager.ensure(root)
    if not binding_active(service, manager):
        return await manager.ensure(root)

    entry = _entry(service, workspace if isinstance(workspace, Workspace) else None, root)
    cwd = _tool_workdir(service, entry, session_id)
    if not await _claim(service, entry.workspace_id):
        raise errors.WorkspaceError(
            errors.SANDBOX_PROVISIONING,
            "沙箱正在由另一个进程准备，请稍后重试",
        )
    try:
        return await _provision(service, manager, entry, root, workspace, cwd, session_id)
    finally:
        _release(service, entry.workspace_id)


async def _provision(
    service: WorkspaceService,
    manager: Any,
    entry: WorkspaceSandbox,
    root: Path,
    workspace: Any,
    cwd: str,
    session_id: str,
) -> Any:
    """在已持有租约的前提下完成 ensure → 探活 → 收敛。"""
    target = await manager.ensure(
        root,
        bind_key=entry.bind_key,
        tool_workdir=cwd,
        sandbox_state=entry.state,
        binding=True,
    )
    if getattr(target, "mode", "") != "opensandbox":
        return target
    target, entry = await _recover_if_dead(service, manager, entry, root, workspace, cwd, target)
    if getattr(target, "mode", "") != "opensandbox":
        return target
    async with _lock(entry.workspace_id):
        await _converge(service, entry, target, session_id)
    return target


async def _recover_if_dead(
    service: WorkspaceService,
    manager: Any,
    entry: WorkspaceSandbox,
    root: Path,
    workspace: Any,
    cwd: str,
    target: Any,
) -> tuple[Any, WorkspaceSandbox]:
    """探活失败就记 lost、清缓存并按同一 bind_key 重建；返回 (target, entry)。

    平台按 TTL 回收后进程内仍可能留着旧句柄；`sandbox_id` 没变时 `_converge`
    的 id 对比检测不到，必须在复用前主动探一次。
    """
    if await _probe_alive(entry.workspace_id, target):
        return target, entry
    with store.connect(service.db_path) as conn:
        sandbox.mark_lost(conn, entry.workspace_id, reason="sandbox_probe_failed")
    await manager.close(root)
    entry = _entry(service, workspace if isinstance(workspace, Workspace) else None, root)
    rebuilt = await manager.ensure(
        root,
        bind_key=entry.bind_key,
        tool_workdir=cwd,
        sandbox_state=sandbox.STATE_LOST,
        binding=True,
    )
    return rebuilt, entry


def _workspace_id(service: WorkspaceService, workspace: Any, root: Path) -> str:
    """取工作区 id：调用方可能给 `Workspace` 或运行期 `WorkspaceRef`。"""
    found = str(getattr(workspace, "id", "") or "")
    if found:
        return found
    with store.connect(service.db_path) as conn:
        active = store.find_active_by_root(conn, str(root))
    if active is None:
        raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
    return active.id


def _entry(service: WorkspaceService, workspace: Workspace | None, root: Path) -> WorkspaceSandbox:
    """绑定行；`workspace` 为空（调用方只给了 ref）时按 root 反查id。"""
    if workspace is not None:
        return binding_of(service, workspace)
    with store.connect(service.db_path) as conn:
        found = store.find_active_by_root(conn, str(root))
        if found is None:
            raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
        return sandbox.ensure_row(conn, found, image=_image())


def _tool_workdir(service: WorkspaceService, entry: WorkspaceSandbox, session_id: str) -> str:
    """会话工作树路径；没有会话 id 或未开启每会话树时是仓库根。

    非 git 工作区没有 worktree 可言：seed 过去的是快照，只能直接在 `/workspace/repo`
    里改（`history=false`，不产出 patch）。
    """
    if not session_id or not _per_session_worktree():
        return sandbox.REPO_PATH
    repository = repository_of(service, entry.workspace_id)
    if repository is None or not repository.detected_git:
        return sandbox.REPO_PATH
    return sandbox.worktree_path(session_id)


async def _converge(
    service: WorkspaceService,
    entry: WorkspaceSandbox,
    target: Any,
    session_id: str,
) -> None:
    """把「沙箱的真实状态」写回库，并按需 seed / 建工作树。"""
    row = _refresh(service, entry.workspace_id)
    if row.sandbox_id and row.sandbox_id != target.sandbox_id:
        # 平台换了实例（回收后重建 / 换镜像）：旧 seed 随旧沙箱消失
        row = _write(service, sandbox.mark_lost, entry.workspace_id, reason="sandbox_replaced")
    # `_needs_seed` / `is_dirty` 内部跑 git；直接调用会阻塞事件循环，把 SSE 心跳
    # 和其它会话一起拖住。判定整体放进线程，读的是独立连接。
    needs, dirty = await asyncio.to_thread(_seed_decision, service, entry.workspace_id, row)
    if needs:
        row = await _seed(service, entry.workspace_id, target, row)
    else:
        row = _sync_dirty_marker(service, entry.workspace_id, row, dirty)
    # `record_state(READY)` 默认清空原因码；「落后宿主」「宿主脏」是收敛成功后
    # 仍需保留的事实，否则下一次收敛会把它抹掉，界面又变成一切正常。
    preserved = (
        row.error_code
        if row.error_code in (sandbox_seed.SEED_BEHIND, sandbox_seed.HOST_DIRTY)
        else ""
    )
    _write(
        service,
        sandbox.record_state,
        entry.workspace_id,
        sandbox.STATE_READY,
        image=_image(),
        epoch=row.epoch,
        sandbox_id=target.sandbox_id,
        error_code=preserved,
    )
    if session_id:
        await _ensure_worktree(service, entry.workspace_id, target, session_id)
    _maybe_reap(service)


def _seed_decision(
    service: WorkspaceService, workspace_id: str, row: WorkspaceSandbox
) -> tuple[bool, bool]:
    """返回 `(是否需要 seed, 宿主是否脏)`；两个 git 调用都在同一个线程里跑。"""
    if _needs_seed(service, workspace_id, row):
        return True, False
    workspace = workspace_of(service, workspace_id)
    return False, sandbox_seed.is_dirty(Path(workspace.root_path))


def _sync_dirty_marker(
    service: WorkspaceService,
    workspace_id: str,
    row: WorkspaceSandbox,
    dirty: bool,
) -> WorkspaceSandbox:
    """不重播时同步「宿主脏」标记；`sandbox_seed_behind` 优先级更高，保持不动。"""
    if row.error_code == sandbox_seed.SEED_BEHIND:
        return row
    if dirty and row.error_code != sandbox_seed.HOST_DIRTY:
        return _write(service, sandbox.set_error, workspace_id, sandbox_seed.HOST_DIRTY)
    if not dirty and row.error_code == sandbox_seed.HOST_DIRTY:
        return _write(service, sandbox.clear_error, workspace_id)
    return row


def _needs_seed(service: WorkspaceService, workspace_id: str, row: WorkspaceSandbox) -> bool:
    """要不要重播 seed —— 判据是宿主指纹，不是「有没有指纹」。

    四种情况分开处置（合在一起就会退化成每轮重推或永不更新）：

    * 没指纹：首次建沙箱 / 平台回收后（`mark_lost` 已清空）→ 必须播。
    * 空仓哨兵：宿主还没有第一个提交 → 等它有了再播，别每轮 `git init`。
    * 浅克隆哨兵：沙箱里是快照合成提交，增量不可比 → 不重播（重播会抹掉改动）。
    * 非 git：快照没有增量语义，播过一次就够，否则每轮重推整棵树。
    * git：宿主 `HEAD` 变了就按 `ff-only` 追一次 —— 这正是「不静默 reset」的
      落点：追不上就留着沙箱现状，等 patch 回灌。未提交改动不进指纹，由
      `HOST_DIRTY` 标记说明沙箱只包含已提交内容。
    """
    if not row.seed_digest:
        return True
    workspace = workspace_of(service, workspace_id)
    root = Path(workspace.root_path)
    if row.seed_digest == sandbox_seed.SHALLOW:
        return False
    if row.seed_digest == sandbox_seed.NO_COMMITS:
        return sandbox_seed.has_commits(root)
    repository = repository_of(service, workspace_id)
    if repository is None or not repository.detected_git:
        return False
    return sandbox_seed.digest_of(root) != row.seed_digest


async def _seed(
    service: WorkspaceService, workspace_id: str, target: Any, row: WorkspaceSandbox
) -> WorkspaceSandbox:
    """把宿主代码推成沙箱仓库；失败写 `error_code` 并按错误码拒绝本轮。"""
    started = time.perf_counter()
    workspace = workspace_of(service, workspace_id)
    root = Path(workspace.root_path)
    repository = repository_of(service, workspace_id)
    policy = load_workspace()
    backend = target.backend
    # 先记 provisioning：seed 可能要几十秒，这段时间界面该显示「准备中」而不是
    # 「ready 但没代码」。状态由这一处统一记账，末尾再推回 ready。
    _write(service, sandbox.record_state, workspace_id, sandbox.STATE_PROVISIONING)
    try:
        digest, history, advanced = await asyncio.wait_for(
            _seed_once(backend, root, repository, policy),
            timeout=policy.seed_timeout_sec,
        )
    except TimeoutError as exc:
        _write(
            service,
            sandbox.record_state,
            workspace_id,
            sandbox.STATE_LOST,
            error_code="sandbox_seed_timeout",
            seed_digest="",
        )
        raise errors.WorkspaceError("sandbox_seed_timeout", "seed 超时，沙箱已标记可重建") from exc
    except sandbox_seed.SeedError as exc:
        # 沙箱本身是好的，只是代码没进去：状态记 `ready` + 原因码，让界面能同时
        # 显示「实例在」和「seed 失败」，并在下一次对话按空指纹自动重试。
        _write(
            service,
            sandbox.record_state,
            workspace_id,
            sandbox.STATE_READY,
            error_code=exc.code,
        )
        raise errors.WorkspaceError(exc.code, exc.message, **exc.extra) from exc
    if not history:
        logger.info("工作区 %s 只有单向 seed（空仓或非 git）：不产出 patch 回灌", workspace_id)
    # 指纹必须落库：否则下一轮又判定「还没 seed」，`_clone` 的 rm -rf 会清掉
    # 沙箱里的改动 —— 这是本轮最贵的一个 bug，用 mark_seeded 钉住。
    seeded = _write(
        service,
        sandbox.mark_seeded,
        workspace_id,
        digest=digest,
        sandbox_id=target.sandbox_id,
        epoch=row.epoch,
    )
    logger.info(
        "seed 完成 workspace=%s ms=%d advanced=%s",
        workspace_id,
        int((time.perf_counter() - started) * 1000),
        advanced,
    )
    if not advanced:
        # 宿主有新提交但 ff-only 没追上：沙箱仍是旧基线。写原因码而不是假装成功。
        logger.warning("工作区 %s 的沙箱未追上宿主新提交（保留未回灌改动）", workspace_id)
        return _write(
            service,
            sandbox.record_state,
            workspace_id,
            sandbox.STATE_READY,
            error_code=sandbox_seed.SEED_BEHIND,
        )
    if await asyncio.to_thread(sandbox_seed.is_dirty, root):
        # bundle 只带 refs：宿主未提交改动没进沙箱。这不是失败，但必须让界面和
        # 模型知道「沙箱里的代码不是宿主当前工作树」。
        logger.info("工作区 %s 宿主有未提交改动：沙箱只包含已提交内容", workspace_id)
        return _write(
            service,
            sandbox.record_state,
            workspace_id,
            sandbox.STATE_READY,
            error_code=sandbox_seed.HOST_DIRTY,
        )
    return seeded


async def _seed_once(
    backend: Any, root: Path, repository: Repository | None, policy: Any
) -> tuple[str, bool, bool]:
    check_git = bool(load_sandbox().opensandbox.require_git)
    is_git = (repository is not None and repository.detected_git) or await asyncio.to_thread(
        sandbox_seed.is_git_repo, root
    )
    if is_git:
        if await asyncio.to_thread(sandbox_seed.is_shallow, root):
            # 浅仓无法用 bundle 复原祖先提交；改成快照 + 沙箱内合成提交，
            # 保留 worktree / patch 能力，但沙箱里没有宿主的真实历史。
            logger.warning("工作区 %s 是浅克隆，seed 使用快照合成提交", root)
            return await sandbox_seed.seed_shallow(
                backend,
                root,
                repo_path=sandbox.REPO_PATH,
                patterns=list(policy.seed_exclude),
                max_bytes=policy.seed_max_bytes,
                timeout=float(policy.seed_timeout_sec),
                check_git=check_git,
            )
        return await sandbox_seed.seed_git(
            backend,
            root,
            repo_path=sandbox.REPO_PATH,
            patterns=list(policy.seed_exclude),
            max_bytes=policy.seed_max_bytes,
            timeout=float(policy.seed_timeout_sec),
            strategy=policy.seed_strategy,
            check_git=check_git,
        )
    return await sandbox_seed.seed_snapshot(
        backend,
        root,
        repo_path=sandbox.REPO_PATH,
        patterns=list(policy.seed_exclude),
        max_bytes=policy.seed_max_bytes,
        timeout=float(policy.seed_timeout_sec),
    )


async def _ensure_worktree(
    service: WorkspaceService, workspace_id: str, target: Any, session_id: str
) -> None:
    """确保会话工作树存在，并在登记表里记录基线；超上限时只回收空闲树。"""
    repository = repository_of(service, workspace_id)
    if repository is None or not repository.detected_git:
        return
    path = sandbox.worktree_path(session_id)
    branch = sandbox.branch_name(workspace_id, session_id)
    with store.connect(service.db_path) as conn:
        recorded = store.get_worktree(conn, session_id)
    reusable = (
        recorded is not None
        and recorded.workspace_id == workspace_id
        and recorded.removed_at is None
    )
    if reusable:
        await sandbox_seed.ensure_worktree(
            target.backend, sandbox.REPO_PATH, path=path, branch=branch
        )
        with store.connect(service.db_path) as conn:
            store.touch_worktree(conn, session_id)
        return

    await _make_room(service, workspace_id, target, keep_path=path)
    await sandbox_seed.ensure_worktree(target.backend, sandbox.REPO_PATH, path=path, branch=branch)
    base = await sandbox_seed.repo_head(target.backend, sandbox.REPO_PATH)
    now = now_iso()
    with store.connect(service.db_path) as conn:
        store.upsert_worktree(
            conn,
            WorkspaceWorktree(
                session_id=session_id,
                workspace_id=workspace_id,
                path=path,
                branch=branch,
                base_commit=base,
                created_at=now,
                last_used_at=now,
            ),
        )


async def _make_room(
    service: WorkspaceService, workspace_id: str, target: Any, *, keep_path: str
) -> None:
    """上限内直接放行；满了只回收「干净且无新提交」的最久未用树。

    有改动的树一律不回收：它可能还没回灌成 patch。全部有改动时拒绝新会话，
    用户可以先归档/同步旧会话。
    """
    limit = int(load_sandbox().opensandbox.max_session_worktrees)
    with store.connect(service.db_path) as conn:
        rows = store.list_worktrees(conn, workspace_id)
    if len(rows) < limit:
        return
    for row in rows:
        if row.path == keep_path:
            continue
        if await sandbox_seed.worktree_is_idle(
            target.backend, path=row.path, base_commit=row.base_commit
        ):
            await sandbox_seed.remove_worktree(
                target.backend,
                repo_path=sandbox.REPO_PATH,
                path=row.path,
                branch=row.branch,
            )
            with store.connect(service.db_path) as conn:
                store.mark_worktree_removed(conn, row.session_id)
            return
    raise errors.WorkspaceError(
        errors.SANDBOX_WORKTREE_LIMIT,
        f"会话工作树已达上限 {limit}；先归档或同步旧会话",
        limit=limit,
    )


def _refresh(service: WorkspaceService, workspace_id: str) -> WorkspaceSandbox:
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace_id)
    if row is None:
        raise errors.WorkspaceError(errors.NOT_FOUND, "工作区绑定不存在")
    return row


def _write(
    service: WorkspaceService, fn: Any, workspace_id: str, *args: Any, **kwargs: Any
) -> WorkspaceSandbox:
    with store.connect(service.db_path) as conn:
        return fn(conn, workspace_id, *args, **kwargs)  # type: ignore[no-any-return]


def _maybe_reap(service: WorkspaceService) -> None:
    global _last_reap
    now = time.monotonic()
    if now - _last_reap < _REAP_EVERY_S:
        return
    _last_reap = now
    try:
        with store.connect(service.db_path) as conn:
            sandbox_lifecycle.reap_orphans(conn)
    except Exception:  # noqa: BLE001 - 收敛失败不该影响本轮对话
        logger.warning("孤儿沙箱收敛失败", exc_info=True)


def _assert_session_bound(service: WorkspaceService, workspace_id: str, session_id: str) -> None:
    """会话非空时必须是本工作区的绑定；否则可以借它读别的会话工作树。

    不传 `session_id` 时仍按仓库根同步（既有的手动入口）。
    """
    if not session_id:
        return
    with store.connect(service.db_path) as conn:
        binding = store.get_session_binding(conn, session_id)
    if binding is None or binding.workspace_id != workspace_id:
        raise errors.WorkspaceError(errors.NOT_FOUND, "会话未绑定该工作区")


async def sync_workspace(
    request: Any, workspace_id: str, *, session_id: str = "", reason: str = "manual"
) -> dict[str, object]:
    """把沙箱里的改动落成宿主 artifacts；非沙箱模式返回空结果。"""
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    _assert_session_bound(service, workspace_id, session_id)
    target = await prepare(request, workspace, session_id)
    if target is None or getattr(target, "mode", "") != "opensandbox":
        return {"path": "", "bytes": 0, "truncated": False, "committed": False}
    repository = repository_of(service, workspace_id)
    if repository is None or not repository.detected_git:
        raise errors.WorkspaceError(
            "sandbox_history_unavailable", "该工作区不是 git 仓库，无法导出 patch"
        )
    policy = load_workspace()
    workdir = target.tool_workdir or sandbox.REPO_PATH
    result = await asyncio.wait_for(
        sandbox_sync.sync_out(
            target.backend,
            workdir=workdir,
            artifacts=git.artifacts_dir(workspace_id),
            reason=reason,
            session_id=session_id,
            max_bytes=policy.patch_max_bytes,
            timeout=float(policy.sync_timeout_sec),
        ),
        timeout=policy.sync_timeout_sec + 30,
    )
    code = str(result.get("code") or "")
    if code:
        # 沙箱里的仓库没有 HEAD（空仓 / 非 git）：导不出 patch 是事实，但不能
        # 当成「同步成功但内容为空」—— `pre_delete` 靠这个码放行销毁。
        raise errors.WorkspaceError(code, "沙箱里没有可导出的 git 历史")
    _write(service, sandbox.touch_sync, workspace_id)
    logger.info(
        "sync 完成 workspace=%s session=%s bytes=%s truncated=%s",
        workspace_id,
        session_id or "-",
        result.get("bytes"),
        result.get("truncated"),
    )
    return result


async def finish_session(request: Any, session_id: str) -> None:
    """会话归档前：回灌改动并移除它的工作树；非沙箱会话是 no-op。

    顺序不能反：先 `sync_out` 再 `worktree remove`，否则归档后改动只剩平台 TTL
    这段时间可以找回。回灌失败一律 409，不归档。
    """
    service = _service(request)
    with store.connect(service.db_path) as conn:
        binding = store.get_session_binding(conn, session_id)
    if binding is None:
        return
    workspace = workspace_of(service, binding.workspace_id)
    repository = repository_of(service, binding.workspace_id)
    if repository is None or not repository.detected_git:
        return
    try:
        await sync_workspace(
            request, binding.workspace_id, session_id=session_id, reason="session_archive"
        )
    except errors.WorkspaceError as exc:
        if exc.code != errors.SANDBOX_HISTORY_UNAVAILABLE:
            raise errors.WorkspaceError(
                errors.SANDBOX_SYNC_CONFLICT,
                "会话改动未回灌，先同步再归档",
                cause=exc.code,
            ) from exc
    target = await prepare(request, workspace, session_id)
    if target is None or getattr(target, "mode", "") != "opensandbox":
        return
    try:
        await sandbox_seed.remove_worktree(
            target.backend,
            repo_path=sandbox.REPO_PATH,
            path=sandbox.worktree_path(session_id),
            branch=sandbox.branch_name(binding.workspace_id, session_id),
        )
    except sandbox_transfer.SandboxTransferError:
        # 树可能已经不在了；登记仍要标记，避免上限统计把它算进去。
        logger.warning("会话 %s 的工作树移除失败", session_id, exc_info=True)
    with store.connect(service.db_path) as conn:
        store.mark_worktree_removed(conn, session_id)


async def rebuild(request: Any, workspace_id: str) -> dict[str, object]:
    """销毁 + 重建 + 重播 seed（`epoch+1`）；幂等。"""
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    await _destroy_remote(request, service, workspace)
    with store.connect(service.db_path) as conn:
        sandbox.mark_lost(conn, workspace_id, reason="sandbox_rebuilt")
    target = await prepare(request, workspace, "")
    return {
        "rebuilt": True,
        "sandbox_id": getattr(target, "sandbox_id", "") if target is not None else "",
        "state": _refresh(service, workspace_id).state,
    }


async def suspend(request: Any, workspace_id: str) -> dict[str, object]:
    """pause 并记 `paused`；诊断用，下一次对话会 resume 回 ready。"""
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    manager = manager_of(request)
    if manager is not None:
        await manager.close(workspace.root_path)
    with store.connect(service.db_path) as conn:
        row = sandbox.record_state(conn, workspace_id, sandbox.STATE_PAUSED)
    return {"state": row.state, "sandbox_id": row.sandbox_id}


async def pre_delete(request: Any, workspace_id: str) -> dict[str, object]:
    """删除工作区前的两道闸门：先把改动回灌，再销毁远端实例。

    顺序不能反：`destroy` 之后沙箱里的改动就再也取不回来了。`sync_out` 失败
    一律 409 `sandbox_sync_conflict`，宿主目录保持不动 —— 这是「删了才发现
    改动没取回来」的唯一防线。
    """
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace_id)
    if row is None or not row.bounded:
        return {"synced": None, "destroyed": "none"}
    try:
        synced = await sync_workspace(request, workspace_id, reason="delete")
    except errors.WorkspaceError as exc:
        if exc.code == "sandbox_history_unavailable":
            synced = {"path": ""}
        else:
            raise errors.WorkspaceError(
                "sandbox_sync_conflict",
                "沙箱里还有未回灌的改动，先同步再删除",
                cause=exc.code,
            ) from exc
    outcome = await _destroy_remote(request, service, workspace, sandbox_id=row.sandbox_id)
    return {"synced": synced.get("path"), "destroyed": outcome}


async def _destroy_remote(
    request: Any,
    service: WorkspaceService,
    workspace: Workspace,
    *,
    sandbox_id: str | None = None,
) -> str:
    """先 close（pause + 置空句柄）再按 id 重新定位销毁 —— 顺序反了拿不到对象。"""
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    target_id = sandbox_id if sandbox_id is not None else (row.sandbox_id if row else "")
    manager = manager_of(request)
    if manager is not None:
        await manager.close(workspace.root_path)
    if not target_id:
        return "none"
    osb = load_sandbox().opensandbox
    config = sandbox_lifecycle.connection_config(
        domain=osb.domain,
        protocol=osb.protocol,
        api_key=_api_key(),
        request_timeout_seconds=osb.request_timeout_seconds,
    )
    outcome = await sandbox_lifecycle.destroy(target_id, config=config)
    with store.connect(service.db_path) as conn:
        if outcome == "destroyed":
            # 重试成功：把之前可能留下的孤儿记录关掉，但保留行供审计。
            store.resolve_orphan(conn, target_id)
        else:
            # 工作区即将被删除，绑定行会被级联清掉；孤儿记录必须独立存活，
            # 否则「可能还在计费的实例」会随 404 一起从 /health 消失。
            store.record_orphan(
                conn,
                sandbox_id=target_id,
                workspace_id=workspace.id,
                image=osb.image,
                epoch=row.epoch if row is not None else 0,
                reason=f"sandbox_{outcome}",
            )
        sandbox.mark_deleting(conn, workspace.id, reason=f"sandbox_{outcome}")
    return outcome


def _api_key() -> str:
    """凭据只从环境变量读（与 `execution.boundary.OSB_API_KEY_ENV` 同名）。

    不 import 那个常量：`workspace` 不允许依赖 `execution`（architecture.yaml D1）。
    同名关系由 `test_osb_env_name_matches_execution` 钉住，改名时两边一起改。
    """
    return env_str("DEVOPS_AGENT_SANDBOX_OSB_API_KEY", "")


__all__ = [
    "binding_active",
    "binding_of",
    "finish_session",
    "manager_of",
    "pre_delete",
    "prepare",
    "rebuild",
    "ref_of",
    "repository_of",
    "suspend",
    "sync_workspace",
    "workspace_of",
]
