"""工作区 ↔ 沙箱绑定验收（SPEC-0026 §4/§5/§12）。

这里钉的是**库层面的不变量**，不是「代码跑得通」：

- 1:1 由主键保证，不靠应用层自觉（第二行插不进去）；
- `bind_key` 从路径哈希换成 `ws_xxx`，但老记录必须还能被 attach 一次；
- 状态机每一步的副作用（`lost` 要 `epoch+1` 且清指纹，`ready` 才写 `seeded_at`）；
- 指纹不落库就等于每轮重播 seed —— `mark_seeded` 的独立存在就是为了这件事。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from devops_agent.config import WorkspacePolicy
from devops_agent.workspace import sandbox, store
from devops_agent.workspace.models import (
    Workspace,
    WorkspaceSandbox,
    WorkspaceWorktree,
    now_iso,
)
from devops_agent.workspace.service import WorkspaceService


def _service(tmp_path: Path) -> WorkspaceService:
    return WorkspaceService(
        WorkspacePolicy(
            enabled=True,
            allow_local_import=True,
            allowed_local_roots=[str(tmp_path)],
        ),
        db_path=tmp_path / "obs.db",
    )


def _workspace(service: WorkspaceService, tmp_path: Path, name: str = "one") -> Workspace:
    root = tmp_path / name
    root.mkdir()
    return service.create_local(name, str(root), mode="in_place")


def test_bind_key_shape(tmp_path: Path) -> None:
    """新键就是工作区 id：`ws_` + 12 位小写 base32，且能进 metadata。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    key = sandbox.bind_key_for(workspace)
    assert key == workspace.id
    assert re.fullmatch(r"ws_[a-z2-7]{12}", key)
    # 沙箱 metadata 的值有长度与字符集限制，不靠「看着没问题」
    assert 1 <= len(key) <= 64
    assert key.replace("_", "").isalnum()


def test_legacy_bind_key_is_stable_and_path_derived(tmp_path: Path) -> None:
    """旧键 = 路径哈希；同路径同键，不同路径不同键（老沙箱能被找回来一次）。"""
    service = _service(tmp_path)
    one = _workspace(service, tmp_path, "one")
    two = _workspace(service, tmp_path, "two")
    legacy = sandbox.legacy_bind_key(one.root_path)
    assert legacy.startswith("devops-agent-")
    assert len(legacy) == len("devops-agent-") + 16
    assert legacy == sandbox.legacy_bind_key(one.root_path)
    assert legacy != sandbox.legacy_bind_key(two.root_path)


def test_lease_is_exclusive_and_expires(tmp_path: Path) -> None:
    """跨进程租约：别人拿着时抢不到，同一 owner 可续租，过期后可抢。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        assert sandbox.claim(conn, workspace.id, owner="a", ttl_seconds=60) is True
        assert sandbox.claim(conn, workspace.id, owner="b", ttl_seconds=60) is False
        assert sandbox.claim(conn, workspace.id, owner="a", ttl_seconds=60) is True
        sandbox.release(conn, workspace.id, owner="a")
        assert sandbox.claim(conn, workspace.id, owner="b", ttl_seconds=60) is True
        # 进程崩溃：finally 没跑到，靠 lease_until 过期解锁
        conn.execute(
            "UPDATE workspace_sandboxes SET lease_until='2000-01-01T00:00:00+00:00' "
            "WHERE workspace_id=?",
            (workspace.id,),
        )
        assert sandbox.claim(conn, workspace.id, owner="c", ttl_seconds=60) is True


def test_worktree_registry_and_lost_clears_active_rows(tmp_path: Path) -> None:
    """沙箱丢失时旧工作树随实例消失：登记必须一并标记移除。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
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
        assert [row.session_id for row in store.list_worktrees(conn, workspace.id)] == ["s1"]
        store.touch_worktree(conn, "s1")
        sandbox.mark_lost(conn, workspace.id, reason="probe_failed")
        assert store.list_worktrees(conn, workspace.id) == []
        assert len(store.list_worktrees(conn, workspace.id, active_only=False)) == 1


