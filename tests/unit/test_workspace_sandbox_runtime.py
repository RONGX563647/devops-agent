"""绑定运行期验收（SPEC-0026 §7/§9/§12）。

三块必须钉住的东西：

1. **不许回落**（§9.2）：绑定过沙箱的工作区一旦落到 local，Agent 就在宿主那份
   代码树上改，而用户以为改的是沙箱那份 —— 这是数据分叉，不是降级。两条路径
   都要拦：模式解析就落 local，以及「解析成 opensandbox 但启动失败」。
2. **seed 判据**（§5.4）：按宿主指纹决定要不要重播，不是「有没有指纹」；
   否则要么每轮重推（`rm -rf` 抹掉沙箱改动），要么宿主新提交永远进不去。
3. **删除顺序**（§7.3）：先回灌再销毁，回灌失败一律 409 且不动远端。
"""

from __future__ import annotations

import asyncio
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from devops_agent.app.container import ApplicationContainer
from devops_agent.config import SandboxPolicy, WorkspacePolicy
from devops_agent.execution import manager as manager_module
from devops_agent.execution.manager import SandboxManager, SandboxUnavailable
from devops_agent.permission import paths
from devops_agent.tooling.guard import build_guard
from devops_agent.workspace import sandbox, sandbox_lifecycle, sandbox_seed, store
from devops_agent.workspace.adapters import sandbox_runtime
from devops_agent.workspace.errors import WorkspaceError
from devops_agent.workspace.models import (
    Workspace,
    WorkspaceSandbox,
    WorkspaceWorktree,
    now_iso,
)
from devops_agent.workspace.service import WorkspaceService
from tests.unit.sandbox_kit import Shell, git, make_repo, posix


def _service(tmp_path: Path) -> WorkspaceService:
    return WorkspaceService(
        WorkspacePolicy(
            enabled=True,
            allow_local_import=True,
            allowed_local_roots=[str(tmp_path)],
        ),
        db_path=tmp_path / "obs.db",
    )


def _workspace(service: WorkspaceService, root: Path, name: str = "one") -> Workspace:
    """本文件的用例都验证「沙箱绑定」；把来源标成 git 才会走绑定路径。

    本地目录并存的用例见 `test_prepare_local_source_stays_local_under_remote_policy`。
    """
    workspace = service.create_local(name, str(root), mode="in_place")
    with store.connect(service.db_path) as conn:
        conn.execute(
            "UPDATE workspace_repositories SET source='git' WHERE workspace_id=?",
            (workspace.id,),
        )
    return workspace


class _FakeWorkspace:
    """够 build_target 用的 workspace 替身（本地分支）。"""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.closed = False

    async def initialize(self) -> None:
        if self.fail:
            raise RuntimeError("sandbox unavailable")

    async def close(self) -> None:
        self.closed = True

    def get_backend(self) -> Any:
        return None


class _Factory:
    """记录每次构造：(模式, 宿主目录, bind_key)。"""

    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.fail = fail

    def __call__(self, mode: str, host: Path, policy: Any, bind_key: str = "") -> Any:
        del policy
        self.calls.append((mode, str(host), bind_key))
        return _FakeWorkspace(fail=self.fail)

    @property
    def modes(self) -> list[str]:
        return [call[0] for call in self.calls]


def _manager(
    *, mode: str = "opensandbox", required: bool = False, factory: _Factory, osb_ok: bool = True
) -> SandboxManager:
    return SandboxManager(
        SandboxPolicy(mode=mode, required=required),  # type: ignore[arg-type]
        workspace_factory=factory,
        probe=lambda: (False, "docker 不可用"),
        opensandbox_probe=lambda: (osb_ok, "" if osb_ok else "opensandbox 不可用"),
    )


def test_bound_workspace_never_falls_back_in_local_mode(tmp_path: Path) -> None:
    """配置成 local 而工作区已绑定沙箱：直接拒绝，连工厂都不该被叫。"""
    factory = _Factory()
    manager = _manager(mode="local", factory=factory)
    with pytest.raises(SandboxUnavailable) as exc:
        asyncio.run(manager.ensure(tmp_path, bind_key="ws_a", sandbox_state="ready", binding=True))
    assert exc.value.code == manager_module.CODE_WORKSPACE_SANDBOX_REQUIRED
    assert factory.calls == []


def test_bound_workspace_never_falls_back_on_init_failure(tmp_path: Path) -> None:
    """解析成 opensandbox 但启动失败：也不许退到 local（第二个漏点）。"""
    factory = _Factory(fail=True)
    manager = _manager(mode="opensandbox", factory=factory)
    with pytest.raises(SandboxUnavailable) as exc:
        asyncio.run(manager.ensure(tmp_path, bind_key="ws_a", sandbox_state="ready", binding=True))
    assert exc.value.code == manager_module.CODE_WORKSPACE_SANDBOX_REQUIRED
    assert "local" not in factory.modes


def test_auto_with_none_state_is_allowed_to_fall_back(tmp_path: Path) -> None:
    """从未建过沙箱（`state=none`）：宿主就是唯一副本，回落是合法的。"""
    factory = _Factory()
    manager = _manager(mode="auto", factory=factory, osb_ok=False)
    target = asyncio.run(
        manager.ensure(tmp_path, bind_key="ws_a", sandbox_state="none", binding=True)
    )
    assert target.mode == "local"
    assert factory.modes == ["local"]


def test_auto_with_bound_state_refuses_local(tmp_path: Path) -> None:
    """`auto` 探测全失败 + 已绑定：拒绝，而不是「先降级再说」。"""
    factory = _Factory()
    manager = _manager(mode="auto", factory=factory, osb_ok=False)
    with pytest.raises(SandboxUnavailable) as exc:
        asyncio.run(manager.ensure(tmp_path, bind_key="ws_a", sandbox_state="paused", binding=True))
    assert exc.value.code == manager_module.CODE_WORKSPACE_SANDBOX_REQUIRED
    assert factory.calls == []


