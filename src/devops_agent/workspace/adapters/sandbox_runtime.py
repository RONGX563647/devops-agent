from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from devops_agent.config import env_str, load_sandbox, load_workspace
from devops_agent.contract import workspace_http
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

_LOCKS: dict[str, asyncio.Lock] = {}
_LEASE_OWNER = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
_LEASE_WAIT_S = 5.0
_LEASE_POLL_S = 0.5
_REAP_EVERY_S = 600.0
_last_reap = 0.0
_PROBE_TTL_S = 30.0
_PROBED: dict[tuple[str, str], float] = {}


@dataclass(slots=True)
class _Provision:
    service: WorkspaceService
    manager: Any
    entry: WorkspaceSandbox
    root: Path
    workspace: Any
    cwd: str
    session_id: str


def _lock(workspace_id: str) -> asyncio.Lock:
    return _LOCKS.setdefault(workspace_id, asyncio.Lock())


def _is_sandbox(target: Any) -> bool:
    return getattr(target, "mode", "") == "opensandbox"


async def _acquire_lease(service: WorkspaceService, workspace_id: str) -> bool:
    ttl = float(load_workspace().seed_timeout_sec) + 120.0
    deadline = time.monotonic() + _LEASE_WAIT_S
    while True:
        with store.connect(service.db_path) as conn:
            if sandbox.claim(conn, workspace_id, owner=_LEASE_OWNER, ttl_seconds=ttl):
                return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(_LEASE_POLL_S)


def _release_lease(service: WorkspaceService, workspace_id: str) -> None:
    with store.connect(service.db_path) as conn:
        sandbox.release(conn, workspace_id, owner=_LEASE_OWNER)


async def _is_alive(workspace_id: str, target: Any) -> bool:
    if not _is_sandbox(target):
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
    except Exception:  # noqa: BLE001
        _PROBED.pop(key, None)
        logger.warning("沙箱探活失败 workspace=%s sandbox=%s", workspace_id, key[1], exc_info=True)
        return False
    _PROBED[key] = now
    return True


def manager_of(request: Any) -> Any | None:
    return container_of(request).resolve(AppStatus).sandbox_manager


def workspace_service_of(request: Any) -> WorkspaceService:
    return container_of(request).resolve(WorkspaceService)


def _service(request: Any) -> WorkspaceService:
    return workspace_service_of(request)


def resolve_workspace(
    request: Any, session_id: str, requested_id: str | None
) -> WorkspaceRef | None:
    service = workspace_service_of(request)
    if not service.policy.enabled:
        return None
    try:
        return service.resolve(session_id, requested_id)
    except errors.WorkspaceError as exc:
        raise workspace_http(exc.code) from None


async def execution_for(
    request: Any, workspace: WorkspaceRef | None, session_id: str = ""
) -> Any | None:
    if workspace is None:
        return None
    if container_of(request).resolve(AppStatus).sandbox_manager is None:
        return None
    return await prepare(request, workspace, session_id)


def binding_active(service: WorkspaceService, manager: Any | None) -> bool:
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
    repository = repository_of(service, workspace_id)
    source = repository.source if repository is not None else ""
    return sandbox.execution_mode(source, global_mode)


def binding_of(service: WorkspaceService, workspace: Workspace) -> WorkspaceSandbox:
    with store.connect(service.db_path) as conn:
        return sandbox.ensure_row(conn, workspace, image=_image())


def ref_of(service: WorkspaceService, workspace: Workspace) -> WorkspaceRef:
    with store.connect(service.db_path) as conn:
        repository = store.get_repository(conn, workspace.id)
        row = store.get_sandbox(conn, workspace.id)
    local = repository is not None and repository.source in sandbox.LOCAL_SOURCES
    repository_fields = {
        "source": repository.source if repository is not None else "",
        "remote_url": repository.remote_url if repository is not None else "",
        "branch": repository.branch if repository is not None else "",
    }
    return WorkspaceRef(
        id=workspace.id,
        root_path=workspace.root_path,
        name=workspace.name,
        **repository_fields,
        **_sandbox_fields(local, row),
    )


