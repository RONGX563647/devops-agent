from __future__ import annotations

import asyncio
import sqlite3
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
from devops_agent.workflow import (
    ApprovalGate,
    ApprovalState,
    RunStatus,
    StageStatus,
    WorkflowError,
    WorkflowService,
    gate_for_stage,
    stage_gate,
)
from devops_agent.workflow import approvals as _approvals_module
from devops_agent.workflow.adapters.http import router


@pytest.fixture()
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "stage-approval.db"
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


def test_stage_gate_table() -> None:
    assert gate_for_stage("review") is ApprovalGate.PR
    assert gate_for_stage(" Deploy ") is ApprovalGate.PROD
    assert gate_for_stage("plan") is None
    assert stage_gate("review") is not None


def _gated_run(service: WorkflowService, stage_name: str = "review") -> tuple[str, str]:
    run = service.create_run("", "single")
    service.transition_run(run.id, RunStatus.RUNNING.value)
    stage = service.append_stage(run.id, stage_name)
    service.transition_stage(stage.id, StageStatus.RUNNING.value)
    return run.id, stage.id


def test_open_stage_approval_parks_stage_and_run(service: WorkflowService) -> None:
    run_id, stage_id = _gated_run(service)

    approval = service.approvals().open_stage(stage_id, output="diff ready")

    assert approval.state is ApprovalState.PENDING
    assert approval.gate is ApprovalGate.PR
    assert approval.expires_at is not None
    assert service.get_stage(stage_id).status is StageStatus.AWAITING_APPROVAL
    assert service.get_stage(stage_id).output == "diff ready"
    run = service.get_run(run_id)
    assert run.status is RunStatus.PARKED
    assert run.output == "diff ready"


def test_approve_advances_run(service: WorkflowService) -> None:
    run_id, stage_id = _gated_run(service)
    approval = service.approvals().open_stage(stage_id)

    settled = service.approvals().decide(approval.id, True, "alice", note="lgtm")

    assert settled.state is ApprovalState.APPROVED
    assert service.get_stage(stage_id).status is StageStatus.SUCCEEDED
    assert service.get_run(run_id).status is RunStatus.SUCCEEDED


def test_approve_returns_run_to_running_with_queued_stages(service: WorkflowService) -> None:
    run_id, stage_id = _gated_run(service)
    service.append_stage(run_id, "ship")
    approval = service.approvals().open_stage(stage_id)

    service.approvals().decide(approval.id, True, "alice")

    assert service.get_run(run_id).status is RunStatus.RUNNING


def test_reject_stops_at_stage_and_records_reason(service: WorkflowService) -> None:
    run_id, stage_id = _gated_run(service)
    approval = service.approvals().open_stage(stage_id)

    service.approvals().decide(approval.id, False, "bob", note="缺少回滚方案")

    stage = service.get_stage(stage_id)
    assert stage.status is StageStatus.FAILED
    assert "bob" in stage.output and "缺少回滚方案" in stage.output
    run = service.get_run(run_id)
    assert run.status is RunStatus.FAILED
    assert "缺少回滚方案" in run.error


def test_settle_stage_approval_rejects_second_decision(service: WorkflowService) -> None:
    _, stage_id = _gated_run(service)
    approval = service.approvals().open_stage(stage_id)
    service.approvals().decide(approval.id, True, "alice")

    with pytest.raises(WorkflowError) as info:
        service.approvals().settle(approval.id, False, "bob")
    assert info.value.code == "workflow_approval_decided"


