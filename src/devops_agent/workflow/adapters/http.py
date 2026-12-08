from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from devops_agent.workflow.approvals import ApprovalService
from devops_agent.workflow.deploy import DeployService
from devops_agent.workflow.health import HealthService
from devops_agent.workflow.models import WorkflowError
from devops_agent.workflow.project import ProjectService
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


class _ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    repo: str = ""
    branch: str = "main"
    owner: str = ""


class _ServiceBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    image: str = ""
    ports: list[int] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    health_path: str = ""
    env: dict[str, str] = Field(default_factory=dict)


class _DeployBody(BaseModel):
    run_id: str = Field(min_length=1, max_length=100)
    env: Literal["test", "staging", "prod"]
    commit: str = Field(min_length=1, max_length=100)
    image: str = Field(min_length=1, max_length=200)
    project_id: str = ""
    reason: str = ""
    health_path: str = ""


class _DeployFailBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class _RollbackBody(BaseModel):
    reason: str = ""


class _HealthBody(BaseModel):
    base_url: str = ""
    path: str = ""
    timeout_s: float = Field(default=3.0, gt=0, le=60)


def _service() -> WorkflowService:
    return WorkflowService()


def _approvals() -> ApprovalService:
    return ApprovalService()


def _deploys() -> DeployService:
    return DeployService()


def _projects() -> ProjectService:
    return ProjectService()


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


def _resume(request: Request, run_id: str) -> None:
    if getattr(request.app.state, "workflow_refusal", ""):
        return
    _launch(request, run_id)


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
async def _decide_approval(
    approval_id: str, body: _DecisionBody, request: Request
) -> dict[str, Any]:
    """决策审批；批准推进阶段到 succeeded，拒绝打回 failed 并写入原因。"""
    try:
        approval = _approvals().decide(approval_id, body.approved, body.decided_by, body.note)
    except WorkflowError as exc:
        raise _fail(exc) from None
    if body.approved:
        _resume(request, approval.run_id)
    return approval.to_dict()


@router.get("/deploys")
def _list_deploys(run_id: str = "", env: str = "") -> list[dict[str, Any]]:
    """部署单列表；可按运行与环境过滤，created_at 倒序。"""
    try:
        deploys = _deploys().list(run_id, env)
    except WorkflowError as exc:
        raise _fail(exc) from None
    return [deploy.to_dict() for deploy in deploys]


@router.post("/deploys", status_code=201)
def _create_deploy(body: _DeployBody) -> dict[str, Any]:
    """建部署单；prod 会同时生成 pending 的 deploy_gate 审批。"""
    try:
        deploy = _deploys().order(
            body.run_id,
            body.env,
            commit=body.commit,
            image=body.image,
            project_id=body.project_id,
            reason=body.reason,
            health_path=body.health_path,
        )
    except WorkflowError as exc:
        raise _fail(exc) from None
    return deploy.to_dict()


@router.get("/deploys/{deploy_id}")
def _deploy_detail(deploy_id: str) -> dict[str, Any]:
    """部署单详情，含可直接用于回滚的 rollback_point。"""
    try:
        return _deploys().get(deploy_id).to_dict()
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deploys/{deploy_id}/start")
def _start_deploy(deploy_id: str) -> dict[str, Any]:
    """开始执行部署；prod 未获批时返回 409。"""
    try:
        return _deploys().start(deploy_id).to_dict()
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deploys/{deploy_id}/succeed")
def _succeed_deploy(deploy_id: str) -> dict[str, Any]:
    """标记部署成功；部署单记录的 commit 成为下一个回滚点。"""
    try:
        return _deploys().succeed(deploy_id).to_dict()
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deploys/{deploy_id}/fail")
def _fail_deploy(deploy_id: str, body: _DeployFailBody) -> dict[str, Any]:
    """标记部署失败并记录原因；不覆盖上一个成功回滚点。"""
    try:
        return _deploys().fail(deploy_id, body.reason).to_dict()
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deploys/{deploy_id}/rollback", status_code=201)
def _rollback_deploy(deploy_id: str, body: _RollbackBody) -> dict[str, Any]:
    """按部署单的回滚点新建回滚部署单，原部署单标 rolled_back。"""
    try:
        return _deploys().rollback(deploy_id, reason=body.reason).to_dict()
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.get("/projects")
def _list_projects() -> list[dict[str, Any]]:
    return [project.to_dict() for project in _projects().list_all()]


@router.post("/projects", status_code=201)
def _create_project(body: _ProjectBody) -> dict[str, Any]:
    """建项目。"""
    try:
        return (
            _projects()
            .create(body.name, repo_url=body.repo, branch=body.branch, owner=body.owner)
            .to_dict()
        )
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.get("/projects/{project_id}")
def _get_project(project_id: str) -> dict[str, Any]:
    try:
        return _projects().get(project_id).to_dict()
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.get("/projects/{project_id}/services")
def _list_services(project_id: str) -> list[dict[str, Any]]:
    try:
        return [service.to_dict() for service in _projects().services(project_id)]
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.get("/projects/{project_id}/order")
def _service_order(project_id: str) -> dict[str, Any]:
    try:
        return {"order": _projects().service_order(project_id)}
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/projects/{project_id}/services", status_code=201)
def _create_service(project_id: str, body: _ServiceBody) -> dict[str, Any]:
    """建服务；ports/depends_on/env 描述容器与依赖拓扑。"""
    try:
        return (
            _projects()
            .add_service(
                project_id,
                body.name,
                image=body.image,
                ports=body.ports,
                depends_on=body.depends_on,
                health_path=body.health_path,
                env=body.env,
            )
            .to_dict()
        )
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.delete("/services/{service_id}", status_code=204)
def _delete_service(service_id: str) -> None:
    try:
        _projects().remove_service(service_id)
    except WorkflowError as exc:
        raise _fail(exc) from None


@router.post("/deploys/{deploy_id}/health")
def _probe_deploy(deploy_id: str, body: _HealthBody, request: Request) -> dict[str, Any]:
    """按探活路径检查已部署服务；结果写 evidence 产物，失败时产出诊断与回滚建议。"""
    transport = getattr(request.app.state, "workflow_health_transport", None)
    try:
        check = HealthService(_service(), transport=transport).check(
            deploy_id, base_url=body.base_url, path=body.path, timeout_s=body.timeout_s
        )
    except WorkflowError as exc:
        raise _fail(exc) from None
    return check.to_dict()
