"""记忆事件契约 —— 事件名与帧构造的唯一来源。

字段放在结构化的 `memory` 对象里，顶层只保留 `type` / `layer` / `state` /
`reason`，让 recorder 与前端都能按同一套键消费；只放预览，不放全文。
"""

from __future__ import annotations

from typing import Any

MEMORY_RETRIEVE_START = "MEMORY_RETRIEVE_START"
MEMORY_RETRIEVE_END = "MEMORY_RETRIEVE_END"
MEMORY_TRIM = "MEMORY_TRIM"
MEMORY_COMPRESS_START = "MEMORY_COMPRESS_START"
MEMORY_COMPRESS_END = "MEMORY_COMPRESS_END"
MEMORY_WRITE_START = "MEMORY_WRITE_START"
MEMORY_WRITE_END = "MEMORY_WRITE_END"
CONTEXT_ASSEMBLED = "CONTEXT_ASSEMBLED"
# 没有 CONTEXT_RESTORE：恢复发生在装配期，那时还没有 SSE 流可以承载事件；
# 恢复失败改为结构化日志 + `/health` 计数（SPEC-0013 §18.2 M5）。
# 估算与实测的对账帧：每个 run 最多一次，只报数不改行为
CONTEXT_ESTIMATE_DELTA = "CONTEXT_ESTIMATE_DELTA"

# `reason` 是枚举而不是自由文本：前端按它做过滤与提示，异常细节另有字段。
# 降级（error）与「确实没有」（miss）必须可区分，否则故障永远看起来像正常空结果。
REASON_NO_MEMORY = "no_memory"
#: 有记忆但注入额度被预算压到 0：与「确实没有记忆」必须分开，否则评测会把
#: 「预算不够」统计成「召回失败」。
REASON_BUDGET_EXHAUSTED = "budget_exhausted"
#: 命中的全是「已经在本轮上下文里」的内容：与「没有记忆」不同 —— 之后历史被
#: 裁剪时同一条会重新注入，把它记成 no_memory 会让评测把正常去重算成召回失败。
REASON_ALREADY_IN_CONTEXT = "already_in_context"
REASON_EPISODIC_UNAVAILABLE = "episodic_unavailable"
REASON_LONG_TERM_UNAVAILABLE = "long_term_unavailable"
REASON_WRITE_FAILED = "write_failed"
REASON_TURN_WRITE_FAILED = "turn_write_failed"
#: 回复没有正常结束（异常 / 客户端断开）：不写长期层，避免把过程话术固化成记忆
REASON_REPLY_INCOMPLETE = "reply_incomplete"
REASON_REQUEST_TRIM = "request_trim"
#: 摘要降级：抽取式没抽出可用句子（退回原文前缀）、或 `model` 模式尚未接入
REASON_SUMMARY_DEGRADED = "summary_degraded"
REASON_SUMMARIZE_MODEL_UNAVAILABLE = "summarize_model_unavailable"

# 需要落成 span 的事件：START 只用于配对，不单独落库
SPAN_MEMORY_EVENTS = frozenset(
    {MEMORY_RETRIEVE_END, MEMORY_TRIM, MEMORY_COMPRESS_END, MEMORY_WRITE_END}
)

MEMORY_EVENT_TYPES = frozenset(
    {
        MEMORY_RETRIEVE_START,
        MEMORY_RETRIEVE_END,
        MEMORY_TRIM,
        MEMORY_COMPRESS_START,
        MEMORY_COMPRESS_END,
        MEMORY_WRITE_START,
        MEMORY_WRITE_END,
        CONTEXT_ASSEMBLED,
        CONTEXT_ESTIMATE_DELTA,
    }
)


def frame(
    kind: str,
    *,
    layer: str = "",
    state: str = "ok",
    reason: str = "",
    **fields: Any,
) -> dict[str, Any]:
    """构造一帧记忆/上下文事件；细节统一收进 `memory`。"""
    payload = {"type": kind, "layer": layer, "state": state, "reason": reason, "memory": fields}
    return payload