def _sandbox_fields(local: bool, row: WorkspaceSandbox | None) -> dict[str, str]:
    if local or row is None:
        return {"sandbox_state": "", "sandbox_id": "", "repo_path": "", "sandbox_error": ""}
    return {
        "sandbox_state": row.state,
        "sandbox_id": row.sandbox_id,
        "repo_path": sandbox.repo_path_of(row),
        "sandbox_error": row.error_code,
    }


async def _local_target(manager: Any, root: Path) -> Any:
    ensure_local = getattr(manager, "ensure_local", None)
    if callable(ensure_local):
        return await ensure_local(root)
    return await manager.ensure(root)


def _workspace_root(workspace: Any) -> Path:
    root = Path(workspace.root_path)
    if root.is_dir():
        return root
    from devops_agent.contract import workspace_http  # noqa: PLC0415

    raise workspace_http(errors.ROOT_MISSING)


async def _leased_provision(
    manager: Any, service: WorkspaceService, workspace: Any, root: Path, session_id: str
) -> Any:
    entry = _entry(service, workspace if isinstance(workspace, Workspace) else None, root)
    plan = _Provision(
        service=service,
        manager=manager,
        entry=entry,
        root=root,
        workspace=workspace,
        cwd=_tool_workdir(service, entry, session_id),
        session_id=session_id,
    )
    if not await _acquire_lease(service, entry.workspace_id):
        raise errors.WorkspaceError(
            errors.SANDBOX_PROVISIONING,
            "沙箱正在由另一个进程准备，请稍后重试",
        )
    try:
        return await _provision(plan)
    finally:
        _release_lease(service, entry.workspace_id)


async def prepare(request: Any, workspace: Any, session_id: str = "") -> Any | None:
    manager = manager_of(request)
    if manager is None or workspace is None:
        return None
    service = _service(request)
    root = _workspace_root(workspace)
    workspace_id = _workspace_id(service, workspace, root)
    global_mode = getattr(getattr(manager, "policy", None), "mode", "local")
    if execution_mode_for(service, workspace_id, global_mode) == "local":
        return await _local_target(manager, root)
    if not binding_active(service, manager):
        return await manager.ensure(root)
    return await _leased_provision(manager, service, workspace, root, session_id)


async def _provision(plan: _Provision) -> Any:
    target = await _ensure_target(plan)
    if not _is_sandbox(target):
        return target
    target = await _replace_dead_target(plan, target)
    if not _is_sandbox(target):
        return target
    async with _lock(plan.entry.workspace_id):
        await _converge(plan.service, plan.entry, target, plan.session_id)
    return target


async def _ensure_target(plan: _Provision) -> Any:
    return await plan.manager.ensure(
        plan.root,
        bind_key=plan.entry.bind_key,
        tool_workdir=plan.cwd,
        sandbox_state=plan.entry.state,
        binding=True,
    )


async def _replace_dead_target(plan: _Provision, target: Any) -> Any:
    if await _is_alive(plan.entry.workspace_id, target):
        return target
    with store.connect(plan.service.db_path) as conn:
        sandbox.mark_lost(conn, plan.entry.workspace_id, reason="sandbox_probe_failed")
    await plan.manager.close(plan.root)
    plan.entry = _entry(
        plan.service,
        plan.workspace if isinstance(plan.workspace, Workspace) else None,
        plan.root,
    )
    return await plan.manager.ensure(
        plan.root,
        bind_key=plan.entry.bind_key,
        tool_workdir=plan.cwd,
        sandbox_state=sandbox.STATE_LOST,
        binding=True,
    )


def _workspace_id(service: WorkspaceService, workspace: Any, root: Path) -> str:
    found = str(getattr(workspace, "id", "") or "")
    if found:
        return found
    with store.connect(service.db_path) as conn:
        active = store.find_active_by_root(conn, str(root))
    if active is None:
        raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
    return active.id


def _entry(service: WorkspaceService, workspace: Workspace | None, root: Path) -> WorkspaceSandbox:
    if workspace is not None:
        return binding_of(service, workspace)
    with store.connect(service.db_path) as conn:
        found = store.find_active_by_root(conn, str(root))
        if found is None:
            raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
        return sandbox.ensure_row(conn, found, image=_image())


