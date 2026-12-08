from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI

from devops_agent.app import lifecycle as _lifecycle
from devops_agent.app.container import AppState
from devops_agent.app.lifecycle import ExecutionLifecycle
from devops_agent.app.workflow_bridge import WorkflowJournal
from devops_agent.conversation.application.workflow_launch import (
    RunOutcome,
    RunState,
    WorkflowLauncher,
)
from devops_agent.conversation.ports import EchoRuntime
from devops_agent.conversation.runtime.supervisor import PipelineSpec
from devops_agent.conversation.runtime.workflow_runner import WorkflowExecutor, summarize_frames
from devops_agent.workflow import RunStatus, StageStatus, WorkflowError, WorkflowService
from devops_agent.workflow.adapters.http import router
from devops_agent.workflow.evidence import EvidenceWriter


class FakeRuntime:
    def __init__(self, frames: list[dict[str, Any]], release: asyncio.Event | None = None) -> None:
        self._frames = frames
        self._release = release
        self.seen: list[tuple[str, str]] = []

    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        self.seen.append((session_id, user_input))
        if self._release is not None:
            await self._release.wait()
        for frame in self._frames:
            yield frame


def _builder(runtime: FakeRuntime) -> Any:
    def build(_spec: PipelineSpec, _agent_key: str) -> FakeRuntime:
        return runtime

    return build


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "wf-runner.db"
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
    application.state.workflow_launcher = None


def _launcher(service: WorkflowService, runtime: FakeRuntime) -> WorkflowLauncher:
    return WorkflowLauncher(WorkflowExecutor(WorkflowJournal(service), _builder(runtime)))


def _run(service: WorkflowService, pipeline: str = "single", input: str = "实现") -> str:
    return service.create_run("", pipeline, input=input).id


async def _execute(launcher: WorkflowLauncher, run_id: str) -> RunOutcome:
    return await launcher.launch(run_id)


def _drive(launcher: WorkflowLauncher, run_id: str) -> RunOutcome:
    return asyncio.run(_execute(launcher, run_id))


def test_summarize_success_failure_and_park() -> None:
    ok = summarize_frames(
        [{"type": "TEXT_BLOCK_DELTA", "delta": "a"}, {"type": "REPLY_END", "text": "b"}]
    )
    assert ok.status is RunState.SUCCEEDED
    assert ok.text == "ab"
    failed = summarize_frames([{"type": "RUN_ERROR", "error": "boom"}])
    assert failed.status is RunState.FAILED
    assert failed.error == "boom"
    parked = summarize_frames([{"type": "RUN_PARKED", "tool_calls": []}])
    assert parked.status is RunState.PARKED


def test_executor_claims_and_settles_run(service: WorkflowService) -> None:
    run_id = _run(service)
    runtime = FakeRuntime([{"type": "TEXT_BLOCK_DELTA", "delta": "done"}])
    launcher = _launcher(service, runtime)

    outcome = _drive(launcher, run_id)

    assert outcome.status is RunState.SUCCEEDED
    assert outcome.text == "done"
    detail = service.run_detail(run_id)
    assert detail["run"]["status"] == RunStatus.SUCCEEDED.value
    stages = [stage for stage in detail["stages"] if isinstance(stage, dict)]
    assert [stage["status"] for stage in stages] == [StageStatus.SUCCEEDED.value]
    assert runtime.seen == [(f"workflow:{run_id}", "实现")]


def test_stage_name_uses_task_title(service: WorkflowService) -> None:
    task = service.create_task("修复登录")
    run_id = service.create_run(task.id, "single", input="go").id
    launcher = _launcher(service, FakeRuntime([{"type": "REPLY_END", "text": "ok"}]))

    _drive(launcher, run_id)

    detail = service.run_detail(run_id)
    stages = [stage for stage in detail["stages"] if isinstance(stage, dict)]
    assert stages[0]["name"] == "修复登录"


