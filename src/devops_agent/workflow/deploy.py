from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from devops_agent.config import env_bool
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
_POLICY_ENVS = frozenset({DeployEnv.TEST})
_POLICY_ACTOR = "policy:test"
_POLICY_NOTE = "test 环境按策略自动通过"
_TEST_AUTO_APPROVE_ENV = "DEVOPS_AGENT_DEPLOY_TEST_AUTO_APPROVE"
_DEFAULT_DEPLOY_TTL_S = 3600
_DEFAULT_HEALTH_PATH = "/health"


def env_policy_auto_approve(env: DeployEnv) -> bool:
    if env not in _POLICY_ENVS:
        return False
    return env_bool(_TEST_AUTO_APPROVE_ENV, True)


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
        project_id: str = "",
        reason: str = "",
        health_path: str = "",
        ttl_seconds: int = _DEFAULT_DEPLOY_TTL_S,
    ) -> DeployRecord:
        run = self._runs.get_run(run_id)
        if run is None:
            raise WorkflowError("workflow_run_not_found", "运行不存在", 404)
        clean_commit = _text(commit)
        clean_image = _text(image)
        if not clean_commit or not clean_image:
            raise WorkflowError(
                "workflow_deploy_incomplete", "部署单必须同时包含 commit 与 image", 422
            )
        parsed_env = _parse_env(env)
        scope = _text(project_id) or self._project_of(run)
        created_at = _now()
        approval_id = self._deploy_approval(run_id, parsed_env, created_at, ttl_seconds)
        status = DeployStatus.APPROVED if parsed_env not in _GATED_ENVS else DeployStatus.PENDING
        record = {
            "id": _new_id("wfd"),
            "run_id": run_id,
            "project_id": scope,
            "env": parsed_env.value,
            "status": status.value,
            "commit_sha": clean_commit,
            "image": clean_image,
            "rollback_point": self._store.last_succeeded_deploy(scope, parsed_env.value),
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
        try:
            row = self._store.begin(deploy_id, project_id=deploy.project_id, env=deploy.env.value)
        except ValueError as exc:
            raise WorkflowError("workflow_deploy_closed", "部署单已结束", 409) from exc
        return DeployRecord.from_row(row)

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
        target = self._store.get(source.rollback_point)
        if target is None:
            raise WorkflowError(
                "workflow_deploy_no_rollback_point", "回滚点指向的部署单不存在", 409
            )
        ended_at = _now()
        record = {
            "id": _new_id("wfd"),
            "run_id": source.run_id,
            "project_id": source.project_id,
            "env": source.env.value,
            "status": DeployStatus.SUCCEEDED.value,
            "commit_sha": str(target["commit_sha"]),
            "image": str(target["image"]),
            "rollback_point": source.id,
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

    def _project_of(self, run: dict[str, object]) -> str:
        task_id = str(run.get("task_id") or "")
        if not task_id:
            return ""
        task = self._runs.get_task(task_id)
        return "" if task is None else str(task["project_id"])

    def _deploy_approval(
        self,
        run_id: str,
        env: DeployEnv,
        requested_at: str,
        ttl_seconds: int,
    ) -> str:
        if env in _GATED_ENVS or env in _POLICY_ENVS:
            return self._open_approval(run_id, env, requested_at, ttl_seconds)
        return ""

    def _open_approval(
        self,
        run_id: str,
        env: DeployEnv,
        requested_at: str,
        ttl_seconds: int,
    ) -> str:
        if ttl_seconds <= 0:
            raise WorkflowError("workflow_invalid", "ttl_seconds 必须为正整数", 422)
        policy = env in _POLICY_ENVS and env_policy_auto_approve(env)
        record = {
            "id": _new_id("wfp"),
            "run_id": run_id,
            "stage_id": "",
            "gate": ApprovalGate.PROD.value if env in _GATED_ENVS else ApprovalGate.TEST.value,
            "state": ApprovalState.APPROVED.value if policy else ApprovalState.PENDING.value,
            "requested_at": requested_at,
            "expires_at": approval_deadline(requested_at, ttl_seconds),
            "decided_at": requested_at if policy else None,
            "decided_by": _POLICY_ACTOR if policy else "",
            "note": _POLICY_NOTE if policy else "",
        }
        return str(self._approvals.insert(record)["id"])


__all__ = ["DeployService", "requires_approval"]
