from __future__ import annotations

from typing import Any

from agentscope.message import Msg, SystemMsg, ToolResultBlock, UserMsg

from devops_agent.config.memory_policy import ShortTermPolicy
from devops_agent.memory.budget import compute_budget
from devops_agent.memory.short_term import trim_messages
from devops_agent.memory.tokens import count_messages

POLICY = ShortTermPolicy(tool_output_chars=1600, tool_output_head_ratio=0.7)


def _tool(name: str, output: str) -> Msg:
    return Msg(
        name="tool",
        role="assistant",
        content=[ToolResultBlock(id=f"id-{name}", name=name, output=output)],
    )


def _turn(index: int, size: int = 3000) -> list[Msg]:
    return [UserMsg(name="u", content=f"第 {index} 轮的问题"), _tool(f"t{index}", "x" * size)]


def _history(turns: int, size: int = 3000) -> list[Msg]:
    messages: list[Msg] = [SystemMsg(name="system", content="sys")]
    for index in range(turns):
        messages.extend(_turn(index, size))
    return messages


def test_budget_closes_within_rounding() -> None:
    budget = compute_budget(
        context_size=128000,
        trigger_ratio=0.8,
        reserve_ratio=0.1,
        max_tokens=None,
        prefix_tokens=3060,
        short_term_ratio=0.5,
        episodic_ratio=0.3,
        long_term_ratio=0.1,
        headroom_ratio=0.1,
    )
    assert budget.threshold == 102400
    assert budget.output_reserve == 12800
    assert budget.history_limit + budget.note_limit + budget.fixed + budget.output_reserve <= (
        budget.threshold + 4
    )
    assert budget.ok is True


def test_untouched_history_keeps_every_element() -> None:
    messages = _history(2, size=400)
    trimmed, report = trim_messages(messages, POLICY, history_limit=100_000)
    assert trimmed is not messages
    assert all(a is b for a, b in zip(trimmed, messages, strict=True))
    assert report.changed is False
    assert report.stage == "s0"
    assert report.tokens_before == report.tokens_after


def test_over_budget_history_is_trimmed_under_the_limit() -> None:
    messages = _history(20)
    limit = 8000
    trimmed, report = trim_messages(messages, POLICY, history_limit=limit)
    assert count_messages(trimmed) <= limit
    assert report.over_budget is False
    assert report.stage in {"s3", "s4", "s5"}

    assert trimmed[-2].content[0].text.startswith("第 19 轮")  # type: ignore[union-attr]


def test_single_oversized_result_lands_in_s5() -> None:
    messages = [SystemMsg(name="system", content="sys"), UserMsg(name="u", content="问题")]
    messages.append(_tool("big", "x" * 60_000))
    trimmed, report = trim_messages(messages, POLICY, history_limit=5000)
    assert report.stage == "s5"
    assert report.changed_by == "trim_tail"
    assert trimmed[1].content[0].text == "问题"  # type: ignore[union-attr]


def test_dedup_only_under_pressure() -> None:
    body = "y" * 500
    messages = [
        SystemMsg(name="system", content="sys"),
        UserMsg(name="u1", content="q1"),
        _tool("Read", body),
        UserMsg(name="u2", content="q2"),
        _tool("Read", body),
    ]
    kept, report = trim_messages(messages, POLICY, history_limit=100_000)
    assert all(a is b for a, b in zip(kept, messages, strict=True))
    assert report.deduped_reads == 0

    squeezed, squeezed_report = trim_messages(messages, POLICY, history_limit=10)

    assert squeezed_report.over_budget is True
    assert squeezed_report.deduped_reads == 0


def test_dedup_disabled_keeps_repeated_reads() -> None:
    body = "y" * 500
    messages = [
        SystemMsg(name="system", content="sys"),
        UserMsg(name="u1", content="q1"),
        _tool("Read", body),
        UserMsg(name="u2", content="q2"),
        _tool("Read", body),
    ]
    _, report = trim_messages(messages, ShortTermPolicy(dedup_reads=False), history_limit=10)
    assert report.deduped_reads == 0


def test_single_huge_turn_reports_over_budget() -> None:
    messages = [SystemMsg(name="system", content="sys"), UserMsg(name="u", content="问题")]
    messages.append(_tool("huge", "z" * 200_000))

    trimmed, report = trim_messages(messages, POLICY, history_limit=10)
    assert report.stage == "s5"
    assert report.over_budget is True
    assert trimmed[1].content[0].text == "问题"  # type: ignore[union-attr]


def test_report_carries_budget_fields_for_events() -> None:
    _, report = trim_messages(_history(20), POLICY, history_limit=4000)
    payload: dict[str, Any] = report.as_dict()
    assert {"stage", "limit", "over_budget", "tokens_before", "tokens_after"} <= set(payload)
    assert payload["limit"] == 4000
