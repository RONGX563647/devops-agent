from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent.workflow.models import WorkflowError
from devops_agent.workflow.project import ProjectService


@pytest.fixture()
def service(tmp_path: Path) -> ProjectService:
    return ProjectService(tmp_path / "projects.db")


def test_create_and_get_project(service: ProjectService) -> None:
    project = service.create("shop", repo_url="git@x:shop.git", branch="dev", owner="lrx")
    assert project.name == "shop"
    assert project.repo == "git@x:shop.git"
    assert project.branch == "dev"
    assert service.get(project.id).id == project.id


def test_project_name_is_unique(service: ProjectService) -> None:
    service.create("shop")
    with pytest.raises(WorkflowError) as excinfo:
        service.create("shop")
    assert excinfo.value.status_code == 409


def test_project_name_required(service: ProjectService) -> None:
    with pytest.raises(WorkflowError) as excinfo:
        service.create("   ")
    assert excinfo.value.status_code == 422


def test_missing_project_is_404(service: ProjectService) -> None:
    with pytest.raises(WorkflowError) as excinfo:
        service.get("nope")
    assert excinfo.value.status_code == 404


def test_add_service_roundtrip(service: ProjectService) -> None:
    project = service.create("shop")
    service.add_service(
        project.id,
        "api",
        image="api:1",
        ports=[8080],
        health_path="/healthz",
        env={"MODE": "prod"},
    )
    [api] = service.services(project.id)
    assert api.image == "api:1"
    assert api.ports == (8080,)
    assert api.health_path == "/healthz"
    assert api.env == {"MODE": "prod"}


def test_service_requires_existing_project(service: ProjectService) -> None:
    with pytest.raises(WorkflowError) as excinfo:
        service.add_service("ghost", "api")
    assert excinfo.value.status_code == 404


def test_service_name_unique_within_project(service: ProjectService) -> None:
    project = service.create("shop")
    service.add_service(project.id, "api")
    with pytest.raises(WorkflowError) as excinfo:
        service.add_service(project.id, "api")
    assert excinfo.value.status_code == 409


def test_invalid_port_rejected(service: ProjectService) -> None:
    project = service.create("shop")
    with pytest.raises(WorkflowError) as excinfo:
        service.add_service(project.id, "api", ports=[70000])
    assert excinfo.value.status_code == 422


def test_service_cannot_depend_on_itself(service: ProjectService) -> None:
    project = service.create("shop")
    with pytest.raises(WorkflowError) as excinfo:
        service.add_service(project.id, "api", depends_on=["api"])
    assert excinfo.value.status_code == 422


def test_unknown_dependency_rejected(service: ProjectService) -> None:
    project = service.create("shop")
    with pytest.raises(WorkflowError) as excinfo:
        service.add_service(project.id, "api", depends_on=["db"])
    assert excinfo.value.status_code == 404


def test_service_order_puts_dependencies_first(service: ProjectService) -> None:
    project = service.create("shop")
    service.add_service(project.id, "db")
    service.add_service(project.id, "cache")
    service.add_service(project.id, "api", depends_on=["db", "cache"])
    service.add_service(project.id, "web", depends_on=["api"])
    order = service.service_order(project.id)
    assert order.index("db") < order.index("api")
    assert order.index("cache") < order.index("api")
    assert order.index("api") < order.index("web")


def test_service_order_detects_cycle(service: ProjectService) -> None:
    project = service.create("shop")
    service.add_service(project.id, "a")
    service.add_service(project.id, "b", depends_on=["a"])
    with pytest.raises(WorkflowError) as excinfo:
        service.add_service(project.id, "c", depends_on=["c"])
    assert excinfo.value.status_code == 422


def test_remove_service_blocks_when_depended_on(service: ProjectService) -> None:
    project = service.create("shop")
    db = service.add_service(project.id, "db")
    service.add_service(project.id, "api", depends_on=["db"])
    with pytest.raises(WorkflowError) as excinfo:
        service.remove_service(db.id)
    assert excinfo.value.status_code == 409


def test_remove_service_succeeds_when_unreferenced(service: ProjectService) -> None:
    project = service.create("shop")
    db = service.add_service(project.id, "db")
    assert service.remove_service(db.id) is True
    assert service.services(project.id) == []


def test_remove_missing_service_is_404(service: ProjectService) -> None:
    with pytest.raises(WorkflowError) as excinfo:
        service.remove_service("ghost")
    assert excinfo.value.status_code == 404
