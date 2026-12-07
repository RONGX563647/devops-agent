from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, cast

from agentscope.agent import Agent
from agentscope.pipeline import GoalPipeline, TeamMember, TeamPipeline

from devops_agent.config import load_model


def as_member(agent: Agent, description: str) -> TeamMember:
    return TeamMember(agent=agent, description=description)


def build_team_pipeline(leader: Agent, members: list[TeamMember]) -> TeamPipeline:
    return TeamPipeline(leader=leader, members=members)


def build_goal_pipeline(
    executor: Agent,
    verifier: Agent,
    *,
    max_iters: int | None = None,
    max_retries: int | None = None,
) -> GoalPipeline:
    settings = load_model()
    return GoalPipeline(
        executor=executor,
        verifier=verifier,
        max_iters=max_iters if max_iters is not None else settings.max_iters_for("default"),
        max_retries=(max_retries if max_retries is not None else settings.agent_max_retries),
    )


@dataclass(frozen=True, slots=True)
class PipelineSpec:
    kind: Literal["single", "team", "goal"] = "single"
    leader: Agent | None = None
    members: tuple[TeamMember, ...] = field(default_factory=tuple)
    executor: Agent | None = None
    verifier: Agent | None = None


def _required(agent: Agent | None, kind: str) -> Agent:
    if agent is None:
        raise ValueError(f"{kind} 编队缺少必需的智能体")
    return agent


def build_pipeline(spec: PipelineSpec) -> TeamPipeline | GoalPipeline | Agent:
    if spec.kind == "team":
        leader = _required(spec.leader, "team")
        return build_team_pipeline(leader, list(spec.members))
    if spec.kind == "goal":
        executor = _required(spec.executor or spec.leader, "goal")
        verifier = _required(spec.verifier, "goal")
        return build_goal_pipeline(executor, verifier)
    return _required(spec.leader, "single")


def pipeline_root(driver: Any) -> Agent:
    if isinstance(driver, TeamPipeline):
        return driver.leader
    if isinstance(driver, GoalPipeline):
        return driver.executor
    return cast(Agent, driver)


def participants_of(driver: Any) -> list[Agent]:
    if isinstance(driver, TeamPipeline):
        return [driver.leader, *(member.agent for member in driver.members.values())]
    if isinstance(driver, GoalPipeline):
        return [driver.executor, driver.verifier]
    return [cast(Agent, driver)]


__all__ = [
    "PipelineSpec",
    "as_member",
    "build_goal_pipeline",
    "build_pipeline",
    "build_team_pipeline",
    "participants_of",
    "pipeline_root",
]
