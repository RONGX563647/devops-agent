from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent.workflow import DeployService, WorkflowError, WorkflowService


@pytest.fixture()
def service(tmp_path: Path) -> WorkflowService:
    return WorkflowService(db_path=tmp_path / "deploy.db")


@pytest.fixture()
def project(service: WorkflowService) -> str:
    return str(service.projects.create_project("delivery")["id"])


def _run_to_succeeded(
    deployments: DeployService, deployment_id: str, image: str = "img:1"
) -> dict[str, object]:
    deployments.mark_running(deployment_id)
    deployments.transition(deployment_id, "deploying")
    deployments.transition(deployment_id, "verifying")
    return deployments.mark_succeeded(deployment_id, image, "sha256:abc", {"ok": True})


def test_success_sets_rollback_point_to_previous_success(
    service: WorkflowService, project: str
) -> None:
    deployments = service.deployments
    first = deployments.create_deployment(project, "test", version="1.0")
    first_done = _run_to_succeeded(deployments, str(first["id"]), "img:1")
    assert first_done["rollback_point"] == ""

    second = deployments.create_deployment(project, "test", version="1.1")
    second_done = _run_to_succeeded(deployments, str(second["id"]), "img:2")
    assert second_done["rollback_point"] == first["id"]
    assert deployments.get_deployment(str(first["id"]))["rollback_point"] == ""


def test_failure_does_not_touch_previous_rollback_point(
    service: WorkflowService, project: str
) -> None:
    deployments = service.deployments
    first = deployments.create_deployment(project, "test")
    _run_to_succeeded(deployments, str(first["id"]))

    second = deployments.create_deployment(project, "test")
    _run_to_succeeded(deployments, str(second["id"]))

    third = deployments.create_deployment(project, "test")
    deployments.mark_running(str(third["id"]))
    deployments.transition(str(third["id"]), "deploying")
    failed = deployments.mark_failed(str(third["id"]), "probe_failed")

    assert failed["status"] == "failed"
    assert failed["error"] == "probe_failed"
    assert deployments.get_deployment(str(first["id"]))["rollback_point"] == ""
    assert deployments.get_deployment(str(second["id"]))["rollback_point"] == first["id"]
    assert failed["rollback_point"] == ""


def test_prod_requires_approval(service: WorkflowService, project: str) -> None:
    deployment = service.deployments.create_deployment(project, "prod", version="2.0")
    assert deployment["status"] == "awaiting_confirm"
    approval_id = str(deployment["approval_id"])
    assert approval_id.startswith("wfp_")

    decided = service.approvals().decide(approval_id, True, "alice")
    assert decided.gate == "prod"
    assert decided.run_id == str(deployment["id"])
    assert decided.state == "approved"


def test_prod_runs_building_only_after_approval(service: WorkflowService, project: str) -> None:
    deployment = service.deployments.create_deployment(project, "prod")
    approved = service.approvals().decide(str(deployment["approval_id"]), True, "alice")
    assert approved.state == "approved"
    running = service.deployments.mark_running(str(deployment["id"]))
    assert running["status"] == "building"


def test_test_env_is_queued(service: WorkflowService, project: str) -> None:
    deployment = service.deployments.create_deployment(project, "test")
    assert deployment["status"] == "queued"
    assert deployment["approval_id"] == ""


def test_rollback_creates_new_deployment_linked_to_target(
    service: WorkflowService, project: str
) -> None:
    deployments = service.deployments
    first = deployments.create_deployment(project, "test", version="1.0", commit_sha="c1")
    _run_to_succeeded(deployments, str(first["id"]), "img:1")
    second = deployments.create_deployment(project, "test", version="1.1", commit_sha="c2")
    _run_to_succeeded(deployments, str(second["id"]), "img:2")

    rollback = deployments.create_rollback(str(second["id"]), "alice")

    assert rollback["rollback_of"] == second["id"]
    assert rollback["rollback_point"] == first["id"]
    assert rollback["status"] == "queued"
    assert rollback["trigger"] == "manual"
    assert rollback["env"] == "test"
    assert rollback["image"] == "img:1"
    assert rollback["commit_sha"] == "c1"
    assert rollback["operator"] == "alice"
    assert deployments.get_deployment(str(second["id"]))["status"] == "rolling_back"


