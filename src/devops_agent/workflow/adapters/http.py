from __future__ import annotations

from typing import Any, Literal, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from devops_agent.workflow.approvals import ApprovalService
from devops_agent.workflow.models import WorkflowError
from devops_agent.workflow.runner import DeploymentRunner, LocalProbeRunner
from devops_agent.workflow.service import WorkflowService

router = APIRouter(prefix="/api/workflow", tags=["workflow"])


class _TaskBody(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    priority: Literal["P0", "P1", "P2", "P3"] = "P2"
    project_id: str = ""
    workspace_id: str = ""
    source: str = "manual"
    source_ref: str = ""
    assignee: str = ""


class _TaskMoveBody(BaseModel):
    status: Literal["todo", "doing", "review", "done", "blocked"]


class _RunBody(BaseModel):
    task_id: str = ""
    pipeline: Literal["single", "team", "goal"]
    agent_key: str = ""
    input: str = ""


class _ApprovalBody(BaseModel):
    gate: Literal["pr", "test", "prod"]
    stage_id: str = ""
    ttl_seconds: int = 600


class _DecisionBody(BaseModel):
    approved: bool
    decided_by: str = Field(min_length=1, max_length=200)
    note: str = ""


class _StageGateBody(BaseModel):
    gate: Literal["pr", "test", "prod"] | None = None
    ttl_seconds: int = Field(default=600, gt=0, le=86400)


def _service() -> WorkflowService:
    return WorkflowService()


def _approvals() -> ApprovalService:
    return ApprovalService()


def _fail(exc: WorkflowError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
    )


def _launch(request: Request, run_id: str) -> None:
    launcher = getattr(request.app.state, "workflow_launcher", None)
    refusal = getattr(request.app.state, "workflow_refusal", "")
    if refusal:
        raise HTTPException(
            status_code=503, detail={"code": "workflow_runner_refused", "message": refusal}
        )
    if launcher is not None:
        launcher.launch(run_id)


@router.get("/tasks")
def _list_tasks(
    status: str | None = None,
    project_id: str | None = None,
) -> list[dict[str, Any]]:
    """任务列表；可按状态与项目过滤。"""
    try:
        tasks = _service().list_tasks(status=status, project_id=project_id)
    except WorkflowError as exc:
        raise _fail(exc) from None
    return [task.to_dict() for task in tasks]


@router.post("/tasks", status_code=201)
def _create_task(body: _TaskBody) -> dict[str, Any]:
    """新建任务，初始状态为 todo。"""
    try:
        task = _service().create_task(
            body.title,
            description=body.description,
            priority=body.priority,
            project_id=body.project_id,
            workspace_id=body.workspace_id,
            source=body.source,
            source_ref=body.source_ref,
            assignee=body.assignee,
        )
    except WorkflowError as exc:
        raise _fail(exc) from None
    return task.to_dict()


@router.patch("/tasks/{task_id}")
def _move_task(task_id: str, body: _TaskMoveBody) -> dict[str, Any]:
    """推进任务状态；非法迁移返回 409。"""
    try:
        return _service().move_task(task_id, body.status).to_dict()
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.get("/runs")
def _list_runs(task_id: str | None = None) -> list[dict[str, Any]]:
    """运行列表；可按任务过滤。"""
    return [run.to_dict() for run in _service().list_runs(task_id)]


@router.post("/runs", status_code=202)
async def _create_run(body: _RunBody, request: Request) -> dict[str, Any]:
    """新建运行并以 202 受理；离屏执行器接单后由后台任务推进。"""
    try:
        run = _service().create_run(
            body.task_id, body.pipeline, agent_key=body.agent_key, input=body.input
        )
    except WorkflowError as exc:
        raise _fail(exc) from None
    try:
        _launch(request, run.id)
    except HTTPException:
        _service().transition_run(run.id, "failed", error="workflow_runner_refused")
        raise
    return run.to_dict()


@router.get("/runs/{run_id}")
def _run_detail(run_id: str) -> dict[str, Any]:
    """运行详情：run + stages + artifacts + approvals 一次取全。"""
    try:
        return _service().run_detail(run_id)
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/runs/{run_id}/approvals", status_code=201)
def _request_approval(run_id: str, body: _ApprovalBody) -> dict[str, Any]:
    """发起人工审批；带 stage_id 时阶段先停在 awaiting_approval。"""
    try:
        approval = _approvals().request(run_id, body.gate, body.stage_id, body.ttl_seconds)
    except WorkflowError as exc:
        raise _fail(exc) from None
    return approval.to_dict()


@router.get("/approvals")
def _list_approvals(run_id: str = "", state: str | None = None) -> list[dict[str, Any]]:
    """审批列表；可按运行与状态过滤，requested_at 倒序。"""
    try:
        approvals = _approvals().list(run_id, state)
    except WorkflowError as exc:
        raise _fail(exc) from None
    return [approval.to_dict() for approval in approvals]


@router.post("/stages/{stage_id}/approval", status_code=201)
def _open_stage_approval(stage_id: str, body: _StageGateBody) -> dict[str, Any]:
    """在阶段边界开审批；阶段转 awaiting_approval，运行转 parked 等待人工决策。"""
    try:
        approval = _approvals().open_stage(stage_id, gate=body.gate, ttl_seconds=body.ttl_seconds)
    except WorkflowError as exc:
        raise _fail(exc) from None
    return approval.to_dict()


@router.post("/approvals/{approval_id}/decision")
def _decide_approval(approval_id: str, body: _DecisionBody) -> dict[str, Any]:
    """决策审批；批准推进阶段到 succeeded，拒绝打回 failed 并写入原因。"""
    try:
        approval = _approvals().decide(approval_id, body.approved, body.decided_by, body.note)
    except WorkflowError as exc:
        raise _fail(exc) from None
    return approval.to_dict()


class _ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    repo: str = ""
    branch: str = "main"
    owner: str = ""
    workspace_id: str = ""


class _ServiceBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    image: str = ""
    ports: list[int] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    health_path: str = "/health"
    resources: str = ""
    env: dict[str, str] = Field(default_factory=dict)


class _DeploymentBody(BaseModel):
    project_id: str = Field(min_length=1, max_length=100)
    env: Literal["test", "prod"]
    trigger: Literal["feature", "main", "tag", "manual"] = "manual"
    version: str = ""
    commit_sha: str = ""
    image: str = ""
    digest: str = ""
    message: str = ""
    operator: str = ""
    run_id: str = ""
    config_hash: str = ""


class _DeployTransitionBody(BaseModel):
    status: Literal[
        "queued",
        "awaiting_confirm",
        "building",
        "deploying",
        "verifying",
        "succeeded",
        "failed",
        "rolling_back",
        "rolled_back",
        "cancelled",
    ]
    error: str = ""
    image: str = ""
    digest: str = ""


class _RollbackBody(BaseModel):
    operator: str = Field(min_length=1, max_length=200)


class _VerifyBody(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    attempts: int = Field(default=3, ge=1, le=10)
    timeout_s: float = Field(default=2.0, gt=0, le=30)


def _runner(request: Request) -> DeploymentRunner:
    runner = getattr(request.app.state, "deployment_runner", None)
    if runner is not None:
        return cast(DeploymentRunner, runner)
    return LocalProbeRunner()


@router.get("/projects")
def _list_projects() -> list[dict[str, Any]]:
    """项目列表，附带每个项目的服务数。"""
    projects = _service().projects
    return [
        {**project, "service_count": len(projects.list_services(project["id"]))}
        for project in projects.list_projects()
    ]


@router.post("/projects", status_code=201)
def _create_project(body: _ProjectBody) -> dict[str, Any]:
    """新建项目；同名项目返回 409。"""
    try:
        project = _service().projects.create_project(
            body.name,
            repo=body.repo,
            branch=body.branch,
            owner=body.owner,
            workspace_id=body.workspace_id,
        )
    except WorkflowError as exc:
        raise _fail(exc) from None
    return project


@router.get("/projects/{project_id}")
def _project_detail(project_id: str) -> dict[str, Any]:
    """项目详情：项目本身加服务清单。"""
    try:
        service = _service().projects
        project = service.get_project(project_id)
        return {"project": project, "services": service.list_services(project_id)}
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/projects/{project_id}/services", status_code=201)
def _add_service(project_id: str, body: _ServiceBody) -> dict[str, Any]:
    """给项目加服务；同名服务返回 409，端口与健康检查路径非法返回 422。"""
    try:
        service = _service().projects.add_service(
            project_id,
            body.name,
            image=body.image,
            ports=body.ports,
            depends_on=body.depends_on,
            health_path=body.health_path,
            resources=body.resources,
            env=body.env,
        )
    except WorkflowError as exc:
        raise _fail(exc) from None
    return service


@router.get("/projects/{project_id}/services")
def _list_services(project_id: str) -> list[dict[str, Any]]:
    """项目下的服务清单。"""
    try:
        return _service().projects.list_services(project_id)
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.get("/deployments")
def _list_deployments(
    project_id: str | None = None,
    env: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """部署单列表；可按项目、环境、状态过滤。"""
    try:
        return _service().deployments.list_deployments(
            project_id=project_id, env=env, status=status
        )
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deployments", status_code=201)
def _create_deployment(body: _DeploymentBody) -> dict[str, Any]:
    """新建部署单；prod 直接进入 awaiting_confirm 并返回 approval_id。"""
    try:
        deployment = _service().deployments.create_deployment(
            body.project_id,
            body.env,
            trigger=body.trigger,
            version=body.version,
            commit_sha=body.commit_sha,
            image=body.image,
            digest=body.digest,
            message=body.message,
            operator=body.operator,
            run_id=body.run_id,
            config_hash=body.config_hash,
        )
    except WorkflowError as exc:
        raise _fail(exc) from None
    return deployment


@router.get("/deployments/{deployment_id}")
def _deployment_detail(deployment_id: str) -> dict[str, Any]:
    """部署单详情：部署单 + 项目 + 服务 + 验证证据 + 回滚目标。"""
    try:
        return _service().deployments.deployment_detail(deployment_id)
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deployments/{deployment_id}/transition")
def _transition_deployment(deployment_id: str, body: _DeployTransitionBody) -> dict[str, Any]:
    """推进部署单状态；非法迁移返回 409。"""
    try:
        patches: dict[str, Any] = {}
        for name in ("error", "image", "digest"):
            value = getattr(body, name)
            if value:
                patches[name] = value
        return _service().deployments.transition(deployment_id, body.status, **patches)
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deployments/{deployment_id}/rollback", status_code=201)
def _rollback_deployment(deployment_id: str, body: _RollbackBody) -> dict[str, Any]:
    """从 succeeded / failed 发起回滚；没有回滚点返回 409。"""
    try:
        return _service().deployments.create_rollback(deployment_id, body.operator)
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deployments/{deployment_id}/verify")
def _verify_deployment(deployment_id: str, body: _VerifyBody, request: Request) -> dict[str, Any]:
    """探测部署可用性并回写 verify_json；探测目标受限。"""
    try:
        deployments = _service().deployments
        deployment = deployments.get_deployment(deployment_id)
        report = _runner(request).verify(body.url, attempts=body.attempts, timeout_s=body.timeout_s)
        deployments.record_verification(deployment_id, report)
    except WorkflowError as exc:
        raise _fail(exc) from None
    return {"deployment": deployment, "verify": report}
