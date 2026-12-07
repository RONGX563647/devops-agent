from __future__ import annotations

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
