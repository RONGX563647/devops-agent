"""回灌 patch 的取用闭环（SPEC-0026 §6.3）。

只钉四件事：列表能区分截断文件；apply 先 check 再落盘；冲突返回 409；
prune 只删超过保留期的文件。全部用真实 git，不 mock 子进程。
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devops_agent.app.container import ApplicationContainer
from devops_agent.config import WorkspacePolicy
from devops_agent.workspace import errors, git
from devops_agent.workspace.adapters.http import router
from devops_agent.workspace.service import WorkspaceService
from tests.unit.sandbox_kit import make_repo


def _service(tmp_path: Path) -> WorkspaceService:
    return WorkspaceService(
        WorkspacePolicy(
            enabled=True,
            allow_local_import=True,
            allowed_local_roots=[str(tmp_path)],
        ),
        db_path=tmp_path / "obs.db",
    )


@pytest.fixture(autouse=True)
def _artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "artifacts"

    def fake(workspace_id: str) -> Path:
        path = root / workspace_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr(git, "artifacts_dir", fake)
    return root


def _patch_for(repo: Path, workspace_id: str, name: str = "manual-s1.patch") -> Path:
    """改一个已跟踪文件生成 patch，再把宿主恢复到原状。"""
    (repo / "README.md").write_text("changed\n", encoding="utf-8", newline="\n")
    # sandbox_kit.git 会 strip 输出，patch 少一个换行就会 corrupt；这里取原始 stdout。
    body = subprocess.run(
        ["git", "-C", str(repo), "diff"], capture_output=True, text=True, check=True
    ).stdout
    (repo / "README.md").write_text("seed\n", encoding="utf-8", newline="\n")
    patch = git.artifacts_dir(workspace_id) / name
    patch.write_text(body, encoding="utf-8", newline="")
    return patch


def test_list_marks_partial_files(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    service = _service(tmp_path)
    workspace = service.create_local("demo", str(repo), mode="in_place")
    partial = git.artifacts_dir(workspace.id) / "x.patch.partial"
    partial.write_text("# truncated\n", encoding="utf-8")

    items = service.list_patches(workspace.id)
    assert [item["name"] for item in items] == ["x.patch.partial"]
    assert items[0]["partial"] is True


def test_apply_patch_writes_after_check(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    service = _service(tmp_path)
    workspace = service.create_local("demo", str(repo), mode="in_place")
    patch = _patch_for(repo, workspace.id)

    result = service.apply_patch(workspace.id, patch.name)
    assert result["applied"] is True
    assert (repo / "README.md").read_text(encoding="utf-8") == "changed\n"


def test_apply_conflict_does_not_write(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    service = _service(tmp_path)
    workspace = service.create_local("demo", str(repo), mode="in_place")
    patch = _patch_for(repo, workspace.id)
    (repo / "README.md").write_text("different\n", encoding="utf-8", newline="\n")

    with pytest.raises(errors.WorkspaceError) as exc:
        service.apply_patch(workspace.id, patch.name)
    assert exc.value.code == errors.SANDBOX_PATCH_CONFLICT
    assert (repo / "README.md").read_text(encoding="utf-8") == "different\n"


def test_partial_patch_is_rejected(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    service = _service(tmp_path)
    workspace = service.create_local("demo", str(repo), mode="in_place")
    (git.artifacts_dir(workspace.id) / "x.patch.partial").write_text(
        "# truncated\n", encoding="utf-8"
    )
    with pytest.raises(errors.WorkspaceError) as exc:
        service.apply_patch(workspace.id, "x.patch.partial")
    assert exc.value.code == errors.SANDBOX_PATCH_PARTIAL


def test_path_traversal_is_not_found(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    service = _service(tmp_path)
    workspace = service.create_local("demo", str(repo), mode="in_place")
    with pytest.raises(errors.WorkspaceError) as exc:
        service.apply_patch(workspace.id, "../outside.patch")
    assert exc.value.code == errors.SANDBOX_PATCH_NOT_FOUND


def test_prune_only_removes_old_patches(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    service = _service(tmp_path)
    workspace = service.create_local("demo", str(repo), mode="in_place")
    directory = git.artifacts_dir(workspace.id)
    old = directory / "old.patch"
    new = directory / "new.patch"
    old.write_text("old\n", encoding="utf-8")
    new.write_text("new\n", encoding="utf-8")
    past = time.time() - 40 * 86400
    os.utime(old, (past, past))

    removed = service.prune_patches(workspace.id, older_than_days=30)
    assert removed == ["old.patch"]
    assert new.exists()
    assert not old.exists()


def test_artifacts_endpoints(tmp_path: Path) -> None:
    service = _service(tmp_path)
    app = FastAPI()
    ApplicationContainer.install(app, workspace_service=service)
    app.include_router(router)
    client = TestClient(app)
    repo = make_repo(tmp_path / "repo")
    workspace = service.create_local("demo", str(repo), mode="in_place")
    patch = _patch_for(repo, workspace.id)

    listed = client.get(f"/api/workspaces/{workspace.id}/artifacts")
    assert listed.status_code == 200
    assert [item["name"] for item in listed.json()["items"]] == [patch.name]

    applied = client.post(f"/api/workspaces/{workspace.id}/artifacts/{patch.name}/apply")
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"] is True

    pruned = client.delete(f"/api/workspaces/{workspace.id}/artifacts?older_than_days=1")
    assert pruned.status_code == 200
    assert pruned.json()["removed"] == []
