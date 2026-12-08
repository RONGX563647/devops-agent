from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from devops_agent.app.workflow_bridge import WorkflowJournal
from devops_agent.conversation.application.workflow_launch import WorkflowLauncher
from devops_agent.conversation.runtime.supervisor import PipelineSpec
from devops_agent.conversation.runtime.workflow_runner import WorkflowExecutor
from devops_agent.workflow import RunStatus, StageStatus, WorkflowError, WorkflowService
from devops_agent.workflow.adapters.http import router
from devops_agent.workflow.sequence import index_of_next_runnable, stage_plan
from devops_agent.workflow.states import StageStatus as Status


class _Runtime:
    def __init__(self, text: str = "ok") -> None:
        self._text = text
        self.seen: list[tuple[str, str]] = []

    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        self.seen.append((session_id, user_input))
        yield {"type": "REPLY_END", "text": self._text}


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "sequence.db"
    monkeypatch.setenv("DEVOPS_AGENT_DB_PATH", str(target))
    return target


@pytest.fixture()
def service(db_path: Path) -> WorkflowService:
    return WorkflowService(db_path=db_path)


@pytest.fixture()
def app(db_path: Path) -> Iterator[FastAPI]:
    application = FastAPI()
    application.include_router(router)
    application.state.workflow_launcher = None
    application.state.workflow_refusal = ""
    yield application


def _launcher(service: WorkflowService, runtime: _Runtime) -> WorkflowLauncher:
    journal = WorkflowJournal(service)

    def build(_spec: PipelineSpec, _agent_key: str) -> _Runtime:
        return runtime

    return WorkflowLauncher(WorkflowExecutor(journal, build, gates=journal))


def _drive(launcher: WorkflowLauncher, run_id: str) -> None:
    async def scenario() -> None:
        launcher.launch(run_id)
        await launcher.drain(timeout=5)

    asyncio.run(scenario())


def test_team_plan_has_requirement_dev_test_review() -> None:
    plan = stage_plan("team")

    assert [spec.name for spec in plan] == ["requirement", "dev", "test", "review"]
    assert [spec.agent_key for spec in plan] == ["product", "dev", "test", "review"]


def test_single_plan_falls_back_to_one_stage() -> None:
    plan = stage_plan("single", fallback_name="修复登录", fallback_agent="agent-a")

    assert [(spec.name, spec.agent_key) for spec in plan] == [("修复登录", "agent-a")]


def test_next_runnable_picks_first_queued() -> None:
    assert index_of_next_runnable([Status.SUCCEEDED, Status.QUEUED, Status.QUEUED]) == 1
    assert index_of_next_runnable([Status.SUCCEEDED]) is None


def test_team_run_creates_all_stages_and_runs_them_in_order(service: WorkflowService) -> None:
    task = service.create_task("交付登录页")
    run = service.create_run(task.id, "team", input="做登录页")
    runtime = _Runtime("done")

    _drive(_launcher(service, runtime), run.id)

    stages = service.list_stages(run.id)
    assert [stage.name for stage in stages] == ["requirement", "dev", "test", "review"]
    assert [stage.seq for stage in stages] == [1, 2, 3, 4]
    assert [stage.status for stage in stages[:3]] == [StageStatus.SUCCEEDED] * 3
    assert stages[3].status is StageStatus.AWAITING_APPROVAL
    run_after = service.get_run(run.id)
    assert run_after.status is RunStatus.PARKED
    assert service.approvals().list(run.id, state="pending")[0].gate.value == "pr"


def test_goal_run_creates_dev_and_test(service: WorkflowService) -> None:
    run = service.create_run("", "goal", input="修到通过")

    _drive(_launcher(service, _Runtime("pass")), run.id)

    assert [stage.name for stage in service.list_stages(run.id)] == ["dev", "test"]