def test_counts_include_leases_and_worktrees(tmp_path: Path) -> None:
    """/health 的计数要覆盖租约与工作树，而不只是绑定行。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        assert sandbox.claim(conn, workspace.id, owner="a", ttl_seconds=60) is True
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
        payload = sandbox.counts(conn)
    assert payload["leased_workspaces"] == 1
    assert payload["worktrees_active"] == 1


def test_legacy_hash_attach_once_then_new_key(tmp_path: Path) -> None:
    """老记录（`bind_key` 为空）先按旧键 attach，写回后不再变；新记录直接用 id。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        store.insert_sandbox(
            conn, WorkspaceSandbox(workspace_id=workspace.id, updated_at=now_iso())
        )
        migrated = sandbox.ensure_row(conn, workspace, prefer_legacy=True)
        assert migrated.bind_key == sandbox.legacy_bind_key(workspace.root_path)
        # 老沙箱里本来就没有代码：写回时顺手清指纹，强制重播一次
        assert migrated.seed_digest == ""
        again = sandbox.ensure_row(conn, workspace, prefer_legacy=True)
        assert again.bind_key == migrated.bind_key

    fresh = _workspace(service, tmp_path, "fresh")
    with store.connect(service.db_path) as conn:
        row = sandbox.ensure_row(conn, fresh, image="img:1")
        assert row.bind_key == fresh.id
        assert row.state == sandbox.STATE_NONE
        assert row.image == "img:1"


def test_binding_is_1to1(tmp_path: Path) -> None:
    """同一工作区的第二行插不进去（主键），`ensure_row` 也只会复用。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        first = sandbox.ensure_row(conn, workspace)
        with pytest.raises(sqlite3.IntegrityError):
            store.insert_sandbox(
                conn, WorkspaceSandbox(workspace_id=workspace.id, updated_at=now_iso())
            )
        sandbox.ensure_row(conn, workspace)
        assert len(store.list_sandboxes(conn)) == 1
        assert store.get_sandbox(conn, workspace.id) == first


def test_bind_key_is_partially_unique(tmp_path: Path) -> None:
    """`bind_key` 唯一索引只约束非空值：空键可以有多行（还没绑定过）。"""
    service = _service(tmp_path)
    one = _workspace(service, tmp_path, "one")
    two = _workspace(service, tmp_path, "two")
    three = _workspace(service, tmp_path, "three")
    four = _workspace(service, tmp_path, "four")
    with store.connect(service.db_path) as conn:
        store.insert_sandbox(
            conn, WorkspaceSandbox(workspace_id=one.id, bind_key="dup", updated_at=now_iso())
        )
        with pytest.raises(sqlite3.IntegrityError):
            store.insert_sandbox(
                conn, WorkspaceSandbox(workspace_id=two.id, bind_key="dup", updated_at=now_iso())
            )
        for workspace in (three, four):
            store.insert_sandbox(
                conn, WorkspaceSandbox(workspace_id=workspace.id, bind_key="", updated_at=now_iso())
            )
        assert len(store.list_sandboxes(conn)) == 3


def test_state_machine_edges(tmp_path: Path) -> None:
    """`none → ready ⇄ paused`、`lost` 要 `epoch+1` 清指纹、`deleting` 记原因。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        row = sandbox.ensure_row(conn, workspace)
        assert row.state == sandbox.STATE_NONE
        assert row.bounded is False

        ready = sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-1")
        assert ready.state == sandbox.STATE_READY
        assert ready.bounded is True
        assert ready.seeded_at  # ready 才写播种时间

        seeded = sandbox.mark_seeded(conn, workspace.id, digest="d1", sandbox_id="sbx-1")
        assert seeded.seed_digest == "d1"
        # 指纹不动状态机：seed 成功不等于「收敛完成」
        assert seeded.state == sandbox.STATE_READY

        paused = sandbox.record_state(conn, workspace.id, sandbox.STATE_PAUSED)
        assert paused.state == sandbox.STATE_PAUSED
        assert paused.seed_digest == "d1"  # pause 不该丢指纹，否则 resume 就重播

        lost = sandbox.mark_lost(conn, workspace.id, reason="ttl")
        assert lost.state == sandbox.STATE_LOST
        assert lost.epoch == 1
        assert lost.seed_digest == ""
        assert lost.sandbox_id == ""
        assert lost.error_code == "ttl"
        assert sandbox.mark_lost(conn, workspace.id).epoch == 2

        deleting = sandbox.mark_deleting(conn, workspace.id, reason="sandbox_destroyed")
        assert deleting.state == sandbox.STATE_DELETING
        assert deleting.error_code == "sandbox_destroyed"


