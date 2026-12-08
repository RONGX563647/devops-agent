from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devops_agent.workflow.adapters.http import router

app = FastAPI()
app.include_router(router)


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "delivery-api.db"
    monkeypatch.setenv("DEVOPS_AGENT_DB_PATH", str(target))
    return target


@pytest.fixture()
def client(db_path: Path) -> Iterator[TestClient]:
    yield TestClient(app)


def _create_project(client: TestClient, name: str = "demo") -> dict[str, object]:
    response = client.post("/api/workflow/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()


def _create_deployment(
    client: TestClient, project_id: str, env: str = "test", **extra: object
) -> dict[str, object]:
    response = client.post(
        "/api/workflow/deployments",
        json={"project_id": project_id, "env": env, **extra},
    )
    assert response.status_code == 201
    return response.json()


def _drive_to_succeeded(client: TestClient, deployment_id: str) -> dict[str, object]:
    for status in ("building", "deploying", "verifying", "succeeded"):
        response = client.post(
            f"/api/workflow/deployments/{deployment_id}/transition", json={"status": status}
        )
        assert response.status_code == 200
    return response.json()


def test_project_and_service_routes(client: TestClient) -> None:
    project = _create_project(client)
    project_id = str(project["id"])
    assert project["branch"] == "main"

    listed = client.get("/api/workflow/projects")
    assert listed.status_code == 200
    assert listed.json()[0]["service_count"] == 0

    created = client.post(
        f"/api/workflow/projects/{project_id}/services",
        json={"name": "api", "image": "registry/api:1", "ports": [8080], "env": {"MODE": "test"}},
    )
    assert created.status_code == 201
    assert created.json()["ports"] == [8080]
    assert created.json()["env"] == {"MODE": "test"}

    detail = client.get(f"/api/workflow/projects/{project_id}")
    assert detail.status_code == 200
    assert [row["name"] for row in detail.json()["services"]] == ["api"]

    services = client.get(f"/api/workflow/projects/{project_id}/services")
    assert services.status_code == 200
    assert services.json()[0]["health_path"] == "/health"

    assert client.get("/api/workflow/projects").json()[0]["service_count"] == 1


def test_duplicate_project_returns_409(client: TestClient) -> None:
    _create_project(client)
    duplicate = client.post("/api/workflow/projects", json={"name": "demo"})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "workflow_project_duplicate"


def test_duplicate_service_returns_409(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    body = {"name": "api"}
    assert (
        client.post(f"/api/workflow/projects/{project_id}/services", json=body).status_code == 201
    )
    duplicate = client.post(f"/api/workflow/projects/{project_id}/services", json=body)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "workflow_service_duplicate"


@pytest.mark.parametrize(
    "body",
    [
        {"name": "api", "health_path": "healthz"},
        {"name": "api", "ports": [0]},
        {"name": "api", "ports": [70000]},
    ],
)
def test_invalid_service_body_returns_422(client: TestClient, body: dict[str, object]) -> None:
    project_id = str(_create_project(client)["id"])
    response = client.post(f"/api/workflow/projects/{project_id}/services", json=body)
    assert response.status_code == 422


def test_missing_project_returns_404(client: TestClient) -> None:
    assert client.get("/api/workflow/projects/wfpr_missing").status_code == 404
    assert (
        client.post(
            "/api/workflow/deployments", json={"project_id": "wfpr_missing", "env": "test"}
        ).status_code
        == 404
    )


def test_prod_deployment_awaits_approval(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    deployment = _create_deployment(client, project_id, "prod", version="2.0")
    assert deployment["status"] == "awaiting_confirm"
    approval_id = str(deployment["approval_id"])
    assert approval_id.startswith("wfp_")

    decided = client.post(
        f"/api/workflow/approvals/{approval_id}/decision",
        json={"approved": True, "decided_by": "alice"},
    )
    assert decided.status_code == 200
    assert decided.json()["state"] == "approved"

    running = client.post(
        f"/api/workflow/deployments/{deployment['id']}/transition", json={"status": "building"}
    )
    assert running.status_code == 200
    assert running.json()["status"] == "building"


def test_deployment_detail_and_listing(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    client.post(f"/api/workflow/projects/{project_id}/services", json={"name": "api"})
    deployment = _create_deployment(client, project_id, "test", version="1.0")
    done = _drive_to_succeeded(client, str(deployment["id"]))
    assert done["status"] == "succeeded"

    detail = client.get(f"/api/workflow/deployments/{deployment['id']}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["project"]["id"] == project_id
    assert [row["name"] for row in payload["services"]] == ["api"]
    assert payload["verify"] == {}
    assert payload["rollback_target"] is None

    listed = client.get(f"/api/workflow/deployments?project_id={project_id}&env=test")
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [deployment["id"]]


def test_invalid_listing_filters_rejected(client: TestClient) -> None:
    assert client.get("/api/workflow/deployments?env=staging").status_code == 422
    assert client.get("/api/workflow/deployments?status=bogus").status_code == 422


def test_illegal_transition_returns_409(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    deployment = _create_deployment(client, project_id)
    response = client.post(
        f"/api/workflow/deployments/{deployment['id']}/transition", json={"status": "succeeded"}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "workflow_deploy_transition_invalid"


def test_rollback_route_creates_linked_deployment(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    first = _create_deployment(client, project_id, version="1.0", commit_sha="c1")
    _drive_to_succeeded(client, str(first["id"]))
    second = _create_deployment(client, project_id, version="1.1", commit_sha="c2")
    _drive_to_succeeded(client, str(second["id"]))

    response = client.post(
        f"/api/workflow/deployments/{second['id']}/rollback", json={"operator": "alice"}
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["rollback_of"] == second["id"]
    assert payload["rollback_point"] == first["id"]
    assert payload["status"] == "queued"

    updated = client.get(f"/api/workflow/deployments/{second['id']}")
    assert updated.json()["deployment"]["status"] == "rolling_back"


def test_rollback_without_point_returns_409(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    first = _create_deployment(client, project_id)
    _drive_to_succeeded(client, str(first["id"]))
    response = client.post(
        f"/api/workflow/deployments/{first['id']}/rollback", json={"operator": "alice"}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "workflow_rollback_unavailable"


class _StubRunner:
    def verify(self, url: str, *, attempts: int = 3, timeout_s: float = 2.0) -> dict[str, object]:
        return {"ok": True, "attempts": 1, "status_code": 200, "note": url}


def test_verify_route_writes_back_report(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    deployment = _create_deployment(client, project_id)
    app.state.deployment_runner = _StubRunner()
    try:
        response = client.post(
            f"/api/workflow/deployments/{deployment['id']}/verify",
            json={"url": "http://127.0.0.1:9/health"},
        )
    finally:
        del app.state.deployment_runner
    assert response.status_code == 200
    assert response.json()["verify"]["ok"] is True

    stored = client.get(f"/api/workflow/deployments/{deployment['id']}").json()
    assert stored["deployment"]["verify"]["ok"] is True


def test_verify_route_rejects_remote_target(client: TestClient) -> None:
    project_id = str(_create_project(client)["id"])
    deployment = _create_deployment(client, project_id)
    response = client.post(
        f"/api/workflow/deployments/{deployment['id']}/verify",
        json={"url": "http://example.com/health"},
    )
    assert response.status_code == 200
    assert response.json()["verify"]["ok"] is False
    assert response.json()["verify"]["note"] == "probe_target_not_allowed"