def test_bind_key_replaces_host_path_as_identity(tmp_path: Path) -> None:
    """opensandbox 的身份是 `bind_key`：同键同宿主命中缓存，换键才会新建。"""
    factory = _Factory()
    manager = _manager(mode="opensandbox", factory=factory)
    kwargs = {"bind_key": "ws_a", "sandbox_state": "ready", "binding": True}
    first = asyncio.run(manager.ensure(tmp_path, **kwargs))  # type: ignore[arg-type]
    again = asyncio.run(manager.ensure(tmp_path, **kwargs))  # type: ignore[arg-type]
    assert first is again
    assert factory.calls == [("opensandbox", str(tmp_path.resolve()), "ws_a")]

    second = {"bind_key": "ws_b", "sandbox_state": "ready", "binding": True}
    asyncio.run(manager.ensure(tmp_path, **second))  # type: ignore[arg-type]
    assert len(factory.calls) == 2


def test_tool_workdir_is_threaded_into_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """会话工作树路径必须落到 `tool_workdir`，否则模型还在仓库根上改。"""
    captured: dict[str, Any] = {}

    def fake_target(workspace: Any, host: Path, **kwargs: Any) -> Any:
        del workspace
        captured.update(kwargs)
        return SimpleNamespace(
            mode="opensandbox",
            host_workdir=host,
            tool_workdir=kwargs.get("tool_workdir", ""),
            sandbox_id="sbx-1",
            backend=None,
        )

    monkeypatch.setattr(manager_module, "build_target", fake_target)
    factory = _Factory()
    manager = _manager(mode="opensandbox", factory=factory)
    target = asyncio.run(
        manager.ensure(
            tmp_path,
            bind_key="ws_a",
            tool_workdir="/workspace/sessions/wt-12345678",
            sandbox_state="ready",
            binding=True,
        )
    )
    assert target.tool_workdir == "/workspace/sessions/wt-12345678"
    assert captured["tool_workdir"] == "/workspace/sessions/wt-12345678"


def test_tool_workdir_three_modes(tmp_path: Path) -> None:
    """无会话 / 非 git / 关掉每会话树都退回仓库根；git + 会话才给工作树。"""
    service = _service(tmp_path)
    git_root = make_repo(tmp_path / "gitrepo")
    plain_root = tmp_path / "plain"
    plain_root.mkdir()
    git_ws = _workspace(service, git_root, "withgit")
    plain_ws = _workspace(service, plain_root, "plain")
    with store.connect(service.db_path) as conn:
        git_entry = sandbox.ensure_row(conn, git_ws)
        plain_entry = sandbox.ensure_row(conn, plain_ws)

    assert sandbox_runtime._tool_workdir(service, git_entry, "") == sandbox.REPO_PATH
    assert sandbox_runtime._tool_workdir(service, plain_entry, "s-1") == sandbox.REPO_PATH
    assert sandbox_runtime._tool_workdir(service, git_entry, "s-1") == sandbox.worktree_path("s-1")


def test_needs_seed_matrix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """seed 判据：空指纹必播、空仓等首个提交、非 git 只播一次、git 比指纹。"""
    service = _service(tmp_path)
    root = make_repo(tmp_path / "repo")
    workspace = _workspace(service, root)
    plain = tmp_path / "plain"
    plain.mkdir()
    plain_ws = _workspace(service, plain, "plain")
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.ensure_row(conn, plain_ws)

    def row(digest: str) -> WorkspaceSandbox:
        return WorkspaceSandbox(workspace_id=workspace.id, state="ready", seed_digest=digest)

    assert sandbox_runtime._needs_seed(service, workspace.id, row("")) is True
    assert sandbox_runtime._needs_seed(service, workspace.id, row(sandbox_seed.NO_COMMITS)) is True
    original = sandbox_seed.digest_of(root)
    assert sandbox_runtime._needs_seed(service, workspace.id, row(original)) is False
    # 未提交改动不进指纹：bundle 只带 refs，改了也播不过去。
    (root / "README.md").write_text("dirty\n", encoding="utf-8")
    assert sandbox_seed.digest_of(root) == original
    assert sandbox_runtime._needs_seed(service, workspace.id, row(original)) is False
    git(root, "commit", "-q", "-am", "changed")
    assert sandbox_seed.digest_of(root) != original
    assert sandbox_runtime._needs_seed(service, workspace.id, row(original)) is True

    # 空仓库：宿主还没有第一个提交时不重播（否则每轮 `git init`）
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-q")
    empty_ws = _workspace(service, empty, "empty")
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, empty_ws)
    stale = WorkspaceSandbox(
        workspace_id=empty_ws.id, state="ready", seed_digest=sandbox_seed.NO_COMMITS
    )
    assert sandbox_runtime._needs_seed(service, empty_ws.id, stale) is False

    # 非 git：快照没有增量语义，播过就够
    plain_row = WorkspaceSandbox(
        workspace_id=plain_ws.id, state="ready", seed_digest=sandbox_seed.digest_of(plain)
    )
    assert sandbox_runtime._needs_seed(service, plain_ws.id, plain_row) is False