def test_ready_clears_previous_error_code(tmp_path: Path) -> None:
    """成功路径要清掉上一次的原因码，否则界面永远挂着旧的失败原因。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        failed = sandbox.record_state(
            conn, workspace.id, sandbox.STATE_READY, error_code="sandbox_seed_too_large"
        )
        assert failed.error_code == "sandbox_seed_too_large"
        ok = sandbox.record_state(conn, workspace.id, sandbox.STATE_READY)
        assert ok.error_code == ""


def test_summary_and_repo_path(tmp_path: Path) -> None:
    """详情里的 `sandbox` 块必须字段齐全：`none` 与「没有沙箱」是两件事。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    empty = sandbox.summary(workspace, None)
    assert empty["state"] == sandbox.STATE_NONE
    assert empty["bound"] is False
    assert empty["repo_path"] == ""
    assert set(empty) == {
        "state",
        "bound",
        "sandbox_id",
        "image",
        "epoch",
        "bind_key",
        "repo_path",
        "seeded_at",
        "last_sync_at",
        "error_code",
    }
    row = WorkspaceSandbox(
        workspace_id=workspace.id,
        sandbox_id="sbx-9",
        bind_key=workspace.id,
        state=sandbox.STATE_READY,
        image="img:2",
        epoch=2,
        updated_at=now_iso(),
    )
    full = sandbox.summary(workspace, row)
    assert full["bound"] is True
    assert full["repo_path"] == sandbox.REPO_PATH
    assert full["epoch"] == 2
    assert sandbox.repo_path_of(row) == sandbox.REPO_PATH
    assert sandbox.repo_path_of(None) == ""
    assert sandbox.repo_path_of(WorkspaceSandbox(workspace_id=workspace.id)) == ""


def test_counts_and_health(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`/health.sandbox` 的计数与「关了绑定却还在 opensandbox」的不一致标记。"""
    service = _service(tmp_path)
    one = _workspace(service, tmp_path, "one")
    two = _workspace(service, tmp_path, "two")
    three = _workspace(service, tmp_path, "three")
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, one)
        sandbox.record_state(conn, one.id, sandbox.STATE_READY, sandbox_id="a")
        sandbox.ensure_row(conn, two)
        sandbox.mark_lost(conn, two.id)
        sandbox.ensure_row(conn, three)
        sandbox.mark_deleting(conn, three.id)
        counts = sandbox.counts(conn)
    assert counts["bound_workspaces"] == 3  # lost / deleting 也算「有沙箱」，只是要重建
    assert counts["lost_workspaces"] == 1
    assert counts["orphan_risk"] is True

    original = store.connect
    monkeypatch.setattr(
        store,
        "connect",
        lambda db_path=None: original(service.db_path),  # noqa: ARG005
    )
    payload = sandbox.health(True, "opensandbox")
    assert payload["enabled"] is True
    assert payload["config_inconsistent"] is False
    assert payload["bound_workspaces"] == 3
    assert sandbox.health(False, "opensandbox")["config_inconsistent"] is True
    assert sandbox.health(False, "local")["config_inconsistent"] is False


def test_health_degrades_when_table_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """表还没建 / 库不可读时只降级这一段计数，不能让 `/health` 500。"""

    def boom(*_args: object, **_kwargs: object) -> object:
        raise sqlite3.OperationalError("no such table: workspace_sandboxes")

    monkeypatch.setattr(store, "connect", boom)
    payload = sandbox.health(True, "auto")
    assert payload["enabled"] is True
    assert payload["bound_workspaces"] == 0
    assert payload["orphan_risk"] is False


def test_worktree_layout_is_collision_resistant() -> None:
    """会话目录名取 `sha256` 前 8 位：截前缀会在同区多会话时互相覆盖。"""
    names = {sandbox.worktree_name(f"session-{index}") for index in range(40)}
    assert len(names) == 40
    one = sandbox.worktree_name("session-1")
    assert one.startswith("wt-")
    assert len(one) == len("wt-") + 8
    assert sandbox.worktree_path("session-1") == f"{sandbox.SESSION_WORKTREE_ROOT}/{one}"
    branch = sandbox.branch_name("ws_abc123def45", "session-1")
    assert branch == f"agent/ws_abc123def45-{one[3:]}"
    # 分支名同时是 git ref：不能出现空格 / 冒号 / 连续斜杠
    assert re.fullmatch(r"agent/ws_[a-z0-9]+-[0-9a-f]{8}", branch)


def test_detail_exposes_sandbox_block(tmp_path: Path) -> None:
    """详情接口带上 `sandbox` 块；没有绑定行时是 `none` 空壳而不是缺字段。"""
    service = _service(tmp_path)
    workspace = _workspace(service, tmp_path)
    detail = service.detail(workspace.id)
    assert detail["sandbox"]["state"] == sandbox.STATE_NONE
    assert detail["sandbox"]["bound"] is False
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, workspace)
        sandbox.record_state(conn, workspace.id, sandbox.STATE_READY, sandbox_id="sbx-7")
    bound = service.detail(workspace.id)
    assert bound["sandbox"]["state"] == sandbox.STATE_READY
    assert bound["sandbox"]["sandbox_id"] == "sbx-7"
    assert bound["sandbox"]["repo_path"] == sandbox.REPO_PATH
