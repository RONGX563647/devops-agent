from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from agentscope.message import (
    Msg,
    SystemMsg,
    TextBlock,
    ToolCallBlock,
    ToolResultBlock,
    UserMsg,
)

from devops_agent.config import load_memory
from devops_agent.memory import events
from devops_agent.memory.long_term import Hit
from devops_agent.memory.observer import MemoryMiddleware, _context_blob, _drop_echoes
from devops_agent.memory.runtime import MemoryRuntime
from devops_agent.memory.sink import MemorySink

ENTRY = "记忆写入的正文只保留结论，不保留工具调用的参数 JSON，因此召回不会把自己说过的话还回来。"
QUESTION = "记忆为什么总是召回自己说过的话？"
ANSWER = "结论：长期层写入前要先剔除工具入参，因此摘要只会保留结论句。"


def _runtime(tmp_path: Path) -> MemoryRuntime:
    return MemoryRuntime("s1", load_memory(), MemorySink(), tmp_path / "obs.db")


def _agent() -> Any:
    class _Model:
        context_size = 128_000

    class _State:
        context: list[Any] = []
        reply_id = "r1"

    class _Agent:
        model = _Model()
        state = _State()
        context_config = None

    return _Agent()


def _assemble(runtime: MemoryRuntime, messages: list[Any]) -> tuple[str, dict[str, Any]]:
    middleware = MemoryMiddleware(runtime)
    budget = runtime.budget(None, 0)
    return asyncio.run(middleware._assemble(_agent(), messages, "t1", budget))


def _seed(runtime: MemoryRuntime) -> None:
    asyncio.run(runtime.long_term.write(ENTRY, kind="fact"))


def test_hit_already_in_history_is_not_injected(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    _seed(runtime)
    messages = [
        SystemMsg(name="system", content="sys"),
        UserMsg(name="s1", content="记忆写入的正文应该保留结论吗？"),
        Msg(
            name="devops",
            role="assistant",
            content=[TextBlock(type="text", text=ENTRY)],
        ),
    ]
    note, meta = _assemble(runtime, messages)
    assert meta["echo_dropped"] == 1
    assert meta["hits"] == 0
    assert note == ""
    end = [f for f in runtime.sink.drain() if f["type"] == events.MEMORY_RETRIEVE_END]
    assert end and end[0]["reason"] == events.REASON_ALREADY_IN_CONTEXT


def test_hit_is_injected_again_after_history_is_trimmed(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    _seed(runtime)
    messages = [
        SystemMsg(name="system", content="sys"),
        UserMsg(name="s1", content="记忆写入的正文应该保留结论吗？"),
    ]
    note, meta = _assemble(runtime, messages)
    assert meta["echo_dropped"] == 0
    assert meta["hits"] == 1
    assert "结论" in note


def test_short_hits_are_never_dropped_by_substring() -> None:
    short = Hit(id=1, text="用 ruff", score=0.9)
    long_hit = Hit(id=2, text=ENTRY, score=0.9)
    kept = _drop_echoes([short, long_hit], "以后统一用ruff不要用flake8" + ENTRY.replace("，", ""))
    assert short in kept
    assert long_hit not in kept


def test_tool_messages_between_question_and_answer_do_not_defeat_the_filter() -> None:
    entry = f"{QUESTION}\n{ANSWER}"
    messages = [
        SystemMsg(name="system", content="sys"),
        UserMsg(name="s1", content=QUESTION),
        Msg(
            name="devops",
            role="assistant",
            content=[ToolCallBlock(type="tool_call", id="c1", name="Grep", input='{"p": 1}')],
        ),
        Msg(
            name="devops",
            role="assistant",
            content=[ToolResultBlock(type="tool_result", id="c1", name="Grep", output="a.py:1")],
        ),
        Msg(name="devops", role="assistant", content=[TextBlock(type="text", text=ANSWER)]),
    ]
    assert _drop_echoes([Hit(id=1, text=entry, score=1.0)], _context_blob(messages)) == []


def test_hit_with_one_new_sentence_is_still_injected() -> None:
    partial = f"{ANSWER}\n另外：检索用的是 BM25，min_score 默认 0.30。"
    kept = _drop_echoes([Hit(id=1, text=partial, score=0.9)], ANSWER)
    assert len(kept) == 1