def test_seed_marks_provisioning_before_pushing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """seed 期间状态是 `provisioning`：界面不能显示「ready 但没代码」。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        entry = sandbox.ensure_row(conn, workspace)

    seen: list[str] = []

    async def fake_seed_once(*_args: Any, **_kwargs: Any) -> tuple[str, bool, bool]:
        with store.connect(service.db_path) as conn:
            seen.append(store.get_sandbox(conn, workspace.id).state)
        return "d1", True, True

    monkeypatch.setattr(sandbox_runtime, "_seed_once", fake_seed_once)
    target = SimpleNamespace(
        mode="opensandbox",
        sandbox_id="sbx-1",
        backend=None,
        tool_workdir=sandbox.REPO_PATH,
    )
    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))
    assert seen == [sandbox.STATE_PROVISIONING]
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.state == sandbox.STATE_READY


def test_converge_seeds_once_and_records_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """收敛一轮：seed → 指纹落库 → 第二轮不再重推（否则沙箱改动被冲掉）。"""
    monkeypatch.setattr(sandbox_seed, "BUNDLE", posix(tmp_path / "seed.bundle"))
    service = _service(tmp_path)
    root = make_repo(tmp_path / "repo")
    workspace = _workspace(service, root)
    with store.connect(service.db_path) as conn:
        entry = sandbox.ensure_row(conn, workspace)

    shell = Shell()
    remote = tmp_path / "sbx" / "repo"
    monkeypatch.setattr(sandbox, "REPO_PATH", posix(remote))
    monkeypatch.setattr(sandbox_seed, "BUNDLE", posix(tmp_path / "seed.bundle"))
    target = SimpleNamespace(
        mode="opensandbox",
        sandbox_id="sbx-1",
        backend=shell,
        tool_workdir=posix(remote),
    )
    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))

    with store.connect(service.db_path) as conn:
        after_first = store.get_sandbox(conn, workspace.id)
    assert after_first is not None
    assert after_first.state == sandbox.STATE_READY
    assert after_first.seed_digest == sandbox_seed.digest_of(root)
    assert after_first.sandbox_id == "sbx-1"

    writes_after_first = len(shell.writes)
    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))
    assert len(shell.writes) == writes_after_first  # 第二轮一个字节都没推
    del remote


def test_converge_preserves_behind_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ff-only 没追上时写 `sandbox_seed_behind`；下一轮收敛不能把它清掉。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        entry = sandbox.ensure_row(conn, workspace)

    async def fake_seed_once(*_args: Any, **_kwargs: Any) -> tuple[str, bool, bool]:
        return "d1", True, False

    monkeypatch.setattr(sandbox_runtime, "_seed_once", fake_seed_once)
    target = SimpleNamespace(
        mode="opensandbox",
        sandbox_id="sbx-1",
        backend=None,
        tool_workdir=sandbox.REPO_PATH,
    )
    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.error_code == "sandbox_seed_behind"

    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.error_code == "sandbox_seed_behind"


def test_converge_marks_host_dirty_and_clears_after_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """宿主未提交改动播不进沙箱：写 `workspace_dirty`，提交后自动清掉。"""
    service = _service(tmp_path)
    root = make_repo(tmp_path / "repo")
    workspace = _workspace(service, root)
    with store.connect(service.db_path) as conn:
        entry = sandbox.ensure_row(conn, workspace)

    shell = Shell()
    remote = tmp_path / "sbx" / "repo"
    monkeypatch.setattr(sandbox, "REPO_PATH", posix(remote))
    monkeypatch.setattr(sandbox_seed, "BUNDLE", posix(tmp_path / "seed.bundle"))
    target = SimpleNamespace(
        mode="opensandbox",
        sandbox_id="sbx-1",
        backend=shell,
        tool_workdir=posix(remote),
    )
    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))

    (root / "README.md").write_text("dirty\n", encoding="utf-8")
    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.error_code == sandbox_seed.HOST_DIRTY

    git(root, "commit", "-q", "-am", "commit it")
    asyncio.run(sandbox_runtime._converge(service, entry, target, ""))
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.error_code == ""


def test_pre_delete_syncs_before_destroying(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """删除顺序：先回灌，再销毁；返回的 patch 路径要能被调用方拿到。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-1")

    calls: list[tuple[str, str]] = []

    async def fake_sync(
        request: Any, workspace_id: str, *, session_id: str = "", reason: str = ""
    ) -> dict[str, object]:
        del request, session_id
        calls.append(("sync", reason))
        return {"path": f"/artifacts/delete-{reason}.patch"}

    async def fake_destroy(
        request: Any, svc: Any, ws: Any, *, sandbox_id: str | None = None
    ) -> str:
        del request, svc, ws
        calls.append(("destroy", sandbox_id or ""))
        return "destroyed"

    monkeypatch.setattr(sandbox_runtime, "sync_workspace", fake_sync)
    monkeypatch.setattr(sandbox_runtime, "_destroy_remote", fake_destroy)
    request = _request(service)
    result = asyncio.run(sandbox_runtime.pre_delete(request, workspace.id))
    assert calls == [("sync", "delete"), ("destroy", "sbx-1")]
    assert result["destroyed"] == "destroyed"


