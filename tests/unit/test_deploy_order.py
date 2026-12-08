from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from devops_agent.workflow import (
    ApprovalState,
    RunStatus,
    WorkflowError,
    WorkflowService,
)
from devops_agent.workflow import approvals as _approvals_module
from devops_agent.workflow.adapters.http import router
from devops_agent.workflow.deploy import requires_approval
from devops_agent.workflow.states import DeployEnv, DeployStatus


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "deploy-order.db"
    monkeypatch.setenv("DEVOPS_AGENT_DB_PATH", str(target))
    return target


@pytest.fixture()
def service(db_path: Path) -> WorkflowService:
    return WorkflowService(db_path=db_path)


@pytest.fixture()
def app(db_path: Path) -> Iterator[FastAPI]:
    application = FastAPI()
    application.include_router(router)
    yield application


def _running_run(service: WorkflowService) -> str:
    run = service.create_run("", "single", input="ship")
    service.transition_run(run.id, RunStatus.RUNNING.value)
    return run.id


def test_env_gate_table() -> None:
    assert requires_approval("prod") is True
    assert requires_approval(" Prod ") is True
    assert requires_approval("test") is False
    assert requires_approval("staging") is False
    with pytest.raises(WorkflowError) as info:
        requires_approval("production")
    assert info.value.code == "workflow_invalid"


def test_test_env_deploy_needs_no_approval(service: WorkflowService) -> None:
    run_id = _running_run(service)

    deploy = service.deploys().order(run_id, "test", commit="abc123", image="img:1")

    assert deploy.env is DeployEnv.TEST
    assert deploy.status is DeployStatus.APPROVED
    assert deploy.commit == "abc123"
    assert deploy.approval_id == ""
    assert deploy.rollback_point == ""


def test_prod_deploy_starts_pending_with_gate(service: WorkflowService) -> None:
    run_id = _running_run(service)

    deploy = service.deploys().order(run_id, "prod", commit="abc123")

    assert deploy.env is DeployEnv.PROD
    assert deploy.status is DeployStatus.PENDING
    approvals = service.approvals().list(run_id)
    assert [item.id for item in approvals] == [deploy.approval_id]
    assert approvals[0].gate.value == "prod"
    assert approvals[0].state is ApprovalState.PENDING


def test_prod_deploy_cannot_start_before_approval(service: WorkflowService) -> None:
    run_id = _running_run(service)
    deploy = service.deploys().order(run_id, "prod", commit="abc123")

    with pytest.raises(WorkflowError) as info:
        service.deploys().start(deploy.id)
    assert info.value.code == "workflow_deploy_not_approved"


def test_approving_gate_moves_deploy_to_approved(service: WorkflowService) -> None:
    run_id = _running_run(service)
    deploy = service.deploys().order(run_id, "prod", commit="abc123")

    service.approvals().decide(deploy.approval_id, True, "alice")

    assert service.deploys().get(deploy.id).status is DeployStatus.APPROVED
    started = service.deploys().start(deploy.id)
    assert started.status is DeployStatus.DEPLOYING


def test_rejecting_gate_fails_deploy_with_reason(service: WorkflowService) -> None:
    run_id = _running_run(service)
    deploy = service.deploys().order(run_id, "prod", commit="abc123")

    service.approvals().decide(deploy.approval_id, False, "bob", note="没有变更单")

    failed = service.deploys().get(deploy.id)
    assert failed.status is DeployStatus.FAILED
    assert "bob" in failed.reason and "没有变更单" in failed.reason
    assert failed.ended_at is not None


