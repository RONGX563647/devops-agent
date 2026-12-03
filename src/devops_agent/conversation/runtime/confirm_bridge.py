"""确认/恢复桥接 —— 把前端的确认决策翻译成框架事件。

单独成模块的原因：挂起 tool_call 的读取、展示裁剪、规则沉淀与事件构造是
一组只依赖 `AgentState` 的操作；和流式、模型热替换没有共同变更原因。
"""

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
    """当前挂起 tool_call 的权威副本与确认事件构造。"""

    def __init__(self, agent: Agent) -> None:
        self._agent = agent

    def awaiting_blocks(self) -> list[ToolCallBlock]:
        """当前仍等待用户确认的 tool_call（权威副本，含原始 input）。"""
        return list(self._agent.state.get_awaiting_tool_calls(self._agent.name))

    def pending_calls(self) -> list[dict[str, Any]]:
        """给前端展示的精简数组（不含可回传的完整块）。"""
        return [
            asdict(pending_call(block.model_dump(mode="json"))) for block in self.awaiting_blocks()
        ]

    @staticmethod
    def _rules_for(decision: ConfirmDecision, block: ToolCallBlock) -> list[PermissionRule] | None:
        """按作用域生成要沉淀的规则；高危命令强制降级为「只这一次」。"""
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
        """把前端的决策组装成框架事件。

        命中的 tool_call 直接从挂起状态里取：客户端只给了 id，
        命令原文与工具名都以服务端这份为准，改不了。
        """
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
        # 框架 2.0.10 移除了 `AgentState.get_reply_message()`，改为直接读 `reply_id`。
        reply_id = getattr(self._agent.state, "reply_id", "") or ""
        return UserConfirmResultEvent(
            reply_id=reply_id,
            confirm_results=results,
        )


__all__ = ["ConfirmBridge"]