def test_rollback_unavailable_without_rollback_point(
    service: WorkflowService, project: str
) -> None:
    deployments = service.deployments
    first = deployments.create_deployment(project, "test")
    _run_to_succeeded(deployments, str(first["id"]))
    with pytest.raises(WorkflowError) as info:
        deployments.create_rollback(str(first["id"]), "alice")
    assert info.value.code == "workflow_rollback_unavailable"
    assert info.value.status_code == 409


def test_rollback_rejected_from_queued(service: WorkflowService, project: str) -> None:
    deployment = service.deployments.create_deployment(project, "test")
    with pytest.raises(WorkflowError) as info:
        service.deployments.create_rollback(str(deployment["id"]), "alice")
    assert info.value.code == "workflow_rollback_invalid"
    assert info.value.status_code == 409


def test_illegal_transition_rejected(service: WorkflowService, project: str) -> None:
    deployment = service.deployments.create_deployment(project, "test")
    with pytest.raises(WorkflowError) as info:
        service.deployments.transition(str(deployment["id"]), "succeeded")
    assert info.value.code == "workflow_deploy_transition_invalid"
    assert info.value.status_code == 409


def test_ledger_success_also_sets_rollback_point(service: WorkflowService, project: str) -> None:
    deployments = service.deployments
    first = deployments.create_deployment(project, "test")
    for step in ("building", "deploying", "verifying", "succeeded"):
        deployments.transition(str(first["id"]), step)

    second = deployments.create_deployment(project, "test")
    for step in ("building", "deploying", "verifying"):
        deployments.transition(str(second["id"]), step)
    settled = deployments.transition(str(second["id"]), "succeeded")
    assert settled["rollback_point"] == first["id"]


def test_mark_failed_rejected_from_terminal(service: WorkflowService, project: str) -> None:
    deployment = service.deployments.create_deployment(project, "test")
    _run_to_succeeded(service.deployments, str(deployment["id"]))
    with pytest.raises(WorkflowError) as info:
        service.deployments.mark_failed(str(deployment["id"]), "late")
    assert info.value.status_code == 409


def test_invalid_env_and_trigger_rejected(service: WorkflowService, project: str) -> None:
    with pytest.raises(WorkflowError) as env_info:
        service.deployments.create_deployment(project, "staging")
    assert env_info.value.status_code == 422
    with pytest.raises(WorkflowError) as trigger_info:
        service.deployments.create_deployment(project, "test", trigger="cron")
    assert trigger_info.value.status_code == 422


def test_deployment_requires_existing_project(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.deployments.create_deployment("wfpr_missing", "test")
    assert info.value.status_code == 404


def test_deployment_detail_includes_project_services_and_target(
    service: WorkflowService, project: str
) -> None:
    service.projects.add_service(project, "api", ports=[8080])
    deployments = service.deployments
    first = deployments.create_deployment(project, "test")
    _run_to_succeeded(deployments, str(first["id"]))
    second = deployments.create_deployment(project, "test")
    _run_to_succeeded(deployments, str(second["id"]))

    detail = deployments.deployment_detail(str(second["id"]))
    deployment = detail["deployment"]
    assert isinstance(deployment, dict)
    assert detail["project"]["id"] == project
    assert [row["name"] for row in detail["services"]] == ["api"]
    assert detail["verify"] == {"ok": True}
    target = detail["rollback_target"]
    assert isinstance(target, dict)
    assert target["id"] == first["id"]


def test_verification_report_written_back(service: WorkflowService, project: str) -> None:
    deployment = service.deployments.create_deployment(project, "test")
    report = {"ok": True, "attempts": 1, "status_code": 200, "note": ""}
    updated = service.deployments.record_verification(str(deployment["id"]), report)
    assert updated["verify"]["ok"] is True
    assert updated["verify"]["probe"] == report


def test_latest_succeeded_filters_by_env(service: WorkflowService, project: str) -> None:
    deployments = service.deployments
    test_env = deployments.create_deployment(project, "test")
    _run_to_succeeded(deployments, str(test_env["id"]))
    prod_env = deployments.create_deployment(project, "prod")
    deployments.mark_running(str(prod_env["id"]))
    deployments.transition(str(prod_env["id"]), "deploying")
    deployments.transition(str(prod_env["id"]), "verifying")
    prod_done = deployments.mark_succeeded(str(prod_env["id"]), "img:p", "sha:p", {"ok": True})
    assert prod_done["rollback_point"] == ""
    assert deployments.get_deployment(str(test_env["id"]))["rollback_point"] == ""
