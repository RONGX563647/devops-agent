from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devops_agent.workflow import WorkflowService
from devops_agent.workflow.adapters.http import router

app = FastAPI()
app.include_router(router)


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "wf-api.db"
    monkeypatch.setenv("DEVOPS_AGENT_DB_PATH", str(target))
    return target


@pytest.fixture()
def client(db_path: Path) -> Iterator[TestClient]:
    yield TestClient(app)


@pytest.fixture()
def service(db_path: Path) -> WorkflowService:
    return WorkflowService(db_path=db_path)


def _create_task(client: TestClient, title: str = "实现") -> dict[str, object]:
    response = client.post("/api/workflow/tasks", json={"title": title, "priority": "P1"})
    assert response.status_code == 201
    return response.json()


def test_full_lifecycle(client: TestClient, service: WorkflowService) -> None:
    task = _create_task(client)
    task_id = str(task["id"])
    assert task["status"] == "todo"

    moved = client.patch(f"/api/workflow/tasks/{task_id}", json={"status": "doing"})
    assert moved.status_code == 200
    assert moved.json()["status"] == "doing"

    run_response = client.post(
        "/api/workflow/runs",
        json={"task_id": task_id, "pipeline": "team", "agent_key": "agent-a", "input": "做"},
    )
    assert run_response.status_code == 202
    run_id = run_response.json()["id"]

    stage = service.append_stage(str(run_id), "plan")
    service.transition_stage(stage.id, "running")
    service.transition_stage(stage.id, "succeeded", output="done")
    service.append_artifact(str(run_id), stage.id, "report", summary="报告")

    detail = client.get(f"/api/workflow/runs/{run_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["run"]["id"] == run_id
    assert body["stages"][0]["status"] == "succeeded"
    assert body["artifacts"][0]["kind"] == "report"

    gate_stage = service.append_stage(str(run_id), "review")
    service.transition_stage(gate_stage.id, "running")

    approval = client.post(
        f"/api/workflow/runs/{run_id}/approvals", json={"gate": "pr", "stage_id": gate_stage.id}
    )
    assert approval.status_code == 201
    approval_id = approval.json()["id"]
    assert approval.json()["expires_at"] is not None

    decided = client.post(
        f"/api/workflow/approvals/{approval_id}/decision",
        json={"approved": True, "decided_by": "alice", "note": "好的"},
    )
    assert decided.status_code == 200
    assert decided.json()["state"] == "approved"

    duplicate = client.post(
        f"/api/workflow/approvals/{approval_id}/decision",
        json={"approved": False, "decided_by": "bob"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "workflow_approval_decided"


def test_list_tasks_filter(client: TestClient) -> None:
    _create_task(client, "a")
    _create_task(client, "b")
    body = client.get("/api/workflow/tasks").json()
    assert len(body) == 2
    assert client.get("/api/workflow/tasks", params={"status": "done"}).json() == []
    bad = client.get("/api/workflow/tasks", params={"status": "bogus"})
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "workflow_invalid"


def test_illegal_transition_returns_409(client: TestClient) -> None:
    task = _create_task(client)
    response = client.patch(f"/api/workflow/tasks/{task['id']}", json={"status": "done"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "workflow_task_transition_invalid"


def test_missing_task_returns_404(client: TestClient) -> None:
    response = client.patch("/api/workflow/tasks/wft_missing", json={"status": "doing"})
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "workflow_task_not_found"


def test_list_runs_filter(client: TestClient) -> None:
    task = _create_task(client)
    client.post("/api/workflow/runs", json={"task_id": task["id"], "pipeline": "single"})
    assert len(client.get("/api/workflow/runs").json()) == 1
    assert client.get("/api/workflow/runs", params={"task_id": task["id"]}).json() != []
    assert client.get("/api/workflow/runs", params={"task_id": "wft_none"}).json() == []


def test_create_run_missing_task_returns_404(client: TestClient) -> None:
    response = client.post(
        "/api/workflow/runs", json={"task_id": "wft_missing", "pipeline": "goal"}
    )
    assert response.status_code == 404


def test_validation_error_is_422(client: TestClient) -> None:
    assert client.post("/api/workflow/tasks", json={"title": ""}).status_code == 422
    assert client.post("/api/workflow/tasks", json={"title": "   "}).status_code == 422
    assert (
        client.post("/api/workflow/tasks", json={"title": "ok", "priority": "P9"}).status_code
        == 422
    )
    assert client.post("/api/workflow/runs", json={"pipeline": "unknown"}).status_code == 422


def test_run_detail_missing_returns_404(client: TestClient) -> None:
    response = client.get("/api/workflow/runs/wfr_missing")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "workflow_run_not_found"


def test_approval_missing_run_returns_404(client: TestClient) -> None:
    response = client.post("/api/workflow/runs/wfr_missing/approvals", json={"gate": "pr"})
    assert response.status_code == 404


def test_decision_missing_approval_returns_404(client: TestClient) -> None:
    response = client.post(
        "/api/workflow/approvals/wfp_missing/decision",
        json={"approved": True, "decided_by": "alice"},
    )
    assert response.status_code == 404
