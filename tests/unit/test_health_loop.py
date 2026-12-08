from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from devops_agent.app.workflow_bridge import WorkflowHealthLoop, WorkflowJournal
from devops_agent.conversation.application.workflow_launch import RunOutcome, WorkflowLauncher
from devops_agent.conversation.runtime.supervisor import PipelineSpec
from devops_agent.conversation.runtime.workflow_runner import WorkflowExecutor
from devops_agent.workflow import RunStatus, WorkflowService
from devops_agent.workflow.adapters.http import router
from devops_agent.workflow.health import HealthService, resolve_url
from devops_agent.workflow.states import ArtifactKind, DeployStatus, HealthState, StageStatus


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "health-loop.db"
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


def _deploying(service: WorkflowService, *, commit: str = "abc123") -> str:
    run_id = _running_run(service)
    deploy = service.deploys().order(
        run_id, "test", commit=commit, image="img:1", health_path="/healthz"
    )
    return service.deploys().start(deploy.id).id


def _transport(status: int, body: str = "ok") -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(status, text=body))


def test_resolve_url_joins_base_and_path() -> None:
    assert resolve_url("http://svc:8080", "/healthz") == "http://svc:8080/healthz"
    assert resolve_url("http://svc:8080/api/", "health") == "http://svc:8080/api/health"
    assert resolve_url("", "/health") == ""
    assert resolve_url("http://svc:8080", "") == "http://svc:8080/health"


def test_healthy_probe_settles_deploy_and_writes_evidence(service: WorkflowService) -> None:
    deploy_id = _deploying(service)
    health = HealthService(service, transport=_transport(200))

    check = health.check(deploy_id, base_url="http://svc:8080")

    assert check.state is HealthState.PASSING
    assert check.probe.status_code == 200
    assert check.suggestion == ""
    assert check.diagnosis_id == ""
    deploy = service.deploys().get(deploy_id)
    assert deploy.status is DeployStatus.SUCCEEDED
    assert deploy.health_state is HealthState.PASSING
    assert deploy.health_checked_at is not None
    artifacts = service.run_detail(deploy.run_id)["artifacts"]
    evidence = [item for item in artifacts if item["kind"] == ArtifactKind.EVIDENCE.value]
    assert evidence and evidence[0]["sha256"]


def test_failing_probe_writes_diagnosis_and_rollback_suggestion(
    service: WorkflowService,
) -> None:
    deploy_id = _deploying(service)
    previous = service.deploys().order(
        service.deploys().get(deploy_id).run_id, "test", commit="prev", image="img:prev"
    )
    service.deploys().start(previous.id)
    service.deploys().succeed(previous.id, commit="prev")
    target = service.deploys().order(
        service.deploys().get(deploy_id).run_id, "test", commit="bad", image="img:bad"
    )
    service.deploys().start(target.id)

    health = HealthService(service, transport=_transport(503, "boom"))
    check = health.check(target.id, base_url="http://svc:8080")

    assert check.state is HealthState.FAILING
    assert check.diagnosis_id
    assert "prev" in check.suggestion
    assert previous.id in check.suggestion
    deploy = service.deploys().get(target.id)
    assert deploy.status is DeployStatus.DEPLOYING
    assert deploy.health_state is HealthState.FAILING
    reports = [
        item
        for item in service.run_detail(deploy.run_id)["artifacts"]
        if item["kind"] == ArtifactKind.REPORT.value
    ]
    assert reports and "探活失败" in reports[0]["summary"]


def test_overflow_status_is_failing(service: WorkflowService) -> None:
    deploy_id = _deploying(service)
    health = HealthService(service, transport=_transport(204))

    assert health.check(deploy_id, base_url="http://svc:8080").state is HealthState.PASSING

    broken = HealthService(service, transport=_transport(500))
    check = broken.check(deploy_id, base_url="http://svc:8080")
    assert check.state is HealthState.FAILING
    assert "500" in check.suggestion or "回滚" in check.suggestion


def test_unreachable_service_is_failing(service: WorkflowService) -> None:
    deploy_id = _deploying(service)

    def boom(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    health = HealthService(service, transport=httpx.MockTransport(boom))
    check = health.check(deploy_id, base_url="http://svc:8080")

    assert check.state is HealthState.FAILING
    assert check.probe.status_code == 0
    assert "ConnectError" in check.probe.detail


def test_timeout_is_failing(service: WorkflowService) -> None:
    deploy_id = _deploying(service)

    def slow(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    health = HealthService(service, transport=httpx.MockTransport(slow))
    check = health.check(deploy_id, base_url="http://svc:8080")

    assert check.state is HealthState.FAILING
    assert "超时" in check.probe.detail


def test_missing_base_url_skips_probe(service: WorkflowService) -> None:
    deploy_id = _deploying(service)
    health = HealthService(service, transport=_transport(200))

    check = health.check(deploy_id)

    assert check.state is HealthState.SKIPPED
    assert check.probe.url == ""
    assert check.diagnosis_id
    assert "探活基址" in check.suggestion


def test_failed_deploy_is_not_probed(service: WorkflowService) -> None:
    deploy_id = _deploying(service)
    service.deploys().fail(deploy_id, "镜像拉取失败")
    health = HealthService(service, transport=_transport(200))

    check = health.check(deploy_id, base_url="http://svc:8080")

    assert check.state is HealthState.SKIPPED
    assert service.deploys().get(deploy_id).status is DeployStatus.FAILED


def test_unknown_deploy_is_404(service: WorkflowService) -> None:
    health = HealthService(service, transport=_transport(200))
    with pytest.raises(Exception) as info:
        health.check("wfd_missing", base_url="http://svc:8080")
    assert getattr(info.value, "status_code", None) == 404


def test_http_health_endpoint(service: WorkflowService, app: FastAPI) -> None:
    deploy_id = _deploying(service)
    app.state.workflow_health_transport = _transport(200)

    async def scenario() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                f"/api/workflow/deploys/{deploy_id}/health",
                json={"base_url": "http://svc:8080"},
            )

    response = asyncio.run(scenario())

    assert response.status_code == 200
    body = response.json()
    assert body["health_state"] == HealthState.PASSING.value
    assert body["deploy"]["status"] == DeployStatus.SUCCEEDED.value


class _Runtime:
    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "REPLY_END", "text": "deployed"}


