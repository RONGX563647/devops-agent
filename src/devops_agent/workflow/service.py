from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, TypeVar, cast
from uuid import uuid4

from devops_agent.workflow.models import (
    ApprovalRecord,
    ArtifactRecord,
    RunRecord,
    StageRecord,
    TaskRecord,
    WorkflowError,
)
from devops_agent.workflow.states import (
    ApprovalGate,
    ApprovalState,
    ArtifactKind,
    RunStatus,
    StageStatus,
    TaskStatus,
    run_transition_allowed,
    stage_transition_allowed,
    task_transition_allowed,
)
from devops_agent.workflow.store import WorkflowStore

_EnumT = TypeVar("_EnumT")

_PRIORITIES = frozenset({"P0", "P1", "P2", "P3"})
_PIPELINES = frozenset({"single", "team", "goal"})
_TERMINAL_RUNS = frozenset(
    {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED}
)
_TERMINAL_STAGES = frozenset({StageStatus.SUCCEEDED, StageStatus.FAILED, StageStatus.SKIPPED})

_INTERRUPTED_REASON = "Interrupted: 进程重启，运行未收尾"


def _text_or_none(value: object) -> str | None:
    return None if value is None else str(value)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def _parse_enum(enum_cls: type[_EnumT], value: str, field: str) -> _EnumT:
    try:
        return enum_cls(value)  # type: ignore[call-arg]
    except ValueError:
        raise WorkflowError("workflow_invalid", f"{field} 取值非法: {value}", 422) from None


