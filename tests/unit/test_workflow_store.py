from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent.workflow import (
    ArtifactKind,
    RunStatus,
    StageStatus,
    TaskStatus,
    WorkflowError,
    WorkflowService,
)


@pytest.fixture()
def service(tmp_path: Path) -> WorkflowService:
    return WorkflowService(db_path=tmp_path / "wf.db")


def test_create_and_list_tasks(service: WorkflowService) -> None:
    first = service.create_task("修复登录", priority="P1", project_id="p1")
    second = service.create_task("补文档", project_id="p2")
    assert first.id.startswith("wft_")
    assert first.status is TaskStatus.TODO
    assert first.priority == "P1"
    assert first.source == "manual"
    assert [task.title for task in service.list_tasks()] == ["补文档", "修复登录"]
    assert [task.id for task in service.list_tasks(project_id="p1")] == [first.id]
    assert [task.id for task in service.list_tasks(status="todo")] == [second.id, first.id]


def test_create_task_rejects_invalid_priority(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.create_task("x", priority="P9")
    assert info.value.code == "workflow_invalid"
    assert info.value.status_code == 422


def test_create_task_rejects_blank_title(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.create_task("   ")
    assert info.value.status_code == 422


def test_list_tasks_rejects_invalid_status(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.list_tasks(status="bogus")
    assert info.value.status_code == 422


def test_move_missing_task(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.move_task("wft_missing", "doing")
    assert info.value.status_code == 404


def test_get_task_missing_returns_404(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.get_task("wft_missing")
    assert info.value.status_code == 404


def test_task_happy_path(service: WorkflowService) -> None:
    task = service.create_task("实现")
    for status in ("doing", "review", "done"):
        task = service.move_task(task.id, status)
    assert task.status is TaskStatus.DONE


def test_task_illegal_transition_is_409(service: WorkflowService) -> None:
    task = service.create_task("实现")
    with pytest.raises(WorkflowError) as info:
        service.move_task(task.id, "done")
    assert info.value.code == "workflow_task_transition_invalid"
    assert info.value.status_code == 409


def test_task_block_and_unblock(service: WorkflowService) -> None:
    task = service.create_task("实现")
    blocked = service.move_task(task.id, "blocked")
    assert blocked.status is TaskStatus.BLOCKED
    unblocked = service.move_task(blocked.id, "todo")
    assert unblocked.status is TaskStatus.TODO


def test_task_same_status_is_idempotent(service: WorkflowService) -> None:
    task = service.create_task("实现")
    assert service.move_task(task.id, "todo").status is TaskStatus.TODO


def test_run_create_and_get(service: WorkflowService) -> None:
    task = service.create_task("实现")
    run = service.create_run(task.id, "team", agent_key="agent-a", input="做")
    assert run.id.startswith("wfr_")
    assert run.status is RunStatus.QUEUED
    assert run.started_at is None
    assert service.get_run(run.id).task_id == task.id
    assert [item.id for item in service.list_runs(task.id)] == [run.id]


def test_run_unknown_task_rejected(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.create_run("wft_missing", "single")
    assert info.value.status_code == 404


def test_run_invalid_pipeline(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.create_run("", "pipeline-x")
    assert info.value.status_code == 422


def test_stage_transitions_and_seq(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    first = service.append_stage(run.id, "plan")
    second = service.append_stage(run.id, "build")
    assert (first.seq, second.seq) == (1, 2)
    assert first.status is StageStatus.QUEUED

    running = service.transition_stage(first.id, "running")
    assert running.status is StageStatus.RUNNING
    assert running.started_at is not None
    succeeded = service.transition_stage(first.id, "succeeded", output="ok")
    assert succeeded.status is StageStatus.SUCCEEDED
    assert succeeded.output == "ok"
    assert succeeded.ended_at is not None


def test_stage_park_then_resume(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    stage = service.append_stage(run.id, "build", seq=7)
    assert stage.seq == 7
    service.transition_stage(stage.id, "running")
    parked = service.transition_stage(stage.id, "parked")
    assert parked.status is StageStatus.PARKED
    resumed = service.transition_stage(stage.id, "running")
    assert resumed.status is StageStatus.RUNNING


def test_stage_illegal_transition_is_409(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    stage = service.append_stage(run.id, "build")
    with pytest.raises(WorkflowError) as info:
        service.transition_stage(stage.id, "succeeded")
    assert info.value.code == "workflow_stage_transition_invalid"
    assert info.value.status_code == 409


def test_transition_missing_stage(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.transition_stage("wfs_missing", "running")
    assert info.value.status_code == 404


def test_transition_stage_same_status_is_idempotent(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    stage = service.append_stage(run.id, "build")
    assert service.transition_stage(stage.id, "queued").status is StageStatus.QUEUED


def test_stage_error_is_folded_into_output(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    stage = service.append_stage(run.id, "build")
    service.transition_stage(stage.id, "running")
    failed = service.transition_stage(stage.id, "failed", output="boom", error="trace")
    assert failed.output == "boom\ntrace"


def test_stage_from_other_run_rejected(service: WorkflowService) -> None:
    run_a = service.create_run("", "single")
    run_b = service.create_run("", "single")
    stage = service.append_stage(run_a.id, "build")
    with pytest.raises(WorkflowError) as info:
        service.append_artifact(run_b.id, stage.id, "report")
    assert info.value.code == "workflow_stage_mismatch"


def test_append_artifact_all_kinds(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    for kind in ArtifactKind:
        artifact = service.append_artifact(run.id, "", kind.value, summary=kind.value)
        assert artifact.kind is kind
        assert artifact.id.startswith("wfa_")
    detail = service.run_detail(run.id)
    assert len(detail["artifacts"]) == len(ArtifactKind)  # type: ignore[arg-type]


def test_append_artifact_evidence(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    artifact = service.append_artifact(run.id, "", "evidence", path="probe.json")
    assert artifact.kind is ArtifactKind.EVIDENCE
    assert artifact.path == "probe.json"


def test_append_artifact_invalid_kind(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    with pytest.raises(WorkflowError) as info:
        service.append_artifact(run.id, "", "bogus")
    assert info.value.status_code == 422


def test_approval_decide_once(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    approval = service.approvals().request(run.id, "pr")
    assert approval.state.value == "pending"
    decided = service.approvals().decide(approval.id, True, "alice", note="ok")
    assert decided.state.value == "approved"
    assert decided.decided_by == "alice"
    assert decided.decided_at is not None
    with pytest.raises(WorkflowError) as info:
        service.approvals().decide(approval.id, False, "bob")
    assert info.value.code == "workflow_approval_decided"
    assert info.value.status_code == 409


def test_approval_lost_race_is_409(
    service: WorkflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = service.create_run("", "single")
    approval = service.approvals().request(run.id, "pr")
    monkeypatch.setattr(service._approvals._store, "decide", lambda *args, **kwargs: False)
    with pytest.raises(WorkflowError) as info:
        service.approvals().decide(approval.id, True, "alice")
    assert info.value.code == "workflow_approval_decided"


def test_approval_reject(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    approval = service.approvals().request(run.id, "prod")
    rejected = service.approvals().decide(approval.id, False, "bob")
    assert rejected.state.value == "rejected"


def test_approval_unknown(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.approvals().decide("wfp_missing", True, "alice")
    assert info.value.status_code == 404


def test_request_approval_invalid_gate(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    with pytest.raises(WorkflowError) as info:
        service.approvals().request(run.id, "deploy")
    assert info.value.status_code == 422


def test_request_approval_unknown_stage(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    with pytest.raises(WorkflowError) as info:
        service.approvals().request(run.id, "pr", stage_id="wfs_missing")
    assert info.value.status_code == 404


def test_decide_approval_blank_actor(service: WorkflowService) -> None:
    run = service.create_run("", "single")
    approval = service.approvals().request(run.id, "test")
    with pytest.raises(WorkflowError) as info:
        service.approvals().decide(approval.id, True, "  ")
    assert info.value.status_code == 422


def test_run_detail_aggregates(service: WorkflowService) -> None:
    task = service.create_task("实现")
    run = service.create_run(task.id, "goal", input="目标")
    stage = service.append_stage(run.id, "plan")
    service.append_artifact(run.id, stage.id, "note", summary="记录")
    service.approvals().request(run.id, "test")
    detail = service.run_detail(run.id)
    assert detail["run"]["id"] == run.id  # type: ignore[index]
    assert len(detail["stages"]) == 1  # type: ignore[arg-type]
    assert detail["artifacts"][0]["stage_id"] == stage.id  # type: ignore[index]
    assert detail["approvals"][0]["gate"] == "test"  # type: ignore[index]
    assert detail["approvals"][0]["expires_at"] is not None  # type: ignore[index]


def test_run_detail_missing(service: WorkflowService) -> None:
    with pytest.raises(WorkflowError) as info:
        service.run_detail("wfr_missing")
    assert info.value.status_code == 404
