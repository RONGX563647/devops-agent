from __future__ import annotations

from enum import StrEnum


class TaskStatus(StrEnum):
    TODO = "todo"
    DOING = "doing"
    REVIEW = "review"
    DONE = "done"
    BLOCKED = "blocked"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PARKED = "parked"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class StageStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PARKED = "parked"
    AWAITING_APPROVAL = "awaiting_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class ArtifactKind(StrEnum):
    TASK = "task"
    REPORT = "report"
    DIFF = "diff"
    DEPLOY = "deploy"
    NOTE = "note"
    EVIDENCE = "evidence"


class ApprovalGate(StrEnum):
    PR = "pr"
    TEST = "test"
    PROD = "prod"


class ApprovalState(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class DeployStatus(StrEnum):
    QUEUED = "queued"
    AWAITING_CONFIRM = "awaiting_confirm"
    BUILDING = "building"
    DEPLOYING = "deploying"
    VERIFYING = "verifying"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    ROLLING_BACK = "rolling_back"
    ROLLED_BACK = "rolled_back"
    CANCELLED = "cancelled"


class EnvName(StrEnum):
    TEST = "test"
    PROD = "prod"


class DeployTrigger(StrEnum):
    FEATURE = "feature"
    MAIN = "main"
    TAG = "tag"
    MANUAL = "manual"


_TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.TODO: frozenset({TaskStatus.DOING, TaskStatus.BLOCKED}),
    TaskStatus.DOING: frozenset({TaskStatus.REVIEW, TaskStatus.BLOCKED}),
    TaskStatus.REVIEW: frozenset({TaskStatus.DONE, TaskStatus.BLOCKED}),
    TaskStatus.DONE: frozenset({TaskStatus.BLOCKED}),
    TaskStatus.BLOCKED: frozenset({TaskStatus.TODO}),
}


_RUN_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.QUEUED: frozenset(
        {RunStatus.RUNNING, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED}
    ),
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.PARKED,
            RunStatus.SUCCEEDED,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
            RunStatus.INTERRUPTED,
        }
    ),
    RunStatus.PARKED: frozenset(
        {RunStatus.RUNNING, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED}
    ),
    RunStatus.SUCCEEDED: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.CANCELLED: frozenset(),
    RunStatus.INTERRUPTED: frozenset(),
}


TERMINAL_STAGE_STATUSES: frozenset[StageStatus] = frozenset(
    {StageStatus.SUCCEEDED, StageStatus.FAILED, StageStatus.SKIPPED}
)


_STAGE_TRANSITIONS: dict[StageStatus, frozenset[StageStatus]] = {
    StageStatus.QUEUED: frozenset({StageStatus.RUNNING}),
    StageStatus.RUNNING: frozenset(
        {
            StageStatus.SUCCEEDED,
            StageStatus.FAILED,
            StageStatus.PARKED,
            StageStatus.AWAITING_APPROVAL,
        }
    ),
    StageStatus.PARKED: frozenset({StageStatus.RUNNING, StageStatus.AWAITING_APPROVAL}),
    StageStatus.AWAITING_APPROVAL: frozenset({StageStatus.SUCCEEDED, StageStatus.FAILED}),
    StageStatus.SUCCEEDED: frozenset(),
    StageStatus.FAILED: frozenset(),
    StageStatus.SKIPPED: frozenset(),
}


_DEPLOY_TRANSITIONS: dict[DeployStatus, frozenset[DeployStatus]] = {
    DeployStatus.QUEUED: frozenset(
        {DeployStatus.AWAITING_CONFIRM, DeployStatus.BUILDING, DeployStatus.CANCELLED}
    ),
    DeployStatus.AWAITING_CONFIRM: frozenset({DeployStatus.BUILDING, DeployStatus.CANCELLED}),
    DeployStatus.BUILDING: frozenset(
        {DeployStatus.DEPLOYING, DeployStatus.FAILED, DeployStatus.CANCELLED}
    ),
    DeployStatus.DEPLOYING: frozenset(
        {DeployStatus.VERIFYING, DeployStatus.FAILED, DeployStatus.ROLLING_BACK}
    ),
    DeployStatus.VERIFYING: frozenset(
        {DeployStatus.SUCCEEDED, DeployStatus.FAILED, DeployStatus.ROLLING_BACK}
    ),
    DeployStatus.SUCCEEDED: frozenset({DeployStatus.ROLLING_BACK}),
    DeployStatus.FAILED: frozenset({DeployStatus.ROLLING_BACK}),
    DeployStatus.ROLLING_BACK: frozenset({DeployStatus.ROLLED_BACK, DeployStatus.FAILED}),
    DeployStatus.ROLLED_BACK: frozenset(),
    DeployStatus.CANCELLED: frozenset(),
}


def task_transition_allowed(current: TaskStatus, target: TaskStatus) -> bool:
    if current == target:
        return True
    return target in _TASK_TRANSITIONS[current]


def stage_transition_allowed(current: StageStatus, target: StageStatus) -> bool:
    if current == target:
        return True
    return target in _STAGE_TRANSITIONS[current]


def run_transition_allowed(current: RunStatus, target: RunStatus) -> bool:
    if current == target:
        return True
    return target in _RUN_TRANSITIONS[current]


def deploy_transition_allowed(current: DeployStatus, target: DeployStatus) -> bool:
    if current == target:
        return True
    return target in _DEPLOY_TRANSITIONS[current]
