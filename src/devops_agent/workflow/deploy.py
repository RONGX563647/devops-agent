from __future__ import annotations

from typing import Any

from devops_agent.workflow.delivery_store import DeliveryStore
from devops_agent.workflow.models import WorkflowError
from devops_agent.workflow.project import (
    ProjectService,
    from_json,
    new_id,
    now_iso,
    require_text,
    to_json,
)
from devops_agent.workflow.service import WorkflowService
from devops_agent.workflow.states import (
    ApprovalGate,
    ApprovalState,
    DeployStatus,
    DeployTrigger,
    EnvName,
    deploy_transition_allowed,
)

_TERMINAL = frozenset(
    {
        DeployStatus.SUCCEEDED,
        DeployStatus.FAILED,
        DeployStatus.ROLLED_BACK,
        DeployStatus.CANCELLED,
    }
)

_ACTIVE = frozenset({DeployStatus.BUILDING, DeployStatus.DEPLOYING, DeployStatus.VERIFYING})

_STARTABLE = frozenset({DeployStatus.QUEUED, DeployStatus.AWAITING_CONFIRM})

_ROLLBACKABLE = frozenset({DeployStatus.SUCCEEDED, DeployStatus.FAILED})


def _deploy_status(value: str) -> DeployStatus:
    try:
        return DeployStatus(value)
    except ValueError:
        raise WorkflowError("workflow_invalid", f"status 取值非法: {value}", 422) from None


def _env(value: str) -> EnvName:
    try:
        return EnvName(value)
    except ValueError:
        raise WorkflowError("workflow_invalid", f"env 只能是 test/prod: {value}", 422) from None


def _trigger(value: str) -> DeployTrigger:
    try:
        return DeployTrigger(value)
    except ValueError:
        raise WorkflowError("workflow_invalid", f"trigger 取值非法: {value}", 422) from None


def _decode(row: dict[str, Any]) -> dict[str, Any]:
    verify = from_json(str(row.get("verify_json") or ""), {})
    decoded = {key: value for key, value in row.items() if key != "verify_json"}
    return {
        **decoded,
        "status": str(row["status"]),
        "verify": verify if isinstance(verify, dict) else {},
    }


