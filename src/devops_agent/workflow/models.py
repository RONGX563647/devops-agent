from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from devops_agent.workflow.states import (
    ApprovalGate,
    ApprovalState,
    ArtifactKind,
    DeployEnv,
    DeployStatus,
    HealthState,
    RunStatus,
    StageStatus,
    TaskStatus,
)


class WorkflowError(Exception):
    def __init__(self, code: str, message: str = "", status_code: int = 409) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class TaskRecord:
    id: str
    workspace_id: str
    project_id: str
    title: str
    description: str
    status: TaskStatus
    priority: str
    source: str
    source_ref: str
    assignee: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> TaskRecord:
        return cls(
            id=str(row["id"]),
            workspace_id=str(row["workspace_id"]),
            project_id=str(row["project_id"]),
            title=str(row["title"]),
            description=str(row["description"]),
            status=TaskStatus(row["status"]),
            priority=str(row["priority"]),
            source=str(row["source"]),
            source_ref=str(row["source_ref"]),
            assignee=str(row["assignee"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RunRecord:
    id: str
    task_id: str
    pipeline: str
    agent_key: str
    status: RunStatus
    input: str
    output: str
    error: str
    created_at: str
    started_at: str | None
    ended_at: str | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> RunRecord:
        return cls(
            id=str(row["id"]),
            task_id=str(row["task_id"]),
            pipeline=str(row["pipeline"]),
            agent_key=str(row["agent_key"]),
            status=RunStatus(row["status"]),
            input=str(row["input"]),
            output=str(row["output"]),
            error=str(row["error"]),
            created_at=str(row["created_at"]),
            started_at=row["started_at"],
            ended_at=row["ended_at"],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class StageRecord:
    id: str
    run_id: str
    seq: int
    name: str
    agent_key: str
    status: StageStatus
    attempt: int
    input: str
    output: str
    started_at: str | None
    ended_at: str | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> StageRecord:
        return cls(
            id=str(row["id"]),
            run_id=str(row["run_id"]),
            seq=int(row["seq"]),
            name=str(row["name"]),
            agent_key=str(row["agent_key"]),
            status=StageStatus(row["status"]),
            attempt=int(row["attempt"]),
            input=str(row["input"]),
            output=str(row["output"]),
            started_at=row["started_at"],
            ended_at=row["ended_at"],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    id: str
    run_id: str
    stage_id: str
    kind: ArtifactKind
    path: str
    sha256: str
    summary: str
    created_at: str

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> ArtifactRecord:
        return cls(
            id=str(row["id"]),
            run_id=str(row["run_id"]),
            stage_id=str(row["stage_id"]),
            kind=ArtifactKind(row["kind"]),
            path=str(row["path"]),
            sha256=str(row["sha256"]),
            summary=str(row["summary"]),
            created_at=str(row["created_at"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ApprovalRecord:
    id: str
    run_id: str
    stage_id: str
    gate: ApprovalGate
    state: ApprovalState
    requested_at: str
    expires_at: str | None
    decided_at: str | None
    decided_by: str
    note: str

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> ApprovalRecord:
        return cls(
            id=str(row["id"]),
            run_id=str(row["run_id"]),
            stage_id=str(row["stage_id"]),
            gate=ApprovalGate(row["gate"]),
            state=ApprovalState(row["state"]),
            requested_at=str(row["requested_at"]),
            expires_at=None if row["expires_at"] is None else str(row["expires_at"]),
            decided_at=row["decided_at"],
            decided_by=str(row["decided_by"]),
            note=str(row["note"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DeployRecord:
    id: str
    run_id: str
    project_id: str
    env: DeployEnv
    status: DeployStatus
    commit: str
    image: str
    rollback_point: str
    rollback_of: str
    approval_id: str
    reason: str
    health_path: str
    health_state: HealthState
    health_checked_at: str | None
    created_at: str
    ended_at: str | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> DeployRecord:
        return cls(
            id=str(row["id"]),
            run_id=str(row["run_id"]),
            project_id=str(row.get("project_id") or ""),
            env=DeployEnv(row["env"]),
            status=DeployStatus(row["status"]),
            commit=str(row["commit_sha"]),
            image=str(row["image"]),
            rollback_point=str(row["rollback_point"]),
            rollback_of=str(row["rollback_of"]),
            approval_id=str(row["approval_id"]),
            reason=str(row["reason"]),
            health_path=str(row.get("health_path") or ""),
            health_state=HealthState(str(row.get("health_state") or HealthState.UNKNOWN)),
            health_checked_at=row.get("health_checked_at"),
            created_at=str(row["created_at"]),
            ended_at=None if row["ended_at"] is None else str(row["ended_at"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ProjectRecord:
    id: str
    name: str
    repo: str
    branch: str
    owner: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> ProjectRecord:
        return cls(
            id=str(row["id"]),
            name=str(row["name"]),
            repo=str(row["repo"]),
            branch=str(row["branch"]),
            owner=str(row["owner"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ServiceRecord:
    id: str
    project_id: str
    name: str
    image: str
    ports: tuple[int, ...]
    depends_on: tuple[str, ...]
    health_path: str
    env: dict[str, str]
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> ServiceRecord:
        return cls(
            id=str(row["id"]),
            project_id=str(row["project_id"]),
            name=str(row["name"]),
            image=str(row["image"]),
            ports=tuple(json.loads(row["ports"] or "[]")),
            depends_on=tuple(json.loads(row["depends_on"] or "[]")),
            health_path=str(row["health_path"]),
            env=dict(json.loads(row["env_json"] or "{}")),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["ports"] = list(self.ports)
        data["depends_on"] = list(self.depends_on)
        return data


@dataclass(frozen=True, slots=True)
class HealthProbe:
    healthy: bool
    status_code: int
    latency_ms: int
    url: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def evidence(self) -> str:
        verdict = "passing" if self.healthy else "failing"
        return (
            f"health {verdict} · {self.url} · HTTP {self.status_code} · "
            f"{self.latency_ms}ms · {self.detail}"
        )