def test_pre_delete_refuses_when_sync_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """回灌失败就是 409，且**不许**销毁：销毁之后改动再也取不回来。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-1")

    destroyed: list[str] = []

    async def boom(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        raise WorkspaceError("sandbox_sync_conflict", "回灌失败")

    async def fake_destroy(*_args: Any, **_kwargs: Any) -> str:
        destroyed.append("called")
        return "destroyed"

    monkeypatch.setattr(sandbox_runtime, "sync_workspace", boom)
    monkeypatch.setattr(sandbox_runtime, "_destroy_remote", fake_destroy)
    with pytest.raises(WorkspaceError) as exc:
        asyncio.run(sandbox_runtime.pre_delete(_request(service), workspace.id))
    assert exc.value.code == "sandbox_sync_conflict"
    assert destroyed == []


def test_pre_delete_without_history_still_destroys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没有 git 历史（导不出 patch）不该阻塞删除：那不是「有改动没取回」。"""
    service = _service(tmp_path)
    plain = tmp_path / "plain"
    plain.mkdir()
    workspace = _workspace(service, plain)
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-2")

    async def no_history(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        raise WorkspaceError("sandbox_history_unavailable", "不是 git 仓库")

    monkeypatch.setattr(sandbox_runtime, "sync_workspace", no_history)
    monkeypatch.setattr(sandbox_runtime, "_destroy_remote", _async_str("unsupported"))
    result = asyncio.run(sandbox_runtime.pre_delete(_request(service), workspace.id))
    assert result["destroyed"] == "unsupported"


def test_pre_delete_skips_unbound_workspace(tmp_path: Path) -> None:
    """从未建过沙箱（`state=none`）：不动远端，也不假装同步过。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
    result = asyncio.run(sandbox_runtime.pre_delete(_request(service), workspace.id))
    assert result == {"synced": None, "destroyed": "none"}


def test_unconfirmed_destroy_keeps_orphan_after_workspace_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """销毁未确认时留独立记录：工作区行被删掉后，`/health` 仍能看到风险。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-9")
    monkeypatch.setattr(sandbox_lifecycle, "destroy", _async_str("unsupported"))

    outcome = asyncio.run(
        sandbox_runtime._destroy_remote(_request(service), service, workspace, sandbox_id="sbx-9")
    )
    assert outcome == "unsupported"
    service.delete(workspace.id, force=True)
    with store.connect(service.db_path) as conn:
        assert store.count_orphans(conn) == 1


def test_confirmed_destroy_resolves_orphan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """重试销毁成功：孤儿记录关闭，但行保留供审计。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-10")
        store.record_orphan(
            conn,
            sandbox_id="sbx-10",
            workspace_id=workspace.id,
            reason="sandbox_failed",
        )
        assert store.count_orphans(conn) == 1
    monkeypatch.setattr(sandbox_lifecycle, "destroy", _async_str("destroyed"))

    outcome = asyncio.run(
        sandbox_runtime._destroy_remote(_request(service), service, workspace, sandbox_id="sbx-10")
    )
    assert outcome == "destroyed"
    with store.connect(service.db_path) as conn:
        assert store.count_orphans(conn) == 0


def test_reap_orphans_keeps_row(tmp_path: Path) -> None:
    """超时的 `deleting` 只标 `orphan_unconfirmed`，行留着 —— 那是唯一线索。"""
    service = _service(tmp_path)
    stale_ws = _workspace(service, make_repo(tmp_path / "a"), "a")
    fresh_ws = _workspace(service, make_repo(tmp_path / "b"), "b")
    old = (
        datetime.now(UTC) - timedelta(minutes=sandbox_lifecycle.ORPHAN_TIMEOUT_MIN + 5)
    ).isoformat(timespec="seconds")
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, stale_ws)
        sandbox.mark_deleting(conn, stale_ws.id, reason="sandbox_destroyed")
        store.update_sandbox(conn, stale_ws.id, updated_at=old)
        sandbox.ensure_row(conn, fresh_ws)
        sandbox.mark_deleting(conn, fresh_ws.id, reason="sandbox_destroyed")

        assert sandbox_lifecycle.reap_orphans(conn) == 1
        rows = {row.workspace_id: row for row in store.list_sandboxes(conn)}
        assert rows[stale_ws.id].error_code == "orphan_unconfirmed"
        assert rows[stale_ws.id].state == sandbox.STATE_DELETING
        assert rows[fresh_ws.id].error_code == "sandbox_destroyed"
        # 幂等：再扫一遍不会重复计数
        assert sandbox_lifecycle.reap_orphans(conn) == 0


def test_reap_orphans_respects_minutes_floor(tmp_path: Path) -> None:
    """没超时的 `deleting` 不动：销毁请求可能正在路上。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.mark_deleting(conn, workspace.id)
        assert sandbox_lifecycle.reap_orphans(conn) == 0


def test_destroy_without_sdk_is_unsupported() -> None:
    """没装 `[opensandbox]` extra：返回 unsupported，由 TTL 兜底而不是假装删掉。"""
    assert asyncio.run(sandbox_lifecycle.destroy("sbx-1", config=None)) in (
        "unsupported",
        "failed",
    )
    assert asyncio.run(sandbox_lifecycle.destroy("", config=None)) == "unsupported"


def test_osb_env_name_matches_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_api_key()` 不 import execution（分层），只能靠同名约定 —— 这条把它钉住。"""
    from devops_agent.execution import boundary

    monkeypatch.setenv(boundary.OSB_API_KEY_ENV, "secret-key")
    assert sandbox_runtime._api_key() == "secret-key"
    monkeypatch.delenv(boundary.OSB_API_KEY_ENV)
    assert sandbox_runtime._api_key() == ""


def test_guard_uses_container_path_without_realpath() -> None:
    """容器路径不能被 `realpath` 改写：Windows 上 `/workspace` 会变成 `\\workspace`。"""
    policy = paths.build_policy(["/workspace/repo"], real=False)
    assert str(policy.roots[0]).replace("\\", "/") == "/workspace/repo"

    guard = build_guard("/workspace/repo", "workspace", container=True)
    assert guard.verdict("Read", {"file_path": "src/app.py"}).denied is False
    assert guard.verdict("Read", {"file_path": ".env"}).denied is True
    assert guard.verdict("Bash", {"command": "cat .env"}).denied is True
    assert guard.verdict("Write", {"file_path": "/workspace/repo/ok.txt"}).denied is False


def test_binding_status_reports_counts() -> None:
    """`/health.sandbox.binding` 至少要有开关与计数三件套；不一致只标记不阻塞。"""
    from devops_agent.conversation.http.health import binding_status

    payload = binding_status()
    assert isinstance(payload["enabled"], bool)
    assert isinstance(payload["config_inconsistent"], bool)
    for key in (
        "bound_workspaces",
        "lost_workspaces",
        "behind_workspaces",
        "dirty_workspaces",
        "leased_workspaces",
        "worktrees_active",
        "orphan_risk",
    ):
        assert key in payload


def _request(service: WorkspaceService) -> Any:
    app = SimpleNamespace()
    ApplicationContainer.install(app, workspace_service=service, sandbox_manager=None)
    return SimpleNamespace(app=app)


def _async_str(value: str) -> Any:
    async def run(*_args: Any, **_kwargs: Any) -> str:
        return value

    return run


def test_workspace_brief_switches_to_sandbox_paths() -> None:
    """提示词要分开说「沙箱里的仓库」与「你看不到的宿主副本」（E-5 的错法）。"""
    from devops_agent.conversation.runtime.workspace_note import workspace_brief
    from devops_agent.workspace.models import WorkspaceRef

    bound = WorkspaceRef(
        id="ws_1",
        root_path="/host/code",
        name="demo",
        source="git",
        branch="main",
        sandbox_state="ready",
        sandbox_id="sbx-1",
        repo_path="/workspace/repo",
    )
    text = workspace_brief(bound, "/workspace/sessions/wt-12345678")
    assert "/workspace/repo" in text
    assert "宿主副本" in text
    assert "/workspace/sessions/wt-12345678" in text
    assert "不要尝试 push" in text

    dirty = WorkspaceRef(
        id="ws_3",
        root_path="/host/code",
        name="demo",
        source="git",
        branch="main",
        sandbox_state="ready",
        sandbox_id="sbx-1",
        repo_path="/workspace/repo",
        sandbox_error="workspace_dirty",
    )
    dirty_text = workspace_brief(dirty, "/workspace/repo")
    assert "未提交" in dirty_text
    assert "沙箱里只有已提交内容" in dirty_text

    unbound = WorkspaceRef(id="ws_2", root_path="/host/code", name="demo", source="local")
    plain = workspace_brief(unbound, "/host/code")
    assert "/host/code" in plain
    assert "宿主副本" not in plain


class _RecordingManager:
    """记下「被要求建哪台、带什么参数、什么时候被关」，不碰真沙箱。"""

    def __init__(self, *, mode: str = "opensandbox", target: Any = None) -> None:
        self.policy = SimpleNamespace(mode=mode)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.local_calls: list[str] = []
        self.closed: list[str] = []
        self.target = target or SimpleNamespace(
            mode="opensandbox",
            sandbox_id="sbx-1",
            backend=None,
            tool_workdir=sandbox.REPO_PATH,
        )

    async def ensure(self, host: Any, **kwargs: Any) -> Any:
        self.calls.append((str(host), kwargs))
        return self.target

    async def ensure_local(self, host: Any, **_kwargs: Any) -> Any:
        self.local_calls.append(str(host))
        return SimpleNamespace(mode="local", sandbox_id="", backend=None, tool_workdir=str(host))

    async def close(self, host: Any) -> None:
        self.closed.append(str(host))


class _DeadBackend:
    """执行命令就抛：模拟平台已回收、进程内还留着旧句柄。"""

    async def exec_shell(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("sandbox gone")


class _SwitchManager(_RecordingManager):
    """按顺序返回不同 target：第一次给死句柄，重建后给新实例。"""

    def __init__(self, targets: list[Any]) -> None:
        super().__init__(target=targets[0])
        self.targets = list(targets)

    async def ensure(self, host: Any, **kwargs: Any) -> Any:
        self.calls.append((str(host), kwargs))
        return self.targets.pop(0)


def _request_with(service: WorkspaceService, manager: Any) -> Any:
    app = SimpleNamespace()
    ApplicationContainer.install(app, workspace_service=service, sandbox_manager=manager)
    return SimpleNamespace(app=app)


def test_prepare_without_binding_keeps_old_path(tmp_path: Path) -> None:
    """全局模式是 local：Git 工作区也走本机，且不建沙箱绑定。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    manager = _RecordingManager(mode="local")
    asyncio.run(sandbox_runtime.prepare(_request_with(service, manager), workspace, "s-1"))
    assert manager.local_calls == [workspace.root_path]
    assert manager.calls == []


def test_prepare_local_source_stays_local_under_remote_policy(tmp_path: Path) -> None:
    """全局是 opensandbox 时，本地目录工作区仍然在本机执行，且不产生绑定行。"""
    service = _service(tmp_path)
    root = tmp_path / "local-dir"
    root.mkdir()
    workspace = service.create_local("local-only", str(root), mode="in_place")
    manager = _RecordingManager(mode="opensandbox")

    target = asyncio.run(sandbox_runtime.prepare(_request_with(service, manager), workspace, "s-1"))

    assert target.mode == "local"
    assert manager.local_calls == [workspace.root_path]
    assert manager.calls == []
    with store.connect(service.db_path) as conn:
        assert store.get_sandbox(conn, workspace.id) is None


def test_prepare_binding_threads_bind_key_and_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """绑定模式：bind_key / tool_workdir / sandbox_state 一个都不能少。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    manager = _RecordingManager()

    converged: list[str] = []

    async def fake_converge(svc: Any, entry: Any, target: Any, session_id: str) -> None:
        del svc, target
        converged.append(f"{entry.bind_key}:{session_id}")

    monkeypatch.setattr(sandbox_runtime, "_converge", fake_converge)
    asyncio.run(sandbox_runtime.prepare(_request_with(service, manager), workspace, "s-1"))

    host, kwargs = manager.calls[0]
    assert host == workspace.root_path
    assert kwargs["bind_key"] == workspace.id
    assert kwargs["binding"] is True
    assert kwargs["sandbox_state"] == sandbox.STATE_NONE
    assert kwargs["tool_workdir"] == sandbox.worktree_path("s-1")
    assert converged == [f"{workspace.id}:s-1"]
    with store.connect(service.db_path) as conn:
        lease = conn.execute(
            "SELECT lease_owner FROM workspace_sandboxes WHERE workspace_id=?",
            (workspace.id,),
        ).fetchone()
    assert lease is not None
    assert lease[0] == ""  # 收敛结束后必须释放，否则别的 worker 永远抢不到


def test_prepare_reports_provisioning_when_lease_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """另一个进程正在收敛：短暂等待后返回 503，不并发再跑一次 seed。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        assert sandbox.claim(conn, workspace.id, owner="other", ttl_seconds=60)
    monkeypatch.setattr(sandbox_runtime, "_LEASE_WAIT_S", 0.0)
    manager = _RecordingManager()

    with pytest.raises(WorkspaceError) as exc:
        asyncio.run(sandbox_runtime.prepare(_request_with(service, manager), workspace, "s-1"))
    assert exc.value.code == "sandbox_provisioning"
    assert manager.calls == []


def test_prepare_recovers_dead_cached_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """缓存句柄探活失败：记 lost、清缓存、按同一 bind_key 重建。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    dead = SimpleNamespace(
        mode="opensandbox",
        sandbox_id="sbx-dead",
        backend=_DeadBackend(),
        tool_workdir=sandbox.REPO_PATH,
    )
    fresh = SimpleNamespace(
        mode="opensandbox",
        sandbox_id="sbx-new",
        backend=None,
        tool_workdir=sandbox.REPO_PATH,
    )
    manager = _SwitchManager([dead, fresh])

    async def fake_converge(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(sandbox_runtime, "_converge", fake_converge)
    target = asyncio.run(sandbox_runtime.prepare(_request_with(service, manager), workspace, "s-1"))

    assert target.sandbox_id == "sbx-new"
    assert len(manager.calls) == 2
    assert manager.calls[1][1]["sandbox_state"] == sandbox.STATE_LOST
    assert manager.closed == [workspace.root_path]
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.state == sandbox.STATE_LOST


def _git_workspace(service: WorkspaceService, repo: Path, name: str = "one") -> Workspace:
    """标成 git 来源并打开 `detected_git`，让工作树逻辑真的走。"""
    workspace = _workspace(service, repo, name)
    with store.connect(service.db_path) as conn:
        conn.execute(
            "UPDATE workspace_repositories SET detected_git=1 WHERE workspace_id=?",
            (workspace.id,),
        )
    return workspace


def _worktree_target(shell: Any, repo: Path) -> Any:
    return SimpleNamespace(
        mode="opensandbox",
        sandbox_id="sbx-1",
        backend=shell,
        tool_workdir=posix(repo),
    )


def test_worktree_cap_reclaims_idle_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """达到上限时，回收最久未用且干净的工作树，再给新会话建树。"""
    service = _service(tmp_path)
    repo = make_repo(tmp_path / "repo")
    workspace = _git_workspace(service, repo)
    shell = Shell()
    monkeypatch.setattr(sandbox, "REPO_PATH", posix(repo))
    monkeypatch.setattr(sandbox, "SESSION_WORKTREE_ROOT", posix(tmp_path / "wt"))
    (tmp_path / "wt").mkdir()
    monkeypatch.setattr(
        sandbox_runtime,
        "load_sandbox",
        lambda: SimpleNamespace(opensandbox=SimpleNamespace(max_session_worktrees=1)),
    )
    target = _worktree_target(shell, repo)

    asyncio.run(sandbox_runtime._ensure_worktree(service, workspace.id, target, "s1"))
    asyncio.run(sandbox_runtime._ensure_worktree(service, workspace.id, target, "s2"))

    with store.connect(service.db_path) as conn:
        active = [row.session_id for row in store.list_worktrees(conn, workspace.id)]
    assert active == ["s2"]


def test_worktree_cap_refuses_when_all_trees_dirty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没有可安全回收的树时拒绝新会话，不静默丢改动。"""
    service = _service(tmp_path)
    repo = make_repo(tmp_path / "repo")
    workspace = _git_workspace(service, repo)
    shell = Shell()
    monkeypatch.setattr(sandbox, "REPO_PATH", posix(repo))
    monkeypatch.setattr(sandbox, "SESSION_WORKTREE_ROOT", posix(tmp_path / "wt"))
    (tmp_path / "wt").mkdir()
    monkeypatch.setattr(
        sandbox_runtime,
        "load_sandbox",
        lambda: SimpleNamespace(opensandbox=SimpleNamespace(max_session_worktrees=1)),
    )
    target = _worktree_target(shell, repo)
    asyncio.run(sandbox_runtime._ensure_worktree(service, workspace.id, target, "s1"))
    (tmp_path / "wt" / sandbox.worktree_name("s1") / "dirty.txt").write_text(
        "x\n", encoding="utf-8"
    )

    with pytest.raises(WorkspaceError) as exc:
        asyncio.run(sandbox_runtime._ensure_worktree(service, workspace.id, target, "s2"))
    assert exc.value.code == "sandbox_worktree_limit"
    with store.connect(service.db_path) as conn:
        active = [row.session_id for row in store.list_worktrees(conn, workspace.id)]
    assert active == ["s1"]


def test_finish_session_syncs_then_removes_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """归档顺序：先回灌成 patch，再移除工作树并标记登记。"""
    service = _service(tmp_path)
    workspace = _git_workspace(service, make_repo(tmp_path / "repo"))
    service.bind_session("s1", workspace.id)
    with store.connect(service.db_path) as conn:
        store.upsert_worktree(
            conn,
            WorkspaceWorktree(
                session_id="s1",
                workspace_id=workspace.id,
                path="/workspace/sessions/wt-1",
                branch="agent/ws-1",
                base_commit="abc",
                created_at=now_iso(),
                last_used_at=now_iso(),
            ),
        )

    calls: list[tuple[str, ...]] = []

    async def fake_sync(
        request: Any, workspace_id: str, *, session_id: str = "", reason: str = ""
    ) -> dict[str, object]:
        del request, workspace_id
        calls.append(("sync", session_id, reason))
        return {"path": "x.patch"}

    async def fake_prepare(request: Any, workspace: Any, session_id: str = "") -> Any:
        del request, workspace
        calls.append(("prepare", session_id))
        return SimpleNamespace(mode="opensandbox", backend=None, sandbox_id="sbx")

    async def fake_remove(*_args: Any, **kwargs: Any) -> None:
        calls.append(("remove", str(kwargs.get("path", ""))))

    monkeypatch.setattr(sandbox_runtime, "sync_workspace", fake_sync)
    monkeypatch.setattr(sandbox_runtime, "prepare", fake_prepare)
    monkeypatch.setattr(sandbox_seed, "remove_worktree", fake_remove)

    asyncio.run(sandbox_runtime.finish_session(_request_with(service, None), "s1"))
    assert calls[0] == ("sync", "s1", "session_archive")
    assert calls[-1][0] == "remove"
    with store.connect(service.db_path) as conn:
        assert store.list_worktrees(conn, workspace.id) == []


def test_prepare_missing_root_is_409(tmp_path: Path) -> None:
    """工作区目录没了：409，而不是「按需建一个空目录再干活」。"""
    from fastapi import HTTPException

    service = _service(tmp_path)
    root = tmp_path / "gone"
    root.mkdir()
    workspace = _workspace(service, root)
    shutil.rmtree(root)  # 用户把目录删了（非 git 目录，Windows 上删得干净）
    manager = _RecordingManager()
    with pytest.raises(HTTPException) as exc:
        asyncio.run(sandbox_runtime.prepare(_request_with(service, manager), workspace, ""))
    assert exc.value.status_code == 409
    assert manager.calls == []


def test_sync_workspace_is_noop_outside_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """local / docker 下没有回灌可言：返回空结果，不写 `last_sync_at`。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))

    async def fake_prepare(*_args: Any, **_kwargs: Any) -> Any:
        return SimpleNamespace(mode="local")

    monkeypatch.setattr(sandbox_runtime, "prepare", fake_prepare)
    result = asyncio.run(
        sandbox_runtime.sync_workspace(_request_with(service, None), workspace.id, reason="manual")
    )
    assert result == {"path": "", "bytes": 0, "truncated": False, "committed": False}


def test_sync_workspace_rejects_unbound_session(tmp_path: Path) -> None:
    """会话 id 决定取哪棵工作树；不属于本工作区就 404，不能读别人的 diff。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    other = _workspace(service, make_repo(tmp_path / "repo2"), "two")
    service.bind_session("s1", other.id)

    with pytest.raises(WorkspaceError) as exc:
        asyncio.run(
            sandbox_runtime.sync_workspace(
                _request_with(service, None), workspace.id, session_id="s1"
            )
        )
    assert exc.value.code == "workspace_not_found"


def test_sync_workspace_records_timestamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """回灌成功要记 `last_sync_at`：前端靠它说「改动什么时候取回来的」。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)

    async def fake_prepare(*_args: Any, **_kwargs: Any) -> Any:
        return SimpleNamespace(mode="opensandbox", backend=None, tool_workdir=sandbox.REPO_PATH)

    async def fake_sync(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        return {"path": "/artifacts/x.patch", "bytes": 12, "truncated": False, "committed": True}

    monkeypatch.setattr(sandbox_runtime, "prepare", fake_prepare)
    monkeypatch.setattr(sandbox_runtime.sandbox_sync, "sync_out", fake_sync)
    result = asyncio.run(
        sandbox_runtime.sync_workspace(_request_with(service, None), workspace.id, reason="run_end")
    )
    assert result["path"] == "/artifacts/x.patch"
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.last_sync_at


def test_sync_workspace_surfaces_unavailable_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """导不出历史要给错误码，不能当成「同步成功、内容为空」。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)

    async def fake_prepare(*_args: Any, **_kwargs: Any) -> Any:
        return SimpleNamespace(mode="opensandbox", backend=None, tool_workdir=sandbox.REPO_PATH)

    async def fake_sync(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        return {
            "path": "",
            "bytes": 0,
            "truncated": False,
            "committed": False,
            "code": "sandbox_history_unavailable",
        }

    monkeypatch.setattr(sandbox_runtime, "prepare", fake_prepare)
    monkeypatch.setattr(sandbox_runtime.sandbox_sync, "sync_out", fake_sync)
    with pytest.raises(WorkspaceError) as exc:
        asyncio.run(
            sandbox_runtime.sync_workspace(
                _request_with(service, None), workspace.id, reason="manual"
            )
        )
    assert exc.value.code == "sandbox_history_unavailable"


def test_rebuild_marks_lost_and_reprovisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """重建：先销毁，再 `epoch+1` 清指纹，然后立刻重播一次。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="old")
        sandbox.mark_seeded(conn, workspace.id, digest="d1", sandbox_id="old")

    order: list[str] = []

    async def fake_destroy(*_args: Any, **_kwargs: Any) -> str:
        order.append("destroy")
        return "destroyed"

    async def fake_prepare(*_args: Any, **_kwargs: Any) -> Any:
        order.append("prepare")
        return SimpleNamespace(mode="opensandbox", sandbox_id="new")

    monkeypatch.setattr(sandbox_runtime, "_destroy_remote", fake_destroy)
    monkeypatch.setattr(sandbox_runtime, "prepare", fake_prepare)
    result = asyncio.run(sandbox_runtime.rebuild(_request_with(service, None), workspace.id))
    assert order == ["destroy", "prepare"]
    # 这里 prepare 是替身，不会收敛；真路径由 `_converge` 把状态推回 ready
    assert result == {"rebuilt": True, "sandbox_id": "new", "state": sandbox.STATE_LOST}
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace.id)
    assert row is not None
    assert row.seed_digest == ""  # 旧指纹必须清掉，否则新沙箱永远不播种


def test_suspend_pauses_and_records_state(tmp_path: Path) -> None:
    """suspend 只 pause + 记状态，不销毁：下一次对话要能接回同一台。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-1")
    manager = _RecordingManager()
    result = asyncio.run(sandbox_runtime.suspend(_request_with(service, manager), workspace.id))
    assert manager.closed == [workspace.root_path]
    assert result["state"] == sandbox.STATE_PAUSED
    assert result["sandbox_id"] == "sbx-1"


def test_ref_of_carries_sandbox_projection(tmp_path: Path) -> None:
    """运行期投影要带上沙箱状态与仓库路径：提示词与详情页都读它。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-1")
    ref = sandbox_runtime.ref_of(service, workspace)
    assert ref.sandbox_state == sandbox.STATE_READY
    assert ref.sandbox_id == "sbx-1"
    assert ref.repo_path == sandbox.REPO_PATH


def test_unknown_workspace_is_404(tmp_path: Path) -> None:
    """不存在的 id：404，而不是静默建一行。"""
    service = _service(tmp_path)
    with pytest.raises(WorkspaceError) as exc:
        sandbox_runtime.workspace_of(service, "ws_nope")
    assert exc.value.code == "workspace_not_found"


def test_destroy_remote_without_id_is_none(tmp_path: Path) -> None:
    """没有 sandbox_id 就不该调销毁：那会变成「按空 id 查一遍」。"""
    service = _service(tmp_path)
    workspace = _workspace(service, make_repo(tmp_path / "repo"))
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
    manager = _RecordingManager()
    outcome = asyncio.run(
        sandbox_runtime._destroy_remote(_request_with(service, manager), service, workspace)
    )
    assert outcome == "none"
    assert manager.closed  # 仍然 close 一次：先让本地句柄失效


def _fake_opensandbox(monkeypatch: pytest.MonkeyPatch, handle_factory: Any) -> None:
    """把 `opensandbox` 换成假包：只实现 `Sandbox.connect()`。"""

    class _Sandbox:
        @staticmethod
        async def connect(**_kwargs: Any) -> Any:
            return handle_factory()

    monkeypatch.setitem(sys.modules, "opensandbox", SimpleNamespace(Sandbox=_Sandbox))


def test_connection_config_maps_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    """连接参数从策略来；凭据只在非空时才带，避免把空串当 key 发出去。"""
    captured: dict[str, Any] = {}

    class _Config:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    monkeypatch.setitem(
        sys.modules, "opensandbox.config.connection", SimpleNamespace(ConnectionConfig=_Config)
    )
    sandbox_lifecycle.connection_config(
        domain="api.example", protocol="https", api_key="k-1", request_timeout_seconds=30
    )
    assert captured["domain"] == "api.example"
    assert captured["api_key"] == "k-1"
    assert captured["request_timeout"] == timedelta(seconds=30)

    captured.clear()
    sandbox_lifecycle.connection_config(
        domain="", protocol="http", api_key="", request_timeout_seconds=0
    )
    assert "api_key" not in captured and "domain" not in captured


def test_destroy_prefers_kill(monkeypatch: pytest.MonkeyPatch) -> None:
    """先试 `kill()`：`close()` 只是 pause，账单不会停。"""
    calls: list[str] = []

    class _Handle:
        async def kill(self) -> None:
            calls.append("kill")

        async def delete(self) -> None:
            calls.append("delete")

    _fake_opensandbox(monkeypatch, _Handle)
    assert asyncio.run(sandbox_lifecycle.destroy("sbx-1", config=None)) == "destroyed"
    assert calls == ["kill"]


def test_destroy_prefers_destroy_when_sdk_provides_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SDK 1.3.0 提供 `destroy()`（= kill + close）：优先用它，一次调用收尾。"""
    calls: list[str] = []

    class _Handle:
        async def destroy(self) -> None:
            calls.append("destroy")

        async def kill(self) -> None:
            calls.append("kill")

    _fake_opensandbox(monkeypatch, _Handle)
    assert asyncio.run(sandbox_lifecycle.destroy("sbx-1", config=None)) == "destroyed"
    assert calls == ["destroy"]


def test_destroy_falls_back_to_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    """`kill()` 不存在 / 失败就试 `delete()`。"""
    calls: list[str] = []

    class _Handle:
        async def kill(self) -> None:
            raise RuntimeError("no kill in this SDK")

        async def delete(self) -> None:
            calls.append("delete")

    _fake_opensandbox(monkeypatch, _Handle)
    assert asyncio.run(sandbox_lifecycle.destroy("sbx-1", config=None)) == "destroyed"
    assert calls == ["delete"]


def test_destroy_reports_unsupported_without_api(monkeypatch: pytest.MonkeyPatch) -> None:
    """SDK 没有销毁能力：如实说 unsupported，由 `deleting` + TTL 兜底。"""
    _fake_opensandbox(monkeypatch, lambda: SimpleNamespace())
    assert asyncio.run(sandbox_lifecycle.destroy("sbx-1", config=None)) == "unsupported"


def test_destroy_reports_failed_when_reconnect_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """平台已回收 / 凭据变了：连不回来按失败记，别假装删掉了。"""

    class _Sandbox:
        @staticmethod
        async def connect(**_kwargs: Any) -> Any:
            raise RuntimeError("sandbox not found")

    monkeypatch.setitem(sys.modules, "opensandbox", SimpleNamespace(Sandbox=_Sandbox))
    assert asyncio.run(sandbox_lifecycle.destroy("sbx-1", config=None)) == "failed"