def _tool_workdir(service: WorkspaceService, entry: WorkspaceSandbox, session_id: str) -> str:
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
    row = _reload_binding(service, entry.workspace_id)
    if row.sandbox_id and row.sandbox_id != target.sandbox_id:
        row = _write(
            service,
            sandbox.mark_lost,
            entry.workspace_id,
            reason="sandbox_replaced",
        )
    needs_seed, host_dirty = await asyncio.to_thread(
        _seed_decision, service, entry.workspace_id, row
    )
    row = (
        await _seed(service, entry.workspace_id, target, row)
        if needs_seed
        else _sync_dirty_marker(service, entry.workspace_id, row, host_dirty)
    )
    _record_ready(service, entry.workspace_id, target, row)
    if session_id:
        await _ensure_worktree(service, entry.workspace_id, target, session_id)
    _maybe_reap(service)


def _record_ready(
    service: WorkspaceService,
    workspace_id: str,
    target: Any,
    row: WorkspaceSandbox,
) -> WorkspaceSandbox:
    preserved = (
        row.error_code
        if row.error_code in (sandbox_seed.SEED_BEHIND, sandbox_seed.HOST_DIRTY)
        else ""
    )
    return _set_state(
        service,
        workspace_id,
        sandbox.STATE_READY,
        image=_image(),
        epoch=row.epoch,
        sandbox_id=target.sandbox_id,
        error_code=preserved,
    )


def _seed_decision(
    service: WorkspaceService,
    workspace_id: str,
    row: WorkspaceSandbox,
) -> tuple[bool, bool]:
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
    if row.error_code == sandbox_seed.SEED_BEHIND:
        return row
    if dirty and row.error_code != sandbox_seed.HOST_DIRTY:
        return _write(service, sandbox.set_error, workspace_id, sandbox_seed.HOST_DIRTY)
    if not dirty and row.error_code == sandbox_seed.HOST_DIRTY:
        return _write(service, sandbox.clear_error, workspace_id)
    return row


def _needs_seed(
    service: WorkspaceService,
    workspace_id: str,
    row: WorkspaceSandbox,
) -> bool:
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
    service: WorkspaceService,
    workspace_id: str,
    target: Any,
    row: WorkspaceSandbox,
) -> WorkspaceSandbox:
    started = time.perf_counter()
    workspace = workspace_of(service, workspace_id)
    root = Path(workspace.root_path)
    repository = repository_of(service, workspace_id)
    policy = load_workspace()
    _set_state(service, workspace_id, sandbox.STATE_PROVISIONING)
    try:
        digest, history, advanced = await asyncio.wait_for(
            _seed_once(target.backend, root, repository, policy),
            timeout=policy.seed_timeout_sec,
        )
    except TimeoutError as exc:
        _set_state(
            service,
            workspace_id,
            sandbox.STATE_LOST,
            error_code=errors.SANDBOX_SEED_TIMEOUT,
            seed_digest="",
        )
        raise errors.WorkspaceError(
            errors.SANDBOX_SEED_TIMEOUT,
            "seed 超时，沙箱已标记可重建",
        ) from exc
    except sandbox_seed.SeedError as exc:
        _set_state(
            service,
            workspace_id,
            sandbox.STATE_READY,
            error_code=exc.code,
        )
        raise errors.WorkspaceError(exc.code, exc.message, **exc.extra) from exc
    if not history:
        logger.info("工作区 %s 只有单向 seed（空仓或非 git）：不产出 patch 回灌", workspace_id)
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
        logger.warning("工作区 %s 的沙箱未追上宿主新提交（保留未回灌改动）", workspace_id)
        return _set_state(
            service,
            workspace_id,
            sandbox.STATE_READY,
            error_code=sandbox_seed.SEED_BEHIND,
        )
    if await asyncio.to_thread(sandbox_seed.is_dirty, root):
        logger.info("工作区 %s 宿主有未提交改动：沙箱只包含已提交内容", workspace_id)
        return _set_state(
            service,
            workspace_id,
            sandbox.STATE_READY,
            error_code=sandbox_seed.HOST_DIRTY,
        )
    return seeded