def test_executor_runs_health_loop_after_success(service: WorkflowService) -> None:
    run = service.create_run("", "single", input="ship")
    journal = WorkflowJournal(service)
    seen: list[str] = []

    class Loop:
        def verify(self, run_id: str) -> str:
            seen.append(run_id)
            return ""

    def build(_spec: PipelineSpec, _agent_key: str) -> _Runtime:
        return _Runtime()

    launcher = WorkflowLauncher(WorkflowExecutor(journal, build, gates=journal, health=Loop()))

    async def scenario() -> RunOutcome:
        return await launcher.launch(run.id)

    outcome = asyncio.run(scenario())

    assert outcome.status.value == "succeeded"
    assert seen == [run.id]


def test_executor_skips_health_loop_when_parked(service: WorkflowService) -> None:
    task = service.create_task("review")
    run = service.create_run(task.id, "single", input="go")
    journal = WorkflowJournal(service)
    seen: list[str] = []

    class Loop:
        def verify(self, run_id: str) -> str:
            seen.append(run_id)
            return ""

    def build(_spec: PipelineSpec, _agent_key: str) -> _Runtime:
        return _Runtime()

    launcher = WorkflowLauncher(WorkflowExecutor(journal, build, gates=journal, health=Loop()))

    async def scenario() -> None:
        launcher.launch(run.id)
        await launcher.drain(timeout=5)

    asyncio.run(scenario())

    assert seen == []


def test_health_loop_verifies_deploying_deploys_only(
    service: WorkflowService, db_path: Path
) -> None:
    run_id = _running_run(service)
    target = service.deploys().order(
        run_id, "test", commit="aaa", image="img:a", health_path="/healthz"
    )
    service.deploys().start(target.id)
    done = service.deploys().order(run_id, "test", commit="bbb", image="img:b")
    service.deploys().start(done.id)
    service.deploys().succeed(done.id, commit="bbb")

    loop = WorkflowHealthLoop(service, base_url="http://svc:8080", transport=_transport(200))
    loop.verify(run_id)

    assert service.deploys().get(target.id).health_state is HealthState.PASSING
    assert service.deploys().get(done.id).health_state is HealthState.UNKNOWN


def test_health_loop_without_base_url_is_noop(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEVOPS_AGENT_DEPLOY_BASE_URL", raising=False)
    deploy_id = _deploying(service)

    report = WorkflowHealthLoop(service, transport=_transport(200)).verify(
        service.deploys().get(deploy_id).run_id
    )

    assert report == ""
    assert service.deploys().get(deploy_id).health_state is HealthState.UNKNOWN


def test_health_loop_reports_failure(service: WorkflowService) -> None:
    deploy_id = _deploying(service)
    run_id = service.deploys().get(deploy_id).run_id

    report = WorkflowHealthLoop(
        service, base_url="http://svc:8080", transport=_transport(503, "boom")
    ).verify(run_id)

    assert deploy_id in report
    assert "探活失败" in report


def _launch_with_deploy(service: WorkflowService, loop: WorkflowHealthLoop) -> tuple[str, str]:
    run = service.create_run("", "single", input="ship")
    deploy = service.deploys().order(run.id, "test", commit="abc123", image="img:1")
    service.deploys().start(deploy.id)
    journal = WorkflowJournal(service)

    def build(_spec: PipelineSpec, _agent_key: str) -> _Runtime:
        return _Runtime()

    launcher = WorkflowLauncher(WorkflowExecutor(journal, build, gates=journal, health=loop))

    async def scenario() -> None:
        launcher.launch(run.id)
        await launcher.drain(timeout=5)

    asyncio.run(scenario())
    return run.id, deploy.id


def test_failed_probe_runs_ops_stage_and_fails_run(service: WorkflowService) -> None:
    loop = WorkflowHealthLoop(
        service, base_url="http://svc:8080", transport=_transport(503, "boom")
    )
    run_id, _ = _launch_with_deploy(service, loop)

    assert service.get_run(run_id).status is RunStatus.FAILED
    stages = service.list_stages(run_id)
    assert stages[-1].name == "ops"
    assert stages[-1].agent_key == "ops"
    assert stages[-1].status is StageStatus.FAILED
    assert "探活失败" in stages[-1].output
    artifacts = service.run_detail(run_id)["artifacts"]
    ops_reports = [
        item
        for item in artifacts
        if item["kind"] == ArtifactKind.REPORT.value and item["stage_id"] == stages[-1].id
    ]
    assert len(ops_reports) == 1
    assert "探活失败" in Path(ops_reports[0]["path"]).read_text(encoding="utf-8")
    assert all(item["sha256"] for item in artifacts)


def test_healthy_probe_keeps_run_succeeded(service: WorkflowService) -> None:
    loop = WorkflowHealthLoop(service, base_url="http://svc:8080", transport=_transport(200))
    run_id, deploy_id = _launch_with_deploy(service, loop)
    assert service.get_run(run_id).status is RunStatus.SUCCEEDED
    assert [stage.name for stage in service.list_stages(run_id)] == ["run"]
    assert service.deploys().get(deploy_id).status is DeployStatus.SUCCEEDED
