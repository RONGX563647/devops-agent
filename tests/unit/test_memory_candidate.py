"""长期写入候选过滤测试（SPEC-0013 §18.5 A23）。

长期层放的是「稳定事实」；寒暄与纯确认进去一次，就会在之后每一轮被召回。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from devops_agent.config import load_memory
from devops_agent.memory import events
from devops_agent.memory.candidate import final_prose, is_candidate, is_meta_only
from devops_agent.memory.runtime import MemoryRuntime
from devops_agent.memory.sink import MemorySink


@pytest.mark.parametrize(
    "user",
    ["你好", "在吗？", "谢谢！", "好的", "嗯嗯", "继续", "ok", "收到，辛苦了"],
)
def test_courtesy_turns_are_not_candidates(user: str) -> None:
    ok, reason = is_candidate(user, "有什么可以帮你的？")
    assert ok is False
    assert reason == "courtesy"


def test_empty_turn_is_not_candidate() -> None:
    assert is_candidate("", "") == (False, "empty")


def test_short_turn_without_signal_is_rejected() -> None:
    ok, reason = is_candidate("帮我看看", "好")
    assert ok is False and reason == "too_short"


def test_short_turn_with_path_or_command_is_kept() -> None:
    """带路径/命令的短回合信息量高：长度下限对它放宽。"""
    ok, _ = is_candidate("跑 pytest -q", "通过")
    assert ok is True
    ok, _ = is_candidate("看 src/app.py", "改好了")
    assert ok is True


def test_substantive_turn_is_kept() -> None:
    ok, _ = is_candidate(
        "这个仓库的 CI 用 ruff 和 mypy，提交前必须跑一遍", "记住了，会在提交前跑。"
    )
    assert ok is True


def test_write_turn_skips_courtesy_and_emits_reason(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = MemoryRuntime("s1", load_memory(), MemorySink(), tmp_path / "obs.db")
    result = asyncio.run(runtime.write_turn("谢谢你", "不客气"))
    assert result["stored"] is False and result["reason"] == "courtesy"
    writes = [f for f in runtime.sink.drain() if f["type"] == events.MEMORY_WRITE_END]
    assert writes and writes[0]["state"] == "skipped" and writes[0]["reason"] == "courtesy"


def test_write_turn_stores_substantive_turn(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = MemoryRuntime("s1", load_memory(), MemorySink(), tmp_path / "obs.db")
    result = asyncio.run(
        runtime.write_turn("部署脚本在 scripts/deploy.sh，必须先跑 ruff", "记下了。")
    )
    assert result["stored"] is True


def test_meta_preamble_is_not_candidate() -> None:
    """「我先看一下……」说的是下一步要做什么，不是结论（SPEC-0019 §7.3）。"""
    ok, reason = is_candidate("以上问题也修复了", "我先看一下工作区里实际的东西")
    assert ok is False
    assert reason == "meta_preamble"


def test_meta_opener_with_path_but_no_conclusion_is_rejected() -> None:
    """路径不是结论：带路径的「我先读一下」仍只是过程话术。"""
    ok, reason = is_candidate("看看这个文件", "我先读一下 src/devops_agent/memory/runtime.py")
    assert ok is False
    assert reason == "meta_preamble"


def test_meta_opener_with_conclusion_is_stored() -> None:
    """过程话术之后有结论：结论段仍然要写进来。"""
    ok, _ = is_candidate(
        "看看这个文件",
        "我先读一下 src/devops_agent/memory/runtime.py\n\n结论：入口是 build_runtime()。",
    )
    assert ok is True


def test_tool_json_only_reply_is_not_stored() -> None:
    """只有工具 JSON、没有正文：不能把用户的问句单独存成记忆。"""
    ok, reason = is_candidate(
        "工作区根目录到底在哪个路径", '{"command": "cd /d E:\\\\code && dir"}'
    )
    assert ok is False
    assert reason == "question_only"


def test_short_remember_fact_is_stored() -> None:
    """用户明确说「记住」时，短事实也要写：长度下限对它放宽。"""
    ok, _ = is_candidate("记住：端口是 8080", "好的")
    assert ok is True


def test_final_prose_drops_tool_json_and_progress() -> None:
    """最终正文只留结论段：过程话术与工具 JSON 都不进长期层。"""
    text = (
        "我先看一下工作区。\n\n"
        '{"command": "cd /d E:\\\\code && dir"}\n\n'
        "结论：工作区在 E:\\\\code\\\\webpanel，入口是 server.js。"
    )
    body = final_prose(text)
    assert body == "结论：工作区在 E:\\\\code\\\\webpanel，入口是 server.js。"


def test_final_prose_is_empty_when_only_progress() -> None:
    assert final_prose("我先读一下 src/devops_agent/memory/runtime.py") == ""


def test_final_prose_drops_invalid_json_with_windows_path() -> None:
    """Windows 路径的单反斜杠让 JSON 解析失败，也不能把工具入参留在记忆里。"""
    text = (
        "我先看一下工作区。\n\n"
        + r'{"command": "cd /d E:\code && dir"}'
        + "\n\n结论：工作区在 E:\\code。"
    )
    assert final_prose(text) == "结论：工作区在 E:\\code。"


def test_completed_statement_is_not_meta() -> None:
    """「我确认了端口是 8080」是结论，不是「我先看一下」式过程话术。"""
    assert is_meta_only("我确认了端口是 8080") is False
    assert is_candidate("端口是多少？", "我确认了端口是 8080") == (True, "")
    assert final_prose("我先看一下。\n\n我确认了端口是 8080") == "我确认了端口是 8080"


def test_progress_word_still_wins_over_result_word() -> None:
    """「继续/已经定位到」仍是过程，不能因为带完成词就写进长期层。"""
    assert is_meta_only("我继续把实现读完") is True
    assert is_meta_only("我已经定位到代码分布") is True
