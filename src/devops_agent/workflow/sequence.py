from __future__ import annotations

from dataclasses import dataclass

from devops_agent.workflow.models import StageRecord
from devops_agent.workflow.states import StageStatus


@dataclass(frozen=True, slots=True)
class StageSpec:
    name: str
    agent_key: str


_TEAM_PLAN: tuple[StageSpec, ...] = (
    StageSpec(name="requirement", agent_key="product"),
    StageSpec(name="dev", agent_key="dev"),
    StageSpec(name="test", agent_key="test"),
    StageSpec(name="review", agent_key="review"),
)

_GOAL_PLAN: tuple[StageSpec, ...] = (
    StageSpec(name="dev", agent_key="dev"),
    StageSpec(name="test", agent_key="test"),
)

_STAGE_PLANS: dict[str, tuple[StageSpec, ...]] = {
    "team": _TEAM_PLAN,
    "goal": _GOAL_PLAN,
}


def stage_plan(
    pipeline: str,
    *,
    fallback_name: str = "run",
    fallback_agent: str = "dev",
) -> tuple[StageSpec, ...]:
    planned = _STAGE_PLANS.get(pipeline)
    if planned is not None:
        return planned
    name = fallback_name.strip() or "run"
    agent = fallback_agent.strip() or "dev"
    return (StageSpec(name=name, agent_key=agent),)


def index_of_next_runnable(statuses: list[StageStatus]) -> int | None:
    for index, status in enumerate(statuses):
        if status is StageStatus.QUEUED:
            return index
    return None


def carry_input(original: str, seq: int, stages: list[StageRecord]) -> str:
    outputs = [
        stage.output.strip()
        for stage in stages
        if stage.seq < seq and stage.status is StageStatus.SUCCEEDED and stage.output.strip()
    ]
    return "\n\n".join([original, *outputs]) if outputs else original


__all__ = ["StageSpec", "carry_input", "index_of_next_runnable", "stage_plan"]
