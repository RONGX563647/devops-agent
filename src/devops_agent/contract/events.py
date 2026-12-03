"""Agent 事件契约 —— 事件字段集合的唯一事实源。

本模块是叶子（`.importlinter` 强制）：只定义常量与校验函数，不 import 任何业务
模块。它解决的问题是「同一套事件 key 在三个地方各自维护」：

1. `conversation/adapters/agentscope/events.py` 的投影白名单；
2. `telemetry` 落 span 的事件类型集合；
3. `web/src/api/stream/handlers/*.ts` 按 type 分派的 handler。

三处此前各写一份，新增字段只改一处就会出现「前端拿到空壳」或「span 丢了字段」。
现在字段组只在这里定义，投影层 re-export，前端类型由 `test_event_contract.py`
反向解析 handlers 校验。

为什么用常量而不是 Pydantic 模型：事件来自两条路径（框架 `model_dump` 与单测的
假对象 duck typing），字段集合本来就是动态的；为每个 type 建模型会把「新增事件」
变成必须先写类，反而更容易漏。这里固定的是**字段组**，不是每个 type 的完整形状。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

# 契约版本：字段组发生不兼容变化时递增，golden 测试据此提示「前端要一起改」。
EVENT_SCHEMA_VERSION: Final = 1

# 所有事件都带的基础字段（缺失补空串，保证 key 稳定）。
EVENT_BASE_FIELDS: Final[tuple[str, ...]] = (
    "type",
    "created_at",
    "session_id",
    "reply_id",
)

# 按事件类型补充的标量字段（仅当值非 None 才输出）。
# hint/source 供 HINT_BLOCK 显示分析提示，block_id 供正文/思考/工具结果块按 id 配对；
# text 用于非流式 provider 的 TEXT_BLOCK_END（不放行会让 final_text 恒为空）。
EVENT_SCALAR_FIELDS: Final[tuple[str, ...]] = (
    "name",
    "role",
    "model_name",
    "tool_call_id",
    "tool_call_name",
    "block_id",
    "delta",
    "state",
    "hint",
    "source",
    "finished_reason",
    "input_tokens",
    "output_tokens",
    "cache_input_tokens",
    "cache_creation_input_tokens",
    "text",
    # 权限决策：行为、来源层、工具与命中规则（PERMISSION_DECISION）。
    "behavior",
    "layer",
    "tool",
    "rule",
)

# 记忆/上下文事件的结构化字段。投影层原先把未知键全部丢弃，前端只看到空壳。
EVENT_MEMORY_FIELDS: Final[tuple[str, ...]] = (
    "layer",
    "state",
    "reason",
    "memory",
    "zones",
    "budget",
    "injected_chars",
    "dropped",
    "estimated",
    "snapshot_version",
    "chars",
    "query",
    "hits",
    "ids",
    "scores",
    "backend",
    "scope",
    "top_k",
    "tokens_before",
    "tokens_after",
    "version",
    "trigger",
    "latency_ms",
    "stored",
    "deduped",
    "consolidated",
    "dropped_tool_results",
    "dropped_turns",
    "deduped_reads",
    "reclaimed_chars",
    "summary_chars",
)

# 需要落库为 span 的关键事件类型（其余 delta 类事件只用于前端流式渲染）。
SPAN_EVENT_TYPES: Final[frozenset[str]] = frozenset(
    {
        "MODEL_CALL_START",
        "MODEL_CALL_END",
        "TOOL_CALL_START",
        "TOOL_CALL_END",
        "TOOL_RESULT_END",
        "REQUIRE_USER_CONFIRM",
        "EXCEED_MAX_ITERS",
        # 记忆动作落成 span：检索/裁剪/压缩/写入各一条（START 只用于配对）
        "MEMORY_RETRIEVE_END",
        "MEMORY_TRIM",
        "MEMORY_COMPRESS_END",
        "MEMORY_WRITE_END",
    }
)

# 前端 handler 已消费的 type（含 SSE 帧名）。后端新增事件时同步这里；
# `test_event_contract.py` 会解析 `web/src/api/stream/handlers/*.ts` 反向校验，
# 保证前后端没有单边新增。
EVENT_TYPES: Final[frozenset[str]] = frozenset(
    {
        "CONTEXT_ASSEMBLED",
        "CONTEXT_BUDGET",
        "CONTEXT_COMPRESSION_END",
        "CONTEXT_COMPRESSION_START",
        "EXCEED_MAX_ITERS",
        "EXTERNAL_EXECUTION_RESULT",
        "HINT_BLOCK",
        "INPUT_PARSE_END",
        "INPUT_PARSE_STAGE",
        "INPUT_PARSE_START",
        "MEMORY_COMPRESS_END",
        "MEMORY_RETRIEVE_END",
        "MEMORY_TRIM",
        "MEMORY_WRITE_END",
        "MODEL_CALL_END",
        "MODEL_CALL_START",
        "PERMISSION_DECISION",
        "REPLY_END",
        "REPLY_START",
        "REQUIRE_EXTERNAL_EXECUTION",
        "REQUIRE_USER_CONFIRM",
        "RUN_DONE",
        "RUN_ERROR",
        "RUN_META",
        "RUN_PARKED",
        "TEXT_BLOCK_DELTA",
        "THINKING_BLOCK_DELTA",
        "THINKING_BLOCK_END",
        "THINKING_BLOCK_START",
        "TOOL_CALL_DELTA",
        "TOOL_CALL_END",
        "TOOL_CALL_START",
        "TOOL_RESULT_DATA_DELTA",
        "TOOL_RESULT_END",
        "TOOL_RESULT_START",
        "TOOL_RESULT_TEXT_DELTA",
        "UNKNOWN",
        "USER_CONFIRM_RESULT",
        "USER_INTERRUPT",
    }
)


def contract_error(event: Mapping[str, Any]) -> str | None:
    """校验一个已投影事件是否满足基础契约；`None` 表示通过。

    只校验「所有事件都必须成立」的部分：type 非空、三个基础字段是字符串。
    未知 type 不判错 —— 框架升级可能新增事件，投影层应透传而不是丢帧；
    「前后端类型集合是否一致」由测试单独断言，不把运行时耦合进版本策略。
    """
    event_type = event.get("type")
    if not isinstance(event_type, str) or not event_type:
        return "type 必须是非空字符串"
    for key in EVENT_BASE_FIELDS:
        if key == "type":
            continue
        value = event.get(key, "")
        if not isinstance(value, str):
            return f"{key} 必须是字符串"
    return None


def unknown_event_types(events: list[Mapping[str, Any]]) -> list[str]:
    """返回不在 `EVENT_TYPES` 里的 type（按字典序）。测试与诊断用。"""
    seen = {str(item.get("type", "")) for item in events}
    seen.discard("")
    return sorted(seen - EVENT_TYPES)


__all__ = [
    "EVENT_BASE_FIELDS",
    "EVENT_MEMORY_FIELDS",
    "EVENT_SCALAR_FIELDS",
    "EVENT_SCHEMA_VERSION",
    "EVENT_TYPES",
    "SPAN_EVENT_TYPES",
    "contract_error",
    "unknown_event_types",
]
