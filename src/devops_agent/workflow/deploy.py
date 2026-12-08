from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from devops_agent.workflow.approvals import approval_deadline
from devops_agent.workflow.models import DeployRecord, WorkflowError
from devops_agent.workflow.states import (
    ApprovalGate,
    ApprovalState,
    DeployEnv,
    DeployStatus,
    HealthState,
)
from devops_agent.workflow.store import ApprovalStore, DeployStore, WorkflowStore

_GATED_ENVS = frozenset({DeployEnv.PROD})
_DEFAULT_DEPLOY_TTL_S = 3600
_DEFAULT_HEALTH_PATH = "/health"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def _text(value: object) -> str:
    return str(value or "").strip()


def _parse_env(value: str) -> DeployEnv:
    try:
        return DeployEnv(_text(value).lower())
    except ValueError:
        raise WorkflowError("workflow_invalid", f"env 取值非法: {value}", 422) from None


def requires_approval(env: str) -> bool:
    return _parse_env(env) in _GATED_ENVS


class DeployService:
    def __init__(self, db_path: Path | None = None) -> None:
        self._store = DeployStore(db_path)
        self._runs = WorkflowStore(db_path)
        self._approvals = ApprovalStore(db_path)

    def order(
        self,
        run_id: str,
        env: str,
        *,
        commit: str = "",
        image: str = "",
        reason: str = "",
        health_path: str = "",
        ttl_seconds: int = _DEFAULT_DEPLOY_TTL_S,
    ) -> DeployRecord:
        if self._runs.get_run(run_id) is None:
            raise WorkflowError("workflow_run_not_found", "运行不存在", 404)
        parsed_env = _parse_env(env)
        created_at = _now()
        approval_id = ""
        status = DeployStatus.APPROVED
        if parsed_env in _GATED_ENVS:
            status = DeployStatus.PENDING
            approval_id = self._open_approval(run_id, created_at, ttl_seconds)
        record = {
            "id": _new_id("wfd"),
            "run_id": run_id,
            "env": parsed_env.value,
            "status": status.value,
            "commit_sha": _text(commit),
            "image": _text(image),
            "rollback_point": self._store.last_commit(parsed_env.value),
            "rollback_of": "",
            "approval_id": approval_id,
            "reason": reason,
            "health_path": _text(health_path) or _DEFAULT_HEALTH_PATH,
            "health_state": HealthState.UNKNOWN.value,
            "created_at": created_at,
            "ended_at": None,
        }
        return DeployRecord.from_row(self._store.insert(record))

    def start(self, deploy_id: str) -> DeployRecord:
        deploy = self.get(deploy_id)
        if deploy.env in _GATED_ENVS and not self._approved(deploy):
            raise WorkflowError(
                "workflow_deploy_not_approved", "prod 部署必须 deploy_gate 批准", 409
            )
        if deploy.status not in (DeployStatus.PENDING, DeployStatus.APPROVED):
            raise WorkflowError("workflow_deploy_closed", "部署单已结束", 409)
        return DeployRecord.from_row(self._store.set_status(deploy_id, DeployStatus.DEPLOYING))

    def succeed(self, deploy_id: str, *, commit: str = "") -> DeployRecord:
        deploy = self.get(deploy_id)
        if deploy.status is not DeployStatus.DEPLOYING:
            raise WorkflowError("workflow_deploy_not_running", "部署单不在执行中", 409)
        row = self._store.finish(
            deploy_id,
            status=DeployStatus.SUCCEEDED.value,
            reason="",
            commit=commit,
            ended_at=_now(),
        )
        return DeployRecord.from_row(row)

    def fail(self, deploy_id: str, reason: str) -> DeployRecord:
        deploy = self.get(deploy_id)
        if deploy.status is DeployStatus.SUCCEEDED:
            raise WorkflowError("workflow_deploy_closed", "已成功的部署不能标失败", 409)
        try:
            row = self._store.finish(
                deploy_id,
                status=DeployStatus.FAILED.value,
                reason=reason,
                commit="",
                ended_at=_now(),
            )
        except ValueError as exc:
            raise WorkflowError("workflow_deploy_closed", "部署单已结束", 409) from exc
        return DeployRecord.from_row(row)

    def rollback(self, deploy_id: str, *, reason: str = "") -> DeployRecord:
        source = self.get(deploy_id)
        if not source.rollback_point:
            raise WorkflowError("workflow_deploy_no_rollback_point", "部署单没有回滚点", 409)
        ended_at = _now()
        record = {
            "id": _new_id("wfd"),
            "run_id": source.run_id,
            "env": source.env.value,
            "status": DeployStatus.SUCCEEDED.value,
            "commit_sha": source.rollback_point,
            "image": source.image,
            "rollback_point": source.commit,
            "rollback_of": source.id,
            "approval_id": "",
            "reason": reason or f"rollback of {source.id}",
            "health_path": source.health_path,
            "health_state": HealthState.UNKNOWN.value,
            "created_at": ended_at,
            "ended_at": ended_at,
        }
        try:
            row = self._store.rollback(source=source.to_dict(), record=record)
        except ValueError as exc:
            raise WorkflowError("workflow_deploy_not_rollbackable", "部署单不可回滚", 409) from exc
        return DeployRecord.from_row(row)

    def get(self, deploy_id: str) -> DeployRecord:
        row = self._store.get(deploy_id)
        if row is None:
            raise WorkflowError("workflow_deploy_not_found", "部署单不存在", 404)
        return DeployRecord.from_row(row)

    def list(self, run_id: str = "", env: str = "") -> list[DeployRecord]:
        parsed = _parse_env(env).value if env else None
        return [DeployRecord.from_row(row) for row in self._store.list(run_id, parsed)]

    def rollback_point(self, deploy_id: str) -> str:
        return self.get(deploy_id).rollback_point

    def record_health(
        self, deploy_id: str, *, state: str, path: str, checked_at: str
    ) -> DeployRecord:
        row = self._store.set_health(deploy_id, state=state, path=path, checked_at=checked_at)
        return DeployRecord.from_row(row)

    def _approved(self, deploy: DeployRecord) -> bool:
        if not deploy.approval_id:
            return False
        row = self._approvals.get(deploy.approval_id)
        return row is not None and str(row["state"]) == ApprovalState.APPROVED.value

    def _open_approval(self, run_id: str, requested_at: str, ttl_seconds: int) -> str:
        if ttl_seconds <= 0:
            raise WorkflowError("workflow_invalid", "ttl_seconds 必须为正整数", 422)
        record = {
            "id": _new_id("wfp"),
            "run_id": run_id,
            "stage_id": "",
            "gate": ApprovalGate.PROD.value,
            "state": ApprovalState.PENDING.value,
            "requested_at": requested_at,
            "expires_at": approval_deadline(requested_at, ttl_seconds),
            "decided_at": None,
            "decided_by": "",
            "note": "",
        }
        return str(self._approvals.insert(record)["id"])


__all__ = ["DeployService", "requires_approval"]
