from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from typing import Any

import pytest
from agentscope.message import Msg, ToolResultBlock, UserMsg

from devops_agent.conversation.runtime.prompt import build_system_prompt
from devops_agent.memory import calibration
from devops_agent.memory.runtime import estimate_prefix_tokens
from devops_agent.memory.tokens import FAMILIES, Tokenizer, build, count_messages
from devops_agent.tooling.schema import tool_schemas
from tests.unit.token_anchor import anchor_platform, platform_key

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "token_calibration.json"


def _fixture() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data


def _estimate(row: dict[str, Any], family: str) -> int:
    cjk_pt, letter_pt, symbol_pt = FAMILIES[family]
    return math.ceil(row["cjk"] / cjk_pt + row["letters"] / letter_pt + row["symbols"] / symbol_pt)


def test_fixture_covers_every_shape() -> None:
    data = _fixture()
    shapes = {row["shape"] for row in data["shapes"]}
    assert shapes == {"zh", "en", "mix", "code", "json", "path", "log"}
    for row in data["shapes"]:
        assert {"cl100k", "o200k"} <= set(row["tokens"])


def test_shape_total_and_segment_error_stay_within_band() -> None:
    data = _fixture()
    total_tolerance = float(data["shape_total_tolerance"])
    segment_tolerance = float(data["shape_segment_tolerance"])
    for family in ("cl100k", "o200k"):
        rows = data["shapes"]
        estimated = sum(_estimate(row, family) for row in rows)
        actual = sum(int(row["tokens"][family]) for row in rows)
        assert abs(estimated - actual) / actual <= total_tolerance, family
        worst = max(
            abs(_estimate(row, family) - int(row["tokens"][family])) / int(row["tokens"][family])
            for row in rows
        )
        assert worst <= segment_tolerance, f"{family} 最差单段 {worst:.1%}"


def test_prefix_matches_online_truth() -> None:
    data = _fixture()
    anchor = anchor_platform(data)
    if platform_key() != anchor:
        pytest.skip(
            f"线上锚点只在 {anchor} 记录过；本平台没有第二个真值可比（CI 在锚点平台上全量执行这条）"
        )
    tools = asyncio.run(tool_schemas())
    current = estimate_prefix_tokens(build_system_prompt(), tools)
    expected = int(data["expected_tokens"])
    assert abs(current - expected) / expected <= float(data["prefix_tolerance"])


def test_tool_result_output_is_counted() -> None:
    body = "x" * 557
    message = ToolResultBlock(id="1", name="Read", output=body)
    msg = Msg(name="tool", role="assistant", content=[message])
    without = count_messages([], apply_drift=False)
    counted = count_messages([msg], apply_drift=False)

    assert counted - without >= 95


def test_message_overhead_is_applied_per_message() -> None:
    tokenizer = build(family="qwen", per_message_overhead=4)
    messages = [
        UserMsg(name="u1", content="hi"),
        UserMsg(name="u2", content="hi"),
    ]
    assert tokenizer.count_messages(messages) == tokenizer.count("hi") * 2 + 8


def test_encoder_bypasses_coefficients() -> None:

    class _Encoder:
        def encode(self, text: str) -> list[str]:
            return text.split()

    tokenizer = Tokenizer(encoder=_Encoder())
    assert tokenizer.precise is True
    assert tokenizer.count("a b c") == 3


def test_drift_is_ignored_until_enough_samples(monkeypatch: Any, tmp_path: Any) -> None:
    monkeypatch.setattr(calibration, "_path", lambda: tmp_path / "calibration.json")
    calibration.reset()
    try:
        for _ in range(2):
            assert calibration.observe(100, 130)[0] == "ok"
        state, alpha = calibration.observe(100, 130)
        assert state == "error"
        assert alpha == 1.3
        assert calibration.drift()["samples"] == 3
    finally:
        calibration.reset()


def test_small_drift_is_reported_as_adjusted(monkeypatch: Any, tmp_path: Any) -> None:
    monkeypatch.setattr(calibration, "_path", lambda: tmp_path / "calibration.json")
    calibration.reset()
    try:
        for _ in range(3):
            state, alpha = calibration.observe(1000, 1050)
        assert state == "adjusted"
        assert 1.04 <= alpha <= 1.06
    finally:
        calibration.reset()


def test_zero_samples_are_skipped(monkeypatch: Any, tmp_path: Any) -> None:
    monkeypatch.setattr(calibration, "_path", lambda: tmp_path / "calibration.json")
    calibration.reset()
    try:
        calibration.observe(0, 100)
        calibration.observe(100, 0)
        assert calibration.drift()["samples"] == 0
        assert calibration.alpha() == 1.0
    finally:
        calibration.reset()
