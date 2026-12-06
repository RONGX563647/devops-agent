"""工作区沙箱端点契约（SPEC-0026 §10）。

端点本身只做三件事：鉴权（`_service`）、委托（`sandbox_runtime`）、错误翻译
（`_fail`）。这里钉的是「翻译」与「顺序」—— 尤其是删除：回灌失败必须 409，
而不是先删了再说。

执行面用替身：`app.state.sandbox_manager` 缺席时 `prepare` 返回 None，正好走
「这个部署没有沙箱」那条真实分支。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devops_agent.app.container import ApplicationContainer
from devops_agent.config import WorkspacePolicy
from devops_agent.workspace import sandbox, store
from devops_agent.workspace.adapters import sandbox_runtime
from devops_agent.workspace.adapters.http import router
from devops_agent.workspace.errors import WorkspaceError
from devops_agent.workspace.service import WorkspaceService


def _client(tmp_path: Path) -> tuple[TestClient, WorkspaceService]:
    service = WorkspaceService(
        WorkspacePolicy(
            enabled=True,
            allow_local_import=True,
            allowed_local_roots=[str(tmp_path)],
        ),
        db_path=tmp_path / "obs.db",
    )
    app = FastAPI()
    ApplicationContainer.install(app, workspace_service=service)
    app.include_router(router)
    return TestClient(app), service


def _workspace(service: WorkspaceService, tmp_path: Path, name: str = "demo") -> str:
    root = tmp_path / name
    root.mkdir()
    return service.create_local(name, str(root), mode="in_place").id


def test_detail_exposes_sandbox_block(tmp_path: Path) -> None:
    """详情页靠这个块决定「显不显示执行沙箱卡片」。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)
    body = client.get(f"/api/workspaces/{workspace_id}").json()
    assert body["sandbox"]["state"] == sandbox.STATE_NONE
    assert body["sandbox"]["bound"] is False
    assert body["sandbox"]["repo_path"] == ""
    # 前端靠 `execution` 决定「代码位置」怎么说、要不要显示沙箱卡片。
    # 本地来源固定 local，不参与沙箱绑定。
    assert body["execution"]["mode"] == "local"
    assert body["execution"]["binding"] is False


def test_detail_execution_is_per_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """同一部署里：本地目录 → local，Git 来源 → 部署的沙箱模式。"""
    from devops_agent.config import SandboxPolicy

    client, service = _client(tmp_path)
    local_id = _workspace(service, tmp_path, "local-one")
    git_id = _workspace(service, tmp_path, "git-one")
    with store.connect(service.db_path) as conn:
        conn.execute(
            "UPDATE workspace_repositories SET source='git' WHERE workspace_id=?",
            (git_id,),
        )
    monkeypatch.setattr(
        "devops_agent.workspace.adapters.http.load_sandbox",
        lambda: SandboxPolicy(mode="opensandbox"),
    )

    local_body = client.get(f"/api/workspaces/{local_id}").json()
    git_body = client.get(f"/api/workspaces/{git_id}").json()
    assert local_body["execution"] == {"mode": "local", "binding": False}
    assert git_body["execution"] == {"mode": "opensandbox", "binding": True}


def test_sync_endpoint_is_noop_without_sandbox(tmp_path: Path) -> None:
    """没有执行面时返回空结果而不是 500：本地部署也会点这个按钮。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)
    resp = client.post(f"/api/workspaces/{workspace_id}/sandbox/sync", json={})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"path": "", "bytes": 0, "truncated": False, "committed": False}


def test_suspend_endpoint_records_paused(tmp_path: Path) -> None:
    """suspend 只记状态：诊断用，下一次对话会 resume 回来。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, store.get_workspace(conn, workspace_id))
        sandbox.record_state(conn, workspace_id, sandbox.STATE_READY, sandbox_id="sbx-1")
    resp = client.post(f"/api/workspaces/{workspace_id}/sandbox/suspend")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == sandbox.STATE_PAUSED
    assert resp.json()["sandbox_id"] == "sbx-1"