class DeployService:
    def __init__(
        self,
        store: DeliveryStore | None = None,
        *,
        projects: ProjectService | None = None,
        workflow: WorkflowService | None = None,
    ) -> None:
        self._store = store if store is not None else DeliveryStore()
        self._projects = projects if projects is not None else ProjectService(self._store)
        self._workflow = workflow

    def workflow(self) -> WorkflowService:
        if self._workflow is None:
            self._workflow = WorkflowService()
        return self._workflow

    def create_deployment(
        self,
        project_id: str,
        env: str,
        *,
        trigger: str = "manual",
        version: str = "",
        commit_sha: str = "",
        image: str = "",
        digest: str = "",
        message: str = "",
        operator: str = "",
        run_id: str = "",
        config_hash: str = "",
    ) -> dict[str, Any]:
        self._projects.get_project(project_id)
        parsed_env = _env(env)
        needs_approval = parsed_env is EnvName.PROD
        now = now_iso()
        deployment_id = new_id("wfd")
        record = {
            "id": deployment_id,
            "project_id": project_id,
            "env": parsed_env.value,
            "status": (
                DeployStatus.AWAITING_CONFIRM if needs_approval else DeployStatus.QUEUED
            ).value,
            "trigger": _trigger(trigger).value,
            "version": version,
            "commit_sha": commit_sha,
            "image": image,
            "digest": digest,
            "message": message,
            "operator": operator,
            "rollback_point": "",
            "rollback_of": "",
            "config_hash": config_hash,
            "verify_json": to_json({}),
            "error": "",
            "run_id": run_id,
            "approval_id": "",
            "created_at": now,
            "started_at": None,
            "ended_at": None,
        }
        if needs_approval:
            record["approval_id"] = self._request_prod_approval(deployment_id, run_id)
        return _decode(self._store.insert_deployment(record))

    def _request_prod_approval(self, deployment_id: str, run_id: str) -> str:
        if run_id:
            requested = self.workflow().approvals().request(run_id, ApprovalGate.PROD.value)
            return str(requested.id)
        inserted = self._store.insert_approval(
            {
                "id": new_id("wfp"),
                "run_id": deployment_id,
                "stage_id": "",
                "gate": ApprovalGate.PROD.value,
                "state": ApprovalState.PENDING.value,
                "requested_at": now_iso(),
                "decided_at": None,
                "decided_by": "",
                "note": "",
            }
        )
        return str(inserted["id"])

    def get_deployment(self, deployment_id: str) -> dict[str, Any]:
        row = self._store.get_deployment(deployment_id)
        if row is None:
            raise WorkflowError("workflow_deployment_not_found", "部署单不存在", 404)
        return _decode(row)

    def list_deployments(
        self,
        *,
        project_id: str | None = None,
        env: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        if env is not None:
            _env(env)
        if status is not None:
            _deploy_status(status)
        rows = self._store.list_deployments(project_id=project_id, env=env, status=status)
        return [_decode(row) for row in rows]

    def transition(self, deployment_id: str, status: str, **fields: Any) -> dict[str, Any]:
        current_row = self.get_deployment(deployment_id)
        current = _deploy_status(str(current_row["status"]))
        target = _deploy_status(status)
        if not deploy_transition_allowed(current, target):
            raise WorkflowError(
                "workflow_deploy_transition_invalid",
                f"部署单不能从 {current} 迁移到 {target}",
                409,
            )
        patches = self._transition_patches(deployment_id, current_row, target, fields)
        self._store.update_deployment(deployment_id, status=target.value, **patches)
        return self.get_deployment(deployment_id)

    def _transition_patches(
        self,
        deployment_id: str,
        current: dict[str, Any],
        target: DeployStatus,
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        patches: dict[str, Any] = dict(fields)
        if target is DeployStatus.BUILDING:
            patches.setdefault("started_at", now_iso())
        if target in _TERMINAL:
            patches.setdefault("ended_at", now_iso())
        if target is DeployStatus.SUCCEEDED:
            patches.setdefault("rollback_point", self._rollback_point(deployment_id, current))
        return patches

    def _rollback_point(self, deployment_id: str, current: dict[str, Any]) -> str:
        previous = self._store.latest_succeeded_deployment(
            str(current["project_id"]), str(current["env"]), exclude_id=deployment_id
        )
        return str(previous["id"]) if previous is not None else ""

    def mark_running(self, deployment_id: str) -> dict[str, Any]:
        current = _deploy_status(str(self.get_deployment(deployment_id)["status"]))
        if current not in _STARTABLE:
            raise WorkflowError(
                "workflow_deploy_transition_invalid",
                f"只有 queued / awaiting_confirm 能开始构建，当前 {current}",
                409,
            )
        return self.transition(deployment_id, DeployStatus.BUILDING.value)

    def mark_succeeded(
        self, deployment_id: str, image: str, digest: str, verify: dict[str, Any]
    ) -> dict[str, Any]:
        current = self.get_deployment(deployment_id)
        patches: dict[str, Any] = {
            "image": image,
            "digest": digest,
            "verify_json": to_json(verify),
            "rollback_point": self._rollback_point(deployment_id, current),
        }
        if _deploy_status(str(current["status"])) is DeployStatus.SUCCEEDED:
            self._store.update_deployment(deployment_id, **patches)
        else:
            self.transition(deployment_id, DeployStatus.SUCCEEDED.value, **patches)
        return self.get_deployment(deployment_id)

    def record_verification(self, deployment_id: str, report: dict[str, Any]) -> dict[str, Any]:
        current = self.get_deployment(deployment_id)
        merged = dict(current["verify"])
        merged["probe"] = report
        merged["ok"] = bool(report.get("ok"))
        self._store.update_deployment(deployment_id, verify_json=to_json(merged))
        return self.get_deployment(deployment_id)

    def mark_failed(self, deployment_id: str, error: str) -> dict[str, Any]:
        current = _deploy_status(str(self.get_deployment(deployment_id)["status"]))
        if current not in _ACTIVE:
            raise WorkflowError(
                "workflow_deploy_transition_invalid",
                f"只有 building / deploying / verifying 能标记失败，当前 {current}",
                409,
            )
        return self.transition(deployment_id, DeployStatus.FAILED.value, error=error)

    def create_rollback(self, deployment_id: str, operator: str) -> dict[str, Any]:
        source = self.get_deployment(deployment_id)
        current = _deploy_status(str(source["status"]))
        if current not in _ROLLBACKABLE:
            raise WorkflowError("workflow_rollback_invalid", f"不能从 {current} 发起回滚", 409)
        target_id = str(source.get("rollback_point") or "")
        target = self._store.get_deployment(target_id) if target_id else None
        if target is None:
            raise WorkflowError(
                "workflow_rollback_unavailable",
                f"没有可用的回滚点: {target_id or '(空)'}",
                409,
            )
        reviewer = require_text(operator, "operator")
        now = now_iso()
        record = {
            "id": new_id("wfd"),
            "project_id": str(source["project_id"]),
            "env": str(source["env"]),
            "status": DeployStatus.QUEUED.value,
            "trigger": DeployTrigger.MANUAL.value,
            "version": str(target["version"]),
            "commit_sha": str(target["commit_sha"]),
            "image": str(target["image"]),
            "digest": str(target["digest"]),
            "message": f"rollback of {deployment_id}",
            "operator": reviewer,
            "rollback_point": target_id,
            "rollback_of": deployment_id,
            "config_hash": str(target["config_hash"]),
            "verify_json": to_json({}),
            "error": "",
            "run_id": "",
            "approval_id": "",
            "created_at": now,
            "started_at": None,
            "ended_at": None,
        }
        self.transition(deployment_id, DeployStatus.ROLLING_BACK.value)
        return _decode(self._store.insert_deployment(record))

    def deployment_detail(self, deployment_id: str) -> dict[str, Any]:
        deployment = self.get_deployment(deployment_id)
        project_id = str(deployment["project_id"])
        point = str(deployment.get("rollback_point") or "")
        target_row = self._store.get_deployment(point) if point else None
        return {
            "deployment": deployment,
            "project": self._projects.get_project(project_id),
            "services": self._projects.list_services(project_id),
            "verify": deployment["verify"],
            "rollback_target": _decode(target_row) if target_row is not None else None,
        }


__all__ = ["DeployService"]