async def _seed_once(
    backend: Any,
    root: Path,
    repository: Repository | None,
    policy: Any,
) -> tuple[str, bool, bool]:
    check_git = bool(load_sandbox().opensandbox.require_git)
    is_git = (repository is not None and repository.detected_git) or await asyncio.to_thread(
        sandbox_seed.is_git_repo, root
    )
    if not is_git:
        return await sandbox_seed.seed_snapshot(
            backend,
            root,
            repo_path=sandbox.REPO_PATH,
            patterns=list(policy.seed_exclude),
            max_bytes=policy.seed_max_bytes,
            timeout=float(policy.seed_timeout_sec),
        )
    if await asyncio.to_thread(sandbox_seed.is_shallow, root):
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


async def _ensure_worktree(
    service: WorkspaceService,
    workspace_id: str,
    target: Any,
    session_id: str,
) -> None:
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

    await _evict_idle_worktree(service, workspace_id, target, keep_path=path)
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


async def _evict_idle_worktree(
    service: WorkspaceService,
    workspace_id: str,
    target: Any,
    *,
    keep_path: str,
) -> None:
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


def _reload_binding(service: WorkspaceService, workspace_id: str) -> WorkspaceSandbox:
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace_id)
    if row is None:
        raise errors.WorkspaceError(errors.NOT_FOUND, "工作区绑定不存在")
    return row


def _write(
    service: WorkspaceService,
    fn: Any,
    workspace_id: str,
    *args: Any,
    **kwargs: Any,
) -> WorkspaceSandbox:
    with store.connect(service.db_path) as conn:
        return fn(conn, workspace_id, *args, **kwargs)  # type: ignore[no-any-return]


def _set_state(
    service: WorkspaceService,
    workspace_id: str,
    state: str,
    **fields: Any,
) -> WorkspaceSandbox:
    return _write(service, sandbox.record_state, workspace_id, state, **fields)


def _maybe_reap(service: WorkspaceService) -> None:
    global _last_reap
    now = time.monotonic()
    if now - _last_reap < _REAP_EVERY_S:
        return
    _last_reap = now
    try:
        with store.connect(service.db_path) as conn:
            sandbox_lifecycle.reap_orphans(conn)
    except Exception:  # noqa: BLE001
        logger.warning("孤儿沙箱收敛失败", exc_info=True)


def _assert_session_bound(
    service: WorkspaceService,
    workspace_id: str,
    session_id: str,
) -> None:
    if not session_id:
        return
    with store.connect(service.db_path) as conn:
        binding = store.get_session_binding(conn, session_id)
    if binding is None or binding.workspace_id != workspace_id:
        raise errors.WorkspaceError(errors.NOT_FOUND, "会话未绑定该工作区")


def _empty_sync() -> dict[str, object]:
    return {"path": "", "bytes": 0, "truncated": False, "committed": False}


def _require_git_repository(service: WorkspaceService, workspace_id: str) -> None:
    repository = repository_of(service, workspace_id)
    if repository is None or not repository.detected_git:
        raise errors.WorkspaceError(
            errors.SANDBOX_HISTORY_UNAVAILABLE,
            "该工作区不是 git 仓库，无法导出 patch",
        )


async def _run_sync(
    target: Any,
    workspace_id: str,
    *,
    session_id: str,
    reason: str,
) -> dict[str, object]:
    policy = load_workspace()
    return await asyncio.wait_for(
        sandbox_sync.sync_out(
            target.backend,
            workdir=target.tool_workdir or sandbox.REPO_PATH,
            artifacts=git.artifacts_dir(workspace_id),
            reason=reason,
            session_id=session_id,
            max_bytes=policy.patch_max_bytes,
            timeout=float(policy.sync_timeout_sec),
        ),
        timeout=policy.sync_timeout_sec + 30,
    )


async def sync_workspace(
    request: Any,
    workspace_id: str,
    *,
    session_id: str = "",
    reason: str = "manual",
) -> dict[str, object]:
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    _assert_session_bound(service, workspace_id, session_id)
    target = await prepare(request, workspace, session_id)
    if target is None or not _is_sandbox(target):
        return _empty_sync()
    _require_git_repository(service, workspace_id)
    result = await _run_sync(
        target,
        workspace_id,
        session_id=session_id,
        reason=reason,
    )
    code = str(result.get("code") or "")
    if code:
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


