from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from uuid import uuid4

from devops_agent.workflow.models import ApprovalRecord, StageRecord, WorkflowError
from devops_agent.workflow.states import ApprovalGate, ApprovalState
from devops_agent.workflow.store import ApprovalStore, WorkflowStore

_DEFAULT_APPROVAL_TTL_S = 600


@dataclass(frozen=True, slots=True)
class StageGate:
    stage: str
    gate: ApprovalGate
    ttl_seconds: int = 3600


STAGE_GATES: Final[dict[str, StageGate]] = {
    "review": StageGate(stage="review", gate=ApprovalGate.PR),
    "deploy": StageGate(stage="deploy", gate=ApprovalGate.PROD),
}


def stage_gate(stage: str) -> StageGate | None:
    return STAGE_GATES.get(stage.strip().lower())


def gate_for_stage(stage: str) -> ApprovalGate | None:
    found = stage_gate(stage)
    return found.gate if found is not None else None


def approval_deadline(requested_at: str, ttl_seconds: int) -> str:
    return (datetime.fromisoformat(requested_at) + timedelta(seconds=ttl_seconds)).isoformat()


def is_expired(expires_at: str | None, now: str) -> bool:
    return expires_at is not None and expires_at <= now


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def _parse_gate(value: str) -> ApprovalGate:
    try:
        return ApprovalGate(value.strip().lower())
    except ValueError:
        raise WorkflowError("workflow_invalid", f"gate 取值非法: {value}", 422) from None


def _parse_state(value: str) -> ApprovalState:
    try:
        return ApprovalState(value)
    except ValueError:
        raise WorkflowError("workflow_invalid", f"state 取值非法: {value}", 422) from None