def test_expired_approval_cannot_be_decided(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, stage_id = _gated_run(service)
    approval = service.approvals().open_stage(stage_id, ttl_seconds=60)
    monkeypatch.setattr(_approvals_module, "_now", lambda: "9999-01-01T00:00:00+00:00")

    with pytest.raises(WorkflowError) as info:
        service.approvals().settle(approval.id, True, "alice")
    assert info.value.code == "workflow_approval_expired"
    assert service.approvals().list(approval.run_id, state="expired")[0].id == approval.id


def test_reap_expired_marks_pending(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, stage_id = _gated_run(service)
    approval = service.approvals().open_stage(stage_id)
    monkeypatch.setattr(_approvals_module, "_now", lambda: "9999-01-01T00:00:00+00:00")

    assert service.approvals().lapse() == 1

    row = service.approvals().list(approval.run_id, state="expired")
    assert [item.id for item in row] == [approval.id]
    with pytest.raises(WorkflowError) as info:
        service.approvals().decide(approval.id, True, "alice")
    assert info.value.code == "workflow_approval_expired"


def test_stage_gate_rejects_participant_self_approval(service: WorkflowService) -> None:
    run = service.create_run("", "team", agent_key="product")
    service.transition_run(run.id, RunStatus.RUNNING.value)
    stage = service.append_stage(run.id, "review", agent_key="review")
    service.transition_stage(stage.id, StageStatus.RUNNING.value)
    approval = service.approvals().open_stage(stage.id)

    with pytest.raises(WorkflowError) as info:
        service.approvals().decide(approval.id, True, "review")

    assert info.value.code == "workflow_approval_self"
    assert info.value.status_code == 409
    assert service.get_stage(stage.id).status is StageStatus.AWAITING_APPROVAL

    settled = service.approvals().decide(approval.id, True, "alice")
    assert settled.state is ApprovalState.APPROVED


def test_ungated_stage_cannot_open_approval(service: WorkflowService) -> None:
    _, stage_id = _gated_run(service, "plan")
    with pytest.raises(WorkflowError) as info:
        service.approvals().open_stage(stage_id)
    assert info.value.code == "workflow_stage_not_gated"


def test_gate_mismatch_rejected(service: WorkflowService) -> None:
    _, stage_id = _gated_run(service, "review")
    with pytest.raises(WorkflowError) as info:
        service.approvals().open_stage(stage_id, gate="prod")
    assert info.value.code == "workflow_gate_mismatch"


def test_open_approval_requires_running_stage(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    stage = service.append_stage(run.id, "review")
    with pytest.raises(WorkflowError) as info:
        service.approvals().open_stage(stage.id)
    assert info.value.code == "workflow_stage_not_running"


def test_interrupt_fails_awaiting_stage_and_expires_approval(service: WorkflowService) -> None:
    run_id, stage_id = _gated_run(service)
    approval = service.approvals().open_stage(stage_id)

    assert service.reap_interrupted_runs() == 1

    assert service.get_run(run_id).status is RunStatus.INTERRUPTED
    assert service.get_stage(stage_id).status is StageStatus.FAILED
    assert service.approvals().list(run_id, state="expired")[0].id == approval.id


class _Runtime:
    def __init__(self, frames: list[dict[str, Any]]) -> None:
        self._frames = frames

    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        for frame in self._frames:
            yield frame


def test_executor_suspends_gated_stage(service: WorkflowService) -> None:
    task = service.create_task("review")
    run = service.create_run(task.id, "single", input="go")
    journal = WorkflowJournal(service)

    def build(_spec: PipelineSpec, _agent_key: str) -> _Runtime:
        return _Runtime([{"type": "REPLY_END", "text": "diff ready"}])

    launcher = WorkflowLauncher(WorkflowExecutor(journal, build, gates=journal))

    async def scenario() -> None:
        launcher.launch(run.id)
        await launcher.drain(timeout=5)

    asyncio.run(scenario())

    detail = service.run_detail(run.id)
    stages = [stage for stage in detail["stages"] if isinstance(stage, dict)]
    assert stages[0]["status"] == StageStatus.AWAITING_APPROVAL.value
    assert detail["run"]["status"] == RunStatus.PARKED.value  # type: ignore[index]
    approvals = [item for item in detail["approvals"] if isinstance(item, dict)]
    assert approvals[0]["state"] == ApprovalState.PENDING.value
    assert approvals[0]["gate"] == ApprovalGate.PR.value


def test_http_stage_approval_round_trip(service: WorkflowService, app: FastAPI) -> None:
    run_id, stage_id = _gated_run(service)

    async def scenario() -> tuple[httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            opened = await client.post(f"/api/workflow/stages/{stage_id}/approval", json={})
            approval_id = opened.json()["id"]
            decided = await client.post(
                f"/api/workflow/approvals/{approval_id}/decision",
                json={"approved": False, "decided_by": "alice", "note": "不支持"},
            )
            return opened, decided

    opened, decided = asyncio.run(scenario())
    assert opened.status_code == 201
    assert decided.status_code == 200
    assert decided.json()["state"] == ApprovalState.REJECTED.value
    assert service.get_stage(stage_id).status is StageStatus.FAILED
    assert service.get_run(run_id).status is RunStatus.FAILED


def test_http_stage_approval_on_ungated_stage_is_409(
    service: WorkflowService, app: FastAPI
) -> None:
    _, stage_id = _gated_run(service, "plan")

    async def scenario() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(f"/api/workflow/stages/{stage_id}/approval", json={})

    response = asyncio.run(scenario())
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "workflow_stage_not_gated"


_LEGACY_WORKFLOW_TABLES = """
CREATE TABLE workflow_runs (
    id TEXT PRIMARY KEY, task_id TEXT NOT NULL DEFAULT '', pipeline TEXT NOT NULL,
    agent_key TEXT NOT NULL DEFAULT '', status TEXT NOT NULL
        CHECK (status IN ('queued','running','parked','succeeded','failed','cancelled')),
    input TEXT NOT NULL DEFAULT '', output TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
    started_at TEXT, ended_at TEXT);
CREATE TABLE workflow_stages (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, seq INTEGER NOT NULL,
    name TEXT NOT NULL, agent_key TEXT NOT NULL DEFAULT '', status TEXT NOT NULL
        CHECK (status IN ('queued','running','parked','succeeded','failed','skipped')),
    attempt INTEGER NOT NULL DEFAULT 1, input TEXT NOT NULL DEFAULT '',
    output TEXT NOT NULL DEFAULT '', started_at TEXT, ended_at TEXT);
CREATE TABLE workflow_approvals (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, stage_id TEXT NOT NULL DEFAULT '',
    gate TEXT NOT NULL CHECK (gate IN ('pr','test','prod')),
    state TEXT NOT NULL CHECK (state IN ('pending','approved','rejected')),
    requested_at TEXT NOT NULL, decided_at TEXT,
    decided_by TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
"""


def test_legacy_tables_migrate_and_keep_rows(tmp_path: Path) -> None:
    db = tmp_path / "legacy.db"
    conn = sqlite3.connect(db)
    conn.executescript(_LEGACY_WORKFLOW_TABLES)
    conn.execute(
        "INSERT INTO workflow_stages (id, run_id, seq, name, status) "
        "VALUES ('wfs_old', 'wfr_old', 1, 'review', 'running')"
    )
    conn.execute(
        "INSERT INTO workflow_approvals (id, run_id, stage_id, gate, state, requested_at) "
        "VALUES ('wfp_old', 'wfr_old', '', 'pr', 'pending', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    service = WorkflowService(db_path=db)
    stages = service._store.list_stages("wfr_old")
    assert [stage["name"] for stage in stages] == ["review"]

    opened = service.approvals().open_stage("wfs_old", ttl_seconds=60)

    assert opened.expires_at is not None
    assert service.approvals().list("wfr_old", state="pending")[0].gate is ApprovalGate.PR
    with pytest.raises(WorkflowError) as info:
        service.approvals().open_stage("wfs_old")
    assert info.value.code == "workflow_stage_not_running"
