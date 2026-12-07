from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from agentscope.agent import Agent
from agentscope.event import ConfirmResult, UserConfirmResultEvent
from agentscope.message import ToolCallBlock
from agentscope.permission import PermissionBehavior, PermissionRule

from devops_agent.permission import (
    ConfirmDecision,
    effective_scope,
    pending_call,
    rule_content_for,
)


class ConfirmBridge:
    def __init__(self, agent: Agent) -> None:
        self._agent = agent

    def awaiting_blocks(self) -> list[ToolCallBlock]:
        return list(self._agent.state.get_awaiting_tool_calls(self._agent.name))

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

    def event(self, decisions: Sequence[ConfirmDecision]) -> UserConfirmResultEvent:
        blocks = {block.id: block for block in self.awaiting_blocks()}
        results = [
            ConfirmResult(
                confirmed=decision.confirmed,
                tool_call=blocks[decision.tool_call_id],
                rules=self._rules_for(decision, blocks[decision.tool_call_id]),
            )
            for decision in decisions
            if decision.tool_call_id in blocks
        ]
        if not results:
            raise ValueError("没有匹配的待确认调用")

        reply_id = getattr(self._agent.state, "reply_id", "") or ""
        return UserConfirmResultEvent(
            reply_id=reply_id,
            confirm_results=results,
        )


__all__ = ["ConfirmBridge"]