def test_rebuild_endpoint_marks_lost(tmp_path: Path) -> None:
    """rebuild 之后绑定行必须进 `lost`：下一次对话据此重播 seed。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)
    with store.connect(service.db_path) as conn:
        sandbox.ensure_row(conn, store.get_workspace(conn, workspace_id))
        sandbox.record_state(conn, workspace_id, sandbox.STATE_READY, sandbox_id="sbx-1")
    resp = client.post(f"/api/workspaces/{workspace_id}/sandbox/rebuild")
    assert resp.status_code == 200, resp.text
    assert resp.json()["rebuilt"] is True
    with store.connect(service.db_path) as conn:
        row = store.get_sandbox(conn, workspace_id)
    assert row is not None
    assert row.epoch == 1
    assert row.seed_digest == ""


def test_delete_runs_pre_delete_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """删除必须走 `pre_delete`：先把改动取回来，再删登记与宿主目录。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)
    called: list[str] = []

    async def fake_pre_delete(request: Any, target: str) -> dict[str, object]:
        del request
        called.append(target)
        return {"synced": None, "destroyed": "none"}

    monkeypatch.setattr(sandbox_runtime, "pre_delete", fake_pre_delete)
    resp = client.delete(f"/api/workspaces/{workspace_id}")
    assert resp.status_code == 200, resp.text
    assert called == [workspace_id]


def test_delete_preflight_blocks_before_touching_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """仍有会话绑定时，先 409，绝不先销毁沙箱。

    这是「先销毁再校验」的直接回归：旧顺序下 pre_delete 已经跑了，用户拿到的
    却是一个沙箱没了、工作区还在的半成品。
    """
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)
    service.bind_session("s1", workspace_id)
    called: list[str] = []

    async def fake_pre_delete(request: Any, target: str) -> dict[str, object]:
        del request
        called.append(target)
        return {"synced": None, "destroyed": "none"}

    monkeypatch.setattr(sandbox_runtime, "pre_delete", fake_pre_delete)
    resp = client.delete(f"/api/workspaces/{workspace_id}")
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "workspace_in_use"
    assert called == []


def test_archive_session_runs_finish_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """归档前必须走 `finish_session`：先回灌 patch 再移除工作树。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)
    service.bind_session("s1", workspace_id)
    called: list[str] = []

    async def fake_finish(request: Any, session_id: str) -> None:
        del request
        called.append(session_id)

    monkeypatch.setattr(sandbox_runtime, "finish_session", fake_finish)
    resp = client.patch("/api/workspaces/sessions/s1", json={"archived": True})
    assert resp.status_code == 200, resp.text
    assert called == ["s1"]


def test_sync_conflict_is_409(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """回灌失败 → 409 `sandbox_sync_conflict`，宿主目录原封不动。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)

    async def conflict(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        raise WorkspaceError("sandbox_sync_conflict", "沙箱里还有未回灌的改动")

    monkeypatch.setattr(sandbox_runtime, "pre_delete", conflict)
    resp = client.delete(f"/api/workspaces/{workspace_id}")
    assert resp.status_code == 409
    assert resp.json()["detail"] == "sandbox_sync_conflict"


def test_seed_secret_detail_is_structured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`paths` 必须到前端：只给一句错误码，用户不知道该删哪个文件。"""
    client, service = _client(tmp_path)
    workspace_id = _workspace(service, tmp_path)

    async def reject(*_args: Any, **_kwargs: Any) -> dict[str, object]:
        raise WorkspaceError(
            "sandbox_seed_contains_secret", "仓库里有已提交的敏感文件", paths=[".env"]
        )

    monkeypatch.setattr(sandbox_runtime, "rebuild", reject)
    resp = client.post(f"/api/workspaces/{workspace_id}/sandbox/rebuild")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["code"] == "sandbox_seed_contains_secret"
    assert detail["paths"] == [".env"]