class ApprovalService:
    def __init__(self, db_path: Path | None = None) -> None:
        self._store = ApprovalStore(db_path)
        self._runs = WorkflowStore(db_path)

    def request(
        self, run_id: str, gate: str, stage_id: str = "", ttl_seconds: int = 0
    ) -> ApprovalRecord:
        if self._runs.get_run(run_id) is None:
            raise WorkflowError("workflow_run_not_found", "运行不存在", 404)
        parsed_gate = _parse_gate(gate)
        if stage_id:
            self._check_belongs(run_id, stage_id)
        ttl = ttl_seconds or _DEFAULT_APPROVAL_TTL_S
        if ttl <= 0:
            raise WorkflowError("workflow_invalid", "ttl_seconds 必须为正整数", 422)
        requested_at = _now()
        record = {
            "id": _new_id("wfp"),
            "run_id": run_id,
            "stage_id": stage_id,
            "gate": parsed_gate.value,
            "state": ApprovalState.PENDING.value,
            "requested_at": requested_at,
            "expires_at": approval_deadline(requested_at, ttl),
            "decided_at": None,
            "decided_by": "",
            "note": "",
        }
        return ApprovalRecord.from_row(self._store.insert(record))

    def open_stage(
        self,
        stage_id: str,
        gate: str | None = None,
        ttl_seconds: int = _DEFAULT_APPROVAL_TTL_S,
        output: str = "",
    ) -> ApprovalRecord:
        stage = self._stage(stage_id)
        expected = gate_for_stage(stage.name)
        if expected is None:
            raise WorkflowError("workflow_stage_not_gated", f"阶段 {stage.name} 不是审批节点", 409)
        if gate is not None and _parse_gate(gate) is not expected:
            raise WorkflowError(
                "workflow_gate_mismatch", f"阶段 {stage.name} 必须用 {expected} 审批", 409
            )
        if ttl_seconds <= 0:
            raise WorkflowError("workflow_invalid", "ttl_seconds 必须为正整数", 422)
        requested_at = _now()
        record = {
            "id": _new_id("wfp"),
            "run_id": stage.run_id,
            "stage_id": stage.id,
            "gate": expected.value,
            "state": ApprovalState.PENDING.value,
            "requested_at": requested_at,
            "expires_at": approval_deadline(requested_at, ttl_seconds),
            "decided_at": None,
            "decided_by": "",
            "note": "",
        }
        try:
            row = self._store.open_stage(stage_id=stage.id, approval=record, output=output)
        except ValueError as exc:
            raise WorkflowError(
                "workflow_stage_not_running", f"阶段 {stage.name} 当前不可挂起", 409
            ) from exc
        return ApprovalRecord.from_row(row)

    def settle(
        self, approval_id: str, approved: bool, decided_by: str, note: str = ""
    ) -> ApprovalRecord:
        row = self._store.get(approval_id)
        if row is None:
            raise WorkflowError("workflow_approval_not_found", "审批不存在", 404)
        if not str(row["stage_id"]):
            raise WorkflowError("workflow_approval_not_stage_gate", "该审批不挂在阶段上", 409)
        self._require_pending(row)
        reviewer = self._reviewer(str(row["run_id"]), decided_by)
        decision = {
            "id": approval_id,
            "state": (ApprovalState.APPROVED if approved else ApprovalState.REJECTED).value,
            "decided_at": _now(),
            "decided_by": reviewer,
            "note": note,
        }
        try:
            self._store.settle_stage(stage_id=str(row["stage_id"]), approval=decision)
        except ValueError as exc:
            raise WorkflowError("workflow_approval_decided", "审批已决策", 409) from exc
        return ApprovalRecord.from_row(self._store.get(approval_id) or {})

    def decide(
        self, approval_id: str, approved: bool, decided_by: str, note: str = ""
    ) -> ApprovalRecord:
        row = self._store.get(approval_id)
        if row is None:
            raise WorkflowError("workflow_approval_not_found", "审批不存在", 404)
        if str(row["stage_id"]):
            return self.settle(approval_id, approved, decided_by, note)
        self._require_pending(row)
        reviewer = self._reviewer(str(row["run_id"]), decided_by)
        state = ApprovalState.APPROVED if approved else ApprovalState.REJECTED
        decided = self._store.decide(
            approval_id,
            state=state.value,
            decided_at=_now(),
            decided_by=reviewer,
            note=note,
        )
        if not decided:
            raise WorkflowError("workflow_approval_decided", "审批已决策", 409)
        return ApprovalRecord.from_row(self._store.get(approval_id) or {})

    def list(self, run_id: str = "", state: str | None = None) -> list[ApprovalRecord]:
        parsed = None if state is None else _parse_state(state).value
        return [ApprovalRecord.from_row(row) for row in self._store.list(run_id, state=parsed)]

    def lapse(self) -> int:
        return self._store.reap_expired(now=_now())

    def stage_of(self, approval_id: str) -> StageRecord | None:
        row = self._store.get(approval_id)
        if row is None or not str(row["stage_id"]):
            return None
        stage = self._runs.get_stage(str(row["stage_id"]))
        return StageRecord.from_row(stage) if stage is not None else None

    def _require_pending(self, row: dict[str, Any]) -> None:
        if row["state"] == ApprovalState.EXPIRED.value:
            raise WorkflowError("workflow_approval_expired", "审批已过期", 409)
        if row["state"] != ApprovalState.PENDING.value:
            raise WorkflowError("workflow_approval_decided", "审批已决策", 409)
        expires_at = row["expires_at"]
        if is_expired(None if expires_at is None else str(expires_at), _now()):
            self.lapse()
            raise WorkflowError("workflow_approval_expired", "审批已过期", 409)

    def _reviewer(self, run_id: str, decided_by: str) -> str:
        reviewer = decided_by.strip()
        if not reviewer:
            raise WorkflowError("workflow_invalid", "decided_by 不能为空", 422)
        if reviewer in self._participants(run_id):
            raise WorkflowError(
                "workflow_approval_self",
                f"参与者 {reviewer} 不能审批自己的请求",
                409,
            )
        return reviewer

    def _participants(self, run_id: str) -> frozenset[str]:
        keys: set[str] = set()
        run = self._runs.get_run(run_id)
        if run is not None:
            keys.add(str(run["agent_key"]).strip())
        keys.update(str(row["agent_key"]).strip() for row in self._runs.list_stages(run_id))
        keys.discard("")
        return frozenset(keys)

    def _stage(self, stage_id: str) -> StageRecord:
        row = self._runs.get_stage(stage_id)
        if row is None:
            raise WorkflowError("workflow_stage_not_found", "阶段不存在", 404)
        return StageRecord.from_row(row)

    def _check_belongs(self, run_id: str, stage_id: str) -> None:
        stage = self._stage(stage_id)
        if stage.run_id != run_id:
            raise WorkflowError("workflow_stage_mismatch", "阶段不属于该运行", 409)


__all__ = [
    "STAGE_GATES",
    "ApprovalService",
    "StageGate",
    "approval_deadline",
    "gate_for_stage",
    "is_expired",
    "stage_gate",
]