def test_stage_input_carries_previous_outputs(service: WorkflowService) -> None:
    run = service.create_run("", "goal", input="原始需求")
    runtime = _Runtime("阶段产物")

    _drive(_launcher(service, runtime), run.id)

    inputs = [stage.input for stage in service.list_stages(run.id)]
    assert inputs[0] == "原始需求"
    assert "原始需求" in inputs[1] and "阶段产物" in inputs[1]


def test_failed_stage_stops_following_stages(service: WorkflowService) -> None:
    run = service.create_run("", "goal", input="x")
    journal = WorkflowJournal(service)

    class Broken:
        async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
            yield {"type": "RUN_ERROR", "error": "偶发失败"}

    def build(_spec: PipelineSpec, _agent_key: str) -> Broken:
        return Broken()

    _drive(WorkflowLauncher(WorkflowExecutor(journal, build, gates=journal)), run.id)

    stages = service.list_stages(run.id)
    assert stages[0].status is StageStatus.FAILED
    assert stages[1].status is StageStatus.QUEUED
    assert service.get_run(run.id).status is RunStatus.FAILED


def test_approval_decision_resumes_remaining_stages(service: WorkflowService, app: FastAPI) -> None:
    run = service.create_run("", "team", input="做")
    launcher = _launcher(service, _Runtime("done"))
    app.state.workflow_launcher = launcher
    _drive(launcher, run.id)
    assert service.get_run(run.id).status is RunStatus.PARKED

    approval = service.approvals().list(run.id, state="pending")[0]

    async def scenario() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                f"/api/workflow/approvals/{approval.id}/decision",
                json={"approved": True, "decided_by": "alice"},
            )
        await launcher.drain(timeout=5)
        return response

    response = asyncio.run(scenario())

    assert response.status_code == 200
    assert service.get_run(run.id).status is RunStatus.SUCCEEDED
    assert all(stage.status is StageStatus.SUCCEEDED for stage in service.list_stages(run.id))


def test_rejected_approval_leaves_run_failed(service: WorkflowService) -> None:
    run = service.create_run("", "team", input="做")
    launcher = _launcher(service, _Runtime("done"))
    _drive(launcher, run.id)
    approval = service.approvals().list(run.id, state="pending")[0]

    service.approvals().decide(approval.id, False, "bob", note="不合规")

    assert service.get_run(run.id).status is RunStatus.FAILED
    assert service.list_stages(run.id)[3].status is StageStatus.FAILED


def test_resume_requires_parked_or_running_run(service: WorkflowService) -> None:
    run = service.create_run("", "team", input="做")
    journal = WorkflowJournal(service)
    service.transition_run(run.id, RunStatus.RUNNING.value)
    service.transition_run(run.id, RunStatus.SUCCEEDED.value)

    assert journal.resume(run.id) is None


def test_resume_completes_run_without_queued_stage(service: WorkflowService) -> None:
    run = service.create_run("", "single", input="x")
    journal = WorkflowJournal(service)
    service.transition_run(run.id, RunStatus.RUNNING.value)
    service.transition_run(run.id, RunStatus.PARKED.value)

    assert journal.resume(run.id) is None


def test_transition_stage_rejects_input_for_running_stage(service: WorkflowService) -> None:
    run = service.create_run("", "single", input="x")
    stage = service.append_stage(run.id, "dev")
    service.transition_stage(stage.id, StageStatus.RUNNING.value)

    with pytest.raises(WorkflowError) as info:
        service.transition_stage(stage.id, StageStatus.RUNNING.value, input="新输入")
    assert info.value.code == "workflow_stage_not_queued"


def test_transition_stage_applies_queued_input(service: WorkflowService) -> None:
    run = service.create_run("", "single", input="x")
    stage = service.append_stage(run.id, "dev")

    started = service.transition_stage(stage.id, StageStatus.RUNNING.value, input="新输入")

    assert started.status is StageStatus.RUNNING
    assert started.input == "新输入"


def test_list_stages_requires_existing_run(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.list_stages("wfr_missing")
    assert info.value.status_code == 404
