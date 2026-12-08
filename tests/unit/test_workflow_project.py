from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent.workflow import ProjectService, WorkflowError, WorkflowService


@pytest.fixture()
def projects(tmp_path: Path) -> ProjectService:
    return WorkflowService(db_path=tmp_path / "projects.db").projects


@pytest.fixture()
def project(projects: ProjectService) -> dict[str, object]:
    return projects.create_project("delivery-demo", repo="git@example.com:demo.git")


def test_create_and_list_projects(projects: ProjectService, project: dict[str, object]) -> None:
    assert str(project["id"]).startswith("wfpr_")
    assert project["branch"] == "main"
    assert project["repo"] == "git@example.com:demo.git"
    assert [row["id"] for row in projects.list_projects()] == [project["id"]]


def test_duplicate_project_name_conflicts(projects: ProjectService) -> None:
    projects.create_project("same")
    with pytest.raises(WorkflowError) as info:
        projects.create_project("same")
    assert info.value.code == "workflow_project_duplicate"
    assert info.value.status_code == 409


def test_blank_project_name_rejected(projects: ProjectService) -> None:
    with pytest.raises(WorkflowError) as info:
        projects.create_project("   ")
    assert info.value.status_code == 422


def test_get_missing_project_returns_404(projects: ProjectService) -> None:
    with pytest.raises(WorkflowError) as info:
        projects.get_project("wfpr_missing")
    assert info.value.status_code == 404


def test_update_project_touches_updated_at(
    projects: ProjectService, project: dict[str, object]
) -> None:
    updated = projects.update_project(str(project["id"]), owner="alice", branch="release")
    assert updated["owner"] == "alice"
    assert updated["branch"] == "release"
    assert updated["name"] == project["name"]


def test_add_service_round_trips_json_columns(
    projects: ProjectService, project: dict[str, object]
) -> None:
    service = projects.add_service(
        str(project["id"]),
        "api",
        image="registry/api:1",
        ports=[8080, 9090],
        depends_on=["db"],
        env={"MODE": "test"},
    )
    assert service["ports"] == [8080, 9090]
    assert service["depends_on"] == ["db"]
    assert service["env"] == {"MODE": "test"}
    assert service["health_path"] == "/health"
    listed = projects.list_services(str(project["id"]))
    assert [row["name"] for row in listed] == ["api"]
    assert listed[0]["ports"] == [8080, 9090]


def test_duplicate_service_name_conflicts(
    projects: ProjectService, project: dict[str, object]
) -> None:
    projects.add_service(str(project["id"]), "api")
    with pytest.raises(WorkflowError) as info:
        projects.add_service(str(project["id"]), "api")
    assert info.value.code == "workflow_service_duplicate"
    assert info.value.status_code == 409


def test_service_name_unique_per_project_only(
    projects: ProjectService, project: dict[str, object]
) -> None:
    other = projects.create_project("other")
    projects.add_service(str(project["id"]), "api")
    assert projects.add_service(str(other["id"]), "api")["name"] == "api"


def test_health_path_must_start_with_slash(
    projects: ProjectService, project: dict[str, object]
) -> None:
    with pytest.raises(WorkflowError) as info:
        projects.add_service(str(project["id"]), "api", health_path="healthz")
    assert info.value.status_code == 422
    assert info.value.code == "workflow_invalid"


@pytest.mark.parametrize("port", [0, -1, 65536])
def test_port_out_of_range_rejected(
    projects: ProjectService, project: dict[str, object], port: int
) -> None:
    with pytest.raises(WorkflowError) as info:
        projects.add_service(str(project["id"]), "api", ports=[port])
    assert info.value.status_code == 422


def test_delete_service_removes_row(projects: ProjectService, project: dict[str, object]) -> None:
    service = projects.add_service(str(project["id"]), "api")
    assert projects.delete_service(str(service["id"])) is True
    assert projects.list_services(str(project["id"])) == []
    with pytest.raises(WorkflowError) as info:
        projects.delete_service(str(service["id"]))
    assert info.value.status_code == 404