async def _sync_for_archive(request: Any, workspace_id: str, session_id: str) -> None:
    try:
        await sync_workspace(
            request,
            workspace_id,
            session_id=session_id,
            reason="session_archive",
        )
    except errors.WorkspaceError as exc:
        if exc.code != errors.SANDBOX_HISTORY_UNAVAILABLE:
            raise errors.WorkspaceError(
                errors.SANDBOX_SYNC_CONFLICT,
                "会话改动未回灌，先同步再归档",
                cause=exc.code,
            ) from exc


async def _remove_session_worktree(target: Any, workspace_id: str, session_id: str) -> None:
    try:
        await sandbox_seed.remove_worktree(
            target.backend,
            repo_path=sandbox.REPO_PATH,
            path=sandbox.worktree_path(session_id),
            branch=sandbox.branch_name(workspace_id, session_id),
        )
    except sandbox_transfer.SandboxTransferError:
        logger.warning("会话 %s 的工作树移除失败", session_id, exc_info=True)


async def finish_session(request: Any, session_id: str) -> None:
    service = _service(request)
    with store.connect(service.db_path) as conn:
        binding = store.get_session_binding(conn, session_id)
    if binding is None:
        return
    workspace = workspace_of(service, binding.workspace_id)
    repository = repository_of(service, binding.workspace_id)
    if repository is None or not repository.detected_git:
        return
    await _sync_for_archive(request, binding.workspace_id, session_id)
    target = await prepare(request, workspace, session_id)
    if target is None or not _is_sandbox(target):
        return
    await _remove_session_worktree(target, binding.workspace_id, session_id)
    with store.connect(service.db_path) as conn:
        store.mark_worktree_removed(conn, session_id)


async def rebuild(request: Any, workspace_id: str) -> dict[str, object]:
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    await _destroy_remote(request, service, workspace)
    with store.connect(service.db_path) as conn:
        sandbox.mark_lost(conn, workspace_id, reason="sandbox_rebuilt")
    target = await prepare(request, workspace, "")
    return {
        "rebuilt": True,
        "sandbox_id": getattr(target, "sandbox_id", "") if target is not None else "",
        "state": _reload_binding(service, workspace_id).state,
    }


async def suspend(request: Any, workspace_id: str) -> dict[str, object]:
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    manager = manager_of(request)
    if manager is not None:
        await manager.close(workspace.root_path)
    with store.connect(service.db_path) as conn:
        row = sandbox.record_state(conn, workspace_id, sandbox.STATE_PAUSED)
    return {"state": row.state, "sandbox_id": row.sandbox_id}


async def pre_delete(request: Any, workspace_id: str) -> dict[str, object]:
    service = _service(request)
    workspace = workspace_of(service, workspace_id)
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace_id)
    if row is None or not row.bounded:
        return {"synced": None, "destroyed": "none"}
    try:
        synced = await sync_workspace(request, workspace_id, reason="delete")
    except errors.WorkspaceError as exc:
        if exc.code == errors.SANDBOX_HISTORY_UNAVAILABLE:
            synced = {"path": ""}
        else:
            raise errors.WorkspaceError(
                errors.SANDBOX_SYNC_CONFLICT,
                "沙箱里还有未回灌的改动，先同步再删除",
                cause=exc.code,
            ) from exc
    outcome = await _destroy_remote(
        request,
        service,
        workspace,
        sandbox_id=row.sandbox_id,
    )
    return {"synced": synced.get("path"), "destroyed": outcome}


async def _destroy_remote(
    request: Any,
    service: WorkspaceService,
    workspace: Workspace,
    *,
    sandbox_id: str | None = None,
) -> str:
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
            store.resolve_orphan(conn, target_id)
        else:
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
    return env_str("DEVOPS_AGENT_SANDBOX_OSB_API_KEY", "")


__all__ = [
    "binding_active",
    "binding_of",
    "execution_for",
    "finish_session",
    "manager_of",
    "pre_delete",
    "prepare",
    "rebuild",
    "ref_of",
    "repository_of",
    "resolve_workspace",
    "suspend",
    "sync_workspace",
    "workspace_of",
    "workspace_service_of",
]