def test_executor_rejects_non_queued_run(service: WorkflowService) -> None:
    run_id = _run(service)
    service.transition_run(run_id, RunStatus.RUNNING.value)
    launcher = _launcher(service, FakeRuntime([]))

    outcome = _drive(launcher, run_id)

    assert outcome.status is RunState.FAILED
    assert outcome.error == "workflow_run_not_queued"
    assert service.get_run(run_id).status is RunStatus.RUNNING


def test_executor_fails_on_runtime_error(service: WorkflowService) -> None:
    run_id = _run(service)

    def broken(spec: PipelineSpec, agent_key: str) -> FakeRuntime:
        raise RuntimeError("model down")

    launcher = WorkflowLauncher(WorkflowExecutor(WorkflowJournal(service), broken))
    outcome = _drive(launcher, run_id)

    assert outcome.status is RunState.FAILED
    assert "model down" in outcome.error
    assert service.get_run(run_id).status is RunStatus.FAILED


def test_client_disconnect_does_not_stop_run(service: WorkflowService, app: FastAPI) -> None:
    release = asyncio.Event()
    runtime = FakeRuntime([{"type": "TEXT_BLOCK_DELTA", "delta": "still-running"}], release=release)
    launcher = _launcher(service, runtime)
    app.state.workflow_launcher = launcher

    async def scenario() -> str:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/workflow/runs", json={"pipeline": "single", "input": "跑"}
            )
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == RunStatus.QUEUED.value
        await asyncio.sleep(0.05)
        assert service.get_run(str(body["id"])).status is RunStatus.RUNNING
        release.set()
        await launcher.drain(timeout=5)
        return str(body["id"])

    run_id = asyncio.run(scenario())
    detail = service.run_detail(run_id)
    run = cast(dict[str, Any], detail["run"])
    assert run["status"] == RunStatus.SUCCEEDED.value
    assert run["output"] == "still-running"
    stages = [stage for stage in cast(list[Any], detail["stages"]) if isinstance(stage, dict)]
    assert stages[0]["status"] == StageStatus.SUCCEEDED.value


def test_refusal_when_multi_worker(service: WorkflowService, app: FastAPI) -> None:
    app.state.workflow_launcher = _launcher(service, FakeRuntime([]))
    app.state.workflow_refusal = "多 worker 拒绝"

    transport = httpx.ASGITransport(app=app)
    response = asyncio.run(_post(transport, "/api/workflow/runs", {"pipeline": "single"}))

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "workflow_runner_refused"
    runs = service.list_runs()
    assert runs[0].status is RunStatus.FAILED


async def _post(transport: httpx.ASGITransport, url: str, body: dict[str, Any]) -> httpx.Response:
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(url, json=body)


def test_reaper_marks_running_and_parked_interrupted(service: WorkflowService) -> None:
    first = _run(service)
    second = _run(service)
    service.transition_run(first, RunStatus.RUNNING.value)
    service.transition_run(second, RunStatus.RUNNING.value)
    service.transition_run(second, RunStatus.PARKED.value)

    assert service.reap_interrupted_runs() == 2

    assert service.get_run(first).status is RunStatus.INTERRUPTED
    assert service.get_run(second).status is RunStatus.INTERRUPTED
    assert service.get_run(first).error == "Interrupted: 进程重启，运行未收尾"
    assert service.reap_interrupted_runs() == 0


def test_run_detail_survives_restart_reap(service: WorkflowService) -> None:
    run_id = _run(service)
    service.transition_run(run_id, RunStatus.RUNNING.value)
    stage = service.append_stage(run_id, "review")
    service.transition_stage(stage.id, StageStatus.RUNNING.value)
    artifact = service.append_artifact(run_id, stage.id, "report", path="a.json", sha256="abc")
    approval = service.approvals().open_stage(stage.id)

    service.reap_interrupted_runs()

    detail = service.run_detail(run_id)
    assert detail["run"]["status"] == RunStatus.INTERRUPTED.value  # type: ignore[index]
    assert [row["id"] for row in detail["stages"]] == [stage.id]  # type: ignore[index]
    assert [row["id"] for row in detail["artifacts"]] == [artifact.id]  # type: ignore[index]
    assert [row["id"] for row in detail["approvals"]] == [approval.id]  # type: ignore[index]
    assert detail["stages"][0]["ended_at"]  # type: ignore[index]


