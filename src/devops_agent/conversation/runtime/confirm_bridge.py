from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from agentscope.agent import Agent
from agentscope.event import ConfirmResult, UserConfirmResultEvent, UserInterruptEvent
from agentscope.message import ToolCallBlock
from agentscope.permission import PermissionBehavior, PermissionRule

from devops_agent.permission import (
    ConfirmDecision,
    effective_scope,
    pending_call,
    rule_content_for,
)


class ConfirmBridge:
    def __init__(self, agents: Sequence[Agent]) -> None:
        self._agents = list(agents)

    def _blocks(self) -> dict[str, tuple[Agent, ToolCallBlock]]:
        found: dict[str, tuple[Agent, ToolCallBlock]] = {}
        for agent in self._agents:
            for block in agent.state.get_awaiting_tool_calls(agent.name):
                found[block.id] = (agent, block)
        return found

    def awaiting_blocks(self) -> list[ToolCallBlock]:
        return [block for _agent, block in self._blocks().values()]

    def pending_calls(self) -> list[dict[str, Any]]:
        return [
            asdict(pending_call(block.model_dump(mode="json"))) for block in self.awaiting_blocks()
        ]

    @staticmethod
    def _rules_for(decision: ConfirmDecision, block: ToolCallBlock) -> list[PermissionRule] | None:
        if not decision.confirmed:
            return None
        scope = effective_scope(block.name, block.input, decision.scope)
        content = rule_content_for(scope, block.name, block.input)
        if content is None:
            return None
        return [
            PermissionRule(
                tool_name=block.name,
                rule_content=content,
                behavior=PermissionBehavior.ALLOW,
                source="user",
            )
        ]

    def events(self, decisions: Sequence[ConfirmDecision]) -> list[UserConfirmResultEvent]:
        blocks = self._blocks()
        grouped: dict[str, list[ConfirmResult]] = {}
        for decision in decisions:
            owner = blocks.get(decision.tool_call_id)
            if owner is None:
                continue
            agent, block = owner
            reply_id = getattr(agent.state, "reply_id", "") or ""
            grouped.setdefault(reply_id, []).append(
                ConfirmResult(
                    confirmed=decision.confirmed,
                    tool_call=block,
                    rules=self._rules_for(decision, block),
                )
            )
        if not grouped:
            raise ValueError("没有匹配的待确认调用")
        return [
            UserConfirmResultEvent(reply_id=reply_id, confirm_results=results)
            for reply_id, results in grouped.items()
        ]

    def interrupt_events(self) -> list[UserInterruptEvent]:
        return [
            UserInterruptEvent(reply_id=agent.state.reply_id)
            for agent in self._agents
            if agent.state.has_awaiting_tool_calls(agent.name)
        ]


__all__ = ["ConfirmBridge"]