def test_expired_gate_fails_deploy(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = _running_run(service)
    deploy = service.deploys().order(run_id, "prod", commit="abc123", ttl_seconds=60)
    monkeypatch.setattr(_approvals_module, "_now", lambda: "9999-01-01T00:00:00+00:00")

    assert service.approvals().lapse() == 1

    failed = service.deploys().get(deploy.id)
    assert failed.status is DeployStatus.FAILED
    assert failed.reason == "部署审批已过期"


def test_rollback_uses_previous_successful_commit(service: WorkflowService) -> None:
    run_id = _running_run(service)
    first = service.deploys().order(run_id, "test", commit="aaa")
    service.deploys().start(first.id)
    service.deploys().succeed(first.id, commit="aaa")

    second = service.deploys().order(run_id, "test", commit="bbb")
    assert second.rollback_point == "aaa"
    service.deploys().start(second.id)
    service.deploys().fail(second.id, "线上 500")

    rolled = service.deploys().rollback(second.id, reason="线上 500")

    assert rolled.commit == "aaa"
    assert rolled.rollback_point == "bbb"
    assert rolled.rollback_of == second.id
    assert rolled.status is DeployStatus.SUCCEEDED
    assert service.deploys().get(second.id).status is DeployStatus.ROLLED_BACK


def test_failed_deploy_does_not_overwrite_rollback_point(service: WorkflowService) -> None:
    run_id = _running_run(service)
    good = service.deploys().order(run_id, "test", commit="aaa")
    service.deploys().start(good.id)
    service.deploys().succeed(good.id, commit="aaa")

    bad = service.deploys().order(run_id, "test", commit="bbb")
    service.deploys().start(bad.id)
    service.deploys().fail(bad.id, "镜像拉取失败")

    nxt = service.deploys().order(run_id, "test", commit="ccc")

    assert service.deploys().get(bad.id).status is DeployStatus.FAILED
    assert service.deploys().get(bad.id).reason == "镜像拉取失败"
    assert nxt.rollback_point == "aaa"


def test_rollback_without_point_is_rejected(service: WorkflowService) -> None:
    run_id = _running_run(service)
    deploy = service.deploys().order(run_id, "test", commit="aaa")

    with pytest.raises(WorkflowError) as info:
        service.deploys().rollback(deploy.id)
    assert info.value.code == "workflow_deploy_no_rollback_point"


def test_succeed_requires_deploying(service: WorkflowService) -> None:
    run_id = _running_run(service)
    deploy = service.deploys().order(run_id, "test", commit="aaa")

    with pytest.raises(WorkflowError) as info:
        service.deploys().succeed(deploy.id)
    assert info.value.code == "workflow_deploy_not_running"


def test_run_detail_includes_deploys(service: WorkflowService) -> None:
    run_id = _running_run(service)
    service.deploys().order(run_id, "test", commit="aaa")

    detail = service.run_detail(run_id)

    deploys = [item for item in detail["deploys"] if isinstance(item, dict)]
    assert deploys[0]["commit"] == "aaa"
    assert deploys[0]["env"] == "test"


def test_interrupt_fails_open_deploys(service: WorkflowService) -> None:
    run_id = _running_run(service)
    deploy = service.deploys().order(run_id, "test", commit="aaa")
    service.deploys().start(deploy.id)

    assert service.reap_interrupted_runs() == 1

    closed = service.deploys().get(deploy.id)
    assert closed.status is DeployStatus.FAILED
    assert service.get_run(run_id).status is RunStatus.INTERRUPTED


def test_http_deploy_round_trip(service: WorkflowService, app: FastAPI) -> None:
    run_id = _running_run(service)

    async def scenario() -> dict[str, object]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                "/api/workflow/deploys",
                json={"run_id": run_id, "env": "prod", "commit": "abc123"},
            )
            body = created.json()
            listed = await client.get(f"/api/workflow/deploys?run_id={run_id}")
            detail = await client.get(f"/api/workflow/deploys/{body['id']}")
            blocked = await client.post(f"/api/workflow/deploys/{body['id']}/start")
            return {
                "created": created.status_code,
                "body": body,
                "listed": listed.json(),
                "detail": detail.json(),
                "blocked": blocked.status_code,
            }

    result = asyncio.run(scenario())

    assert result["created"] == 201
    body = result["body"]
    assert isinstance(body, dict)
    assert body["status"] == DeployStatus.PENDING.value
    assert result["listed"][0]["id"] == body["id"]  # type: ignore[index]
    assert result["detail"]["rollback_point"] == ""  # type: ignore[index]
    assert result["blocked"] == 409


def test_http_rollback_endpoint(service: WorkflowService, app: FastAPI) -> None:
    run_id = _running_run(service)
    first = service.deploys().order(run_id, "test", commit="aaa")
    service.deploys().start(first.id)
    service.deploys().succeed(first.id, commit="aaa")
    second = service.deploys().order(run_id, "test", commit="bbb")
    service.deploys().start(second.id)
    service.deploys().fail(second.id, "线上 500")

    async def scenario() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                f"/api/workflow/deploys/{second.id}/rollback", json={"reason": "回滚"}
            )

    response = asyncio.run(scenario())

    assert response.status_code == 201
    assert response.json()["commit"] == "aaa"
    assert response.json()["rollback_of"] == second.id
