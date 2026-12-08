from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from devops_agent.workflow.adapters.http import router


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "projects-api.db"
    monkeypatch.setenv("DEVOPS_AGENT_DB_PATH", str(target))
    return target


@pytest.fixture()
def client(db_path: Path) -> Iterator[httpx.AsyncClient]:
    application = FastAPI()
    application.include_router(router)
    transport = httpx.ASGITransport(app=application)

    async def run() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport, base_url="http://test")

    instance = asyncio.run(run())
    yield instance
    asyncio.run(instance.aclose())


def _call(client: httpx.AsyncClient, method: str, url: str, **kwargs: object) -> httpx.Response:
    return asyncio.run(client.request(method, url, **kwargs))


def test_create_and_read_project(client: httpx.AsyncClient) -> None:
    created = _call(
        client, "POST", "/api/workflow/projects", json={"name": "shop", "repo": "r", "owner": "me"}
    )
    assert created.status_code == 201
    project_id = created.json()["id"]

    fetched = _call(client, "GET", f"/api/workflow/projects/{project_id}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "shop"

    listed = _call(client, "GET", "/api/workflow/projects")
    assert [row["id"] for row in listed.json()] == [project_id]


def test_duplicate_project_is_409(client: httpx.AsyncClient) -> None:
    _call(client, "POST", "/api/workflow/projects", json={"name": "shop"})
    again = _call(client, "POST", "/api/workflow/projects", json={"name": "shop"})
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "workflow_conflict"


def test_missing_project_is_404(client: httpx.AsyncClient) -> None:
    response = _call(client, "GET", "/api/workflow/projects/ghost")
    assert response.status_code == 404


def test_blank_project_name_is_422(client: httpx.AsyncClient) -> None:
    response = _call(client, "POST", "/api/workflow/projects", json={"name": "  "})
    assert response.status_code == 422


def test_service_crud_and_order(client: httpx.AsyncClient) -> None:
    project_id = _call(client, "POST", "/api/workflow/projects", json={"name": "shop"}).json()["id"]

    db = _call(
        client,
        "POST",
        f"/api/workflow/projects/{project_id}/services",
        json={"name": "db", "image": "postgres:16", "ports": [5432]},
    )
    assert db.status_code == 201
    assert db.json()["ports"] == [5432]

    api = _call(
        client,
        "POST",
        f"/api/workflow/projects/{project_id}/services",
        json={"name": "api", "image": "api:1", "depends_on": ["db"], "health_path": "/healthz"},
    )
    assert api.status_code == 201

    services = _call(client, "GET", f"/api/workflow/projects/{project_id}/services").json()
    assert {svc["name"] for svc in services} == {"db", "api"}

    order = _call(client, "GET", f"/api/workflow/projects/{project_id}/order").json()["order"]
    assert order == ["db", "api"]


def test_service_depending_on_unknown_is_404(client: httpx.AsyncClient) -> None:
    project_id = _call(client, "POST", "/api/workflow/projects", json={"name": "shop"}).json()["id"]
    response = _call(
        client,
        "POST",
        f"/api/workflow/projects/{project_id}/services",
        json={"name": "api", "depends_on": ["ghost"]},
    )
    assert response.status_code == 404


def test_delete_service_requires_no_dependents(client: httpx.AsyncClient) -> None:
    project_id = _call(client, "POST", "/api/workflow/projects", json={"name": "shop"}).json()["id"]
    db = _call(
        client, "POST", f"/api/workflow/projects/{project_id}/services", json={"name": "db"}
    ).json()
    _call(
        client,
        "POST",
        f"/api/workflow/projects/{project_id}/services",
        json={"name": "api", "depends_on": ["db"]},
    )

    blocked = _call(client, "DELETE", f"/api/workflow/services/{db['id']}")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "workflow_conflict"


def test_delete_service_succeeds(client: httpx.AsyncClient) -> None:
    project_id = _call(client, "POST", "/api/workflow/projects", json={"name": "shop"}).json()["id"]
    db = _call(
        client, "POST", f"/api/workflow/projects/{project_id}/services", json={"name": "db"}
    ).json()
    deleted = _call(client, "DELETE", f"/api/workflow/services/{db['id']}")
    assert deleted.status_code == 204
    assert _call(client, "GET", f"/api/workflow/projects/{project_id}/services").json() == []