def _require_text(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        raise WorkflowError("workflow_invalid", f"{field} 不能为空", 422)
    return text


def _stage_text(output: str, error: str) -> str:
    parts = [part for part in (output, error) if part]
    return "\n".join(parts)


class WorkflowService:
    def __init__(self, db_path: Path | None = None) -> None:
        self._store = WorkflowStore(db_path)

    def create_task(
        self,
        title: str,
        *,
        description: str = "",
        priority: str = "P2",
        project_id: str = "",
        workspace_id: str = "",
        source: str = "manual",
        source_ref: str = "",
        assignee: str = "",
    ) -> TaskRecord:
        clean_title = _require_text(title, "title")
        if priority not in _PRIORITIES:
            raise WorkflowError("workflow_invalid", f"priority 取值非法: {priority}", 422)
        now = _now()
        record = {
            "id": _new_id("wft"),
            "workspace_id": workspace_id,
            "project_id": project_id,
            "title": clean_title,
            "description": description,
            "status": TaskStatus.TODO.value,
            "priority": priority,
            "source": source,
            "source_ref": source_ref,
            "assignee": assignee,
            "created_at": now,
            "updated_at": now,
        }
        return TaskRecord.from_row(self._store.insert_task(record))

    def list_tasks(
        self, status: str | None = None, project_id: str | None = None
    ) -> list[TaskRecord]:
        if status is not None:
            _parse_enum(TaskStatus, status, "status")
        rows = self._store.list_tasks(status=status, project_id=project_id)
        return [TaskRecord.from_row(row) for row in rows]

    def get_task(self, task_id: str) -> TaskRecord:
        row = self._store.get_task(task_id)
        if row is None:
            raise WorkflowError("workflow_task_not_found", "任务不存在", 404)
        return TaskRecord.from_row(row)

    def move_task(self, task_id: str, status: str) -> TaskRecord:
        task = self.get_task(task_id)
        target = _parse_enum(TaskStatus, status, "status")
        if not task_transition_allowed(task.status, target):
            raise WorkflowError(
                "workflow_task_transition_invalid",
                f"任务不能从 {task.status} 迁移到 {target}",
                409,
            )
        self._store.update_task_status(task_id, target.value, _now())
        return self.get_task(task_id)

    def create_run(
        self, task_id: str, pipeline: str, agent_key: str = "", input: str = ""
    ) -> RunRecord:
        if pipeline not in _PIPELINES:
            raise WorkflowError("workflow_invalid", f"pipeline 取值非法: {pipeline}", 422)
        if task_id:
            self.get_task(task_id)
        record = {
            "id": _new_id("wfr"),
            "task_id": task_id,
            "pipeline": pipeline,
            "agent_key": agent_key,
            "status": RunStatus.QUEUED.value,
            "input": input,
            "output": "",
            "error": "",
            "created_at": _now(),
            "started_at": None,
            "ended_at": None,
        }
        return RunRecord.from_row(self._store.insert_run(record))

    def get_run(self, run_id: str) -> RunRecord:
        row = self._store.get_run(run_id)
        if row is None:
            raise WorkflowError("workflow_run_not_found", "运行不存在", 404)
        return RunRecord.from_row(row)

    def transition_run(
        self, run_id: str, status: str, output: str = "", error: str = ""
    ) -> RunRecord:
        current_row = self._store.get_run(run_id)
        if current_row is None:
            raise WorkflowError("workflow_run_not_found", "运行不存在", 404)
        current = RunStatus(current_row["status"])
        target = _parse_enum(RunStatus, status, "status")
        if not run_transition_allowed(current, target):
            raise WorkflowError(
                "workflow_run_transition_invalid",
                f"运行不能从 {current} 迁移到 {target}",
                409,
            )
        now = _now()
        started_at = current_row["started_at"] or (now if target is RunStatus.RUNNING else None)
        ended_at = now if target in _TERMINAL_RUNS else current_row["ended_at"]
        self._store.update_run(
            run_id,
            status=target.value,
            output=output or str(current_row["output"]),
            error=error,
            started_at=_text_or_none(started_at),
            ended_at=_text_or_none(ended_at),
        )
        return self.get_run(run_id)

    def reap_interrupted_runs(self) -> int:
        return self._store.interrupt_runs(ended_at=_now(), reason=_INTERRUPTED_REASON)

    def list_runs(self, task_id: str | None = None) -> list[RunRecord]:
        return [RunRecord.from_row(row) for row in self._store.list_runs(task_id)]

    def append_stage(
        self,
        run_id: str,
        name: str,
        agent_key: str = "",
        seq: int | None = None,
        input: str = "",
    ) -> StageRecord:
        self.get_run(run_id)
        clean_name = _require_text(name, "name")
        record = {
            "id": _new_id("wfs"),
            "run_id": run_id,
            "seq": seq,
            "name": clean_name,
            "agent_key": agent_key,
            "status": StageStatus.QUEUED.value,
            "attempt": 1,
            "input": input,
            "output": "",
            "started_at": None,
            "ended_at": None,
        }
        return StageRecord.from_row(self._store.insert_stage(record))

    def transition_stage(
        self, stage_id: str, status: str, output: str = "", error: str = ""
    ) -> StageRecord:
        row = self._store.get_stage(stage_id)
        if row is None:
            raise WorkflowError("workflow_stage_not_found", "阶段不存在", 404)
        current = StageStatus(row["status"])
        target = _parse_enum(StageStatus, status, "status")
        if not stage_transition_allowed(current, target):
            raise WorkflowError(
                "workflow_stage_transition_invalid",
                f"阶段不能从 {current} 迁移到 {target}",
                409,
            )
        now = _now()
        started_at = row["started_at"] or (now if target == StageStatus.RUNNING else None)
        ended_at = now if target in _TERMINAL_STAGES else row["ended_at"]
        self._store.update_stage(
            stage_id,
            status=target.value,
            output=_stage_text(output, error),
            started_at=cast(str | None, started_at),
            ended_at=cast(str | None, ended_at),
        )
        updated = self._store.get_stage(stage_id)
        return StageRecord.from_row(updated or {})

    def append_artifact(
        self,
        run_id: str,
        stage_id: str,
        kind: str,
        path: str = "",
        sha256: str = "",
        summary: str = "",
    ) -> ArtifactRecord:
        self.get_run(run_id)
        parsed_kind = _parse_enum(ArtifactKind, kind, "kind")
        self._check_stage_belongs(run_id, stage_id)
        record = {
            "id": _new_id("wfa"),
            "run_id": run_id,
            "stage_id": stage_id,
            "kind": parsed_kind.value,
            "path": path,
            "sha256": sha256,
            "summary": summary,
            "created_at": _now(),
        }
        return ArtifactRecord.from_row(self._store.insert_artifact(record))

    def request_approval(self, run_id: str, gate: str, stage_id: str = "") -> ApprovalRecord:
        self.get_run(run_id)
        parsed_gate = _parse_enum(ApprovalGate, gate, "gate")
        self._check_stage_belongs(run_id, stage_id)
        record = {
            "id": _new_id("wfp"),
            "run_id": run_id,
            "stage_id": stage_id,
            "gate": parsed_gate.value,
            "state": ApprovalState.PENDING.value,
            "requested_at": _now(),
            "decided_at": None,
            "decided_by": "",
            "note": "",
        }
        return ApprovalRecord.from_row(self._store.insert_approval(record))

    def decide_approval(
        self, approval_id: str, approved: bool, decided_by: str, note: str = ""
    ) -> ApprovalRecord:
        row = self._store.get_approval(approval_id)
        if row is None:
            raise WorkflowError("workflow_approval_not_found", "审批不存在", 404)
        if row["state"] != ApprovalState.PENDING.value:
            raise WorkflowError("workflow_approval_decided", "审批已决策", 409)
        reviewer = _require_text(decided_by, "decided_by")
        state = ApprovalState.APPROVED if approved else ApprovalState.REJECTED
        decided = self._store.decide_approval(
            approval_id,
            state=state.value,
            decided_at=_now(),
            decided_by=reviewer,
            note=note,
        )
        if not decided:
            raise WorkflowError("workflow_approval_decided", "审批已决策", 409)
        updated = self._store.get_approval(approval_id)
        return ApprovalRecord.from_row(updated or {})

    def get_stage(self, stage_id: str) -> StageRecord:
        row = self._store.get_stage(stage_id)
        if row is None:
            raise WorkflowError("workflow_stage_not_found", "阶段不存在", 404)
        return StageRecord.from_row(row)

    def run_detail(self, run_id: str) -> dict[str, object]:
        run = self.get_run(run_id)
        return {
            "run": run.to_dict(),
            "stages": [
                StageRecord.from_row(row).to_dict() for row in self._store.list_stages(run_id)
            ],
            "artifacts": [
                ArtifactRecord.from_row(row).to_dict() for row in self._store.list_artifacts(run_id)
            ],
            "approvals": [
                ApprovalRecord.from_row(row).to_dict() for row in self._store.list_approvals(run_id)
            ],
        }

    def _check_stage_belongs(self, run_id: str, stage_id: str) -> None:
        if not stage_id:
            return
        row = self._store.get_stage(stage_id)
        if row is None:
            raise WorkflowError("workflow_stage_not_found", "阶段不存在", 404)
        if row["run_id"] != run_id:
            raise WorkflowError("workflow_stage_mismatch", "阶段不属于该运行", 409)


class WorkflowServiceFactory(Protocol):
    def __call__(self) -> WorkflowService: ...


__all__ = ["WorkflowService", "WorkflowServiceFactory"]