def test_run_transition_rejects_illegal_move(service: WorkflowService) -> None:
    run_id = _run(service)
    service.transition_run(run_id, RunStatus.RUNNING.value)
    service.transition_run(run_id, RunStatus.SUCCEEDED.value)
    with pytest.raises(WorkflowError) as info:
        service.transition_run(run_id, RunStatus.RUNNING.value)
    assert info.value.code == "workflow_run_transition_invalid"


def test_cancel_all_settles_cancelled(service: WorkflowService) -> None:
    run_id = _run(service)
    release = asyncio.Event()
    launcher = _launcher(service, FakeRuntime([], release=release))

    async def scenario() -> None:
        launcher.launch(run_id)
        await asyncio.sleep(0.05)
        launcher.cancel_all()
        await launcher.drain(timeout=5)

    asyncio.run(scenario())
    assert service.get_run(run_id).status is RunStatus.CANCELLED


def test_lifecycle_reaps_and_installs_launcher(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = _run(service)
    service.transition_run(run_id, RunStatus.RUNNING.value)
    monkeypatch.setattr(_lifecycle, "worker_count", lambda: 1)
    state = AppState()

    async def scenario() -> None:
        lifecycle = ExecutionLifecycle(
            state, injected_runtime=EchoRuntime(), workflow_service=service
        )
        await lifecycle.start()
        try:
            assert state.workflow_launcher is not None
            assert state.workflow_refusal == ""
        finally:
            await lifecycle.stop()

    asyncio.run(scenario())
    assert service.get_run(run_id).status is RunStatus.INTERRUPTED
    assert state.workflow_launcher is None


def test_lifecycle_refuses_launcher_with_multiple_workers(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_lifecycle, "worker_count", lambda: 4)
    state = AppState()

    async def scenario() -> None:
        lifecycle = ExecutionLifecycle(
            state, injected_runtime=EchoRuntime(), workflow_service=service
        )
        await lifecycle.start()
        await lifecycle.stop()

    asyncio.run(scenario())
    assert state.workflow_launcher is None
    assert "4" in state.workflow_refusal


def test_succeeded_stage_leaves_evidence_artifact(
    service: WorkflowService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    run_id = _run(service, input="写一句")
    launcher = _launcher(service, FakeRuntime([{"type": "REPLY_END", "text": "done"}]))

    _drive(launcher, run_id)

    detail = service.run_detail(run_id)
    artifacts = [row for row in detail["artifacts"] if isinstance(row, dict)]
    assert len(artifacts) == 1
    artifact = artifacts[0]
    assert artifact["kind"] == "report"
    assert artifact["sha256"]
    assert artifact["path"].endswith(".json")
    stored = Path(artifact["path"])
    assert stored.is_file()
    import hashlib

    assert hashlib.sha256(stored.read_bytes()).hexdigest() == artifact["sha256"]


def test_failed_stage_also_leaves_evidence(
    service: WorkflowService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    run_id = _run(service)
    launcher = _launcher(service, FakeRuntime([{"type": "RUN_ERROR", "error": "boom"}]))

    _drive(launcher, run_id)

    detail = service.run_detail(run_id)
    artifacts = [row for row in detail["artifacts"] if isinstance(row, dict)]
    assert len(artifacts) == 1
    assert artifacts[0]["kind"] == "report"


def test_missing_stage_artifact_blocks_downstream_stages(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(EvidenceWriter, "record_stage", lambda *_args, **_kwargs: None)
    run_id = _run(service, pipeline="team")
    launcher = _launcher(service, FakeRuntime([{"type": "REPLY_END", "text": "ok"}]))

    outcome = _drive(launcher, run_id)

    assert outcome.status is RunState.FAILED
    assert "产物缺失" in outcome.error
    stages = service.list_stages(run_id)
    assert stages[0].status is StageStatus.FAILED
    assert "产物缺失" in stages[0].output
    assert all(stage.status is StageStatus.QUEUED for stage in stages[1:])
    assert service.run_detail(run_id)["artifacts"] == []
    assert service.get_run(run_id).status is RunStatus.FAILED
