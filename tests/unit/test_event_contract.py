"""事件契约测试：投影结果必须满足 `contract.events` 的字段组。

三个断言方向：

1. golden：代表性事件的完整投影形状固定下来，改字段必须显式改这份期望；
2. 契约：每个投影结果都通过 `contract_error`（type 非空、基础字段是字符串）；
3. 前后端一致：解析 `web/src/api/stream/handlers/*.ts` 的 type，必须是
   `EVENT_TYPES` 的子集 —— 后端新增事件却没登记时，这条先红。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from devops_agent.contract import (
    EVENT_BASE_FIELDS,
    EVENT_TYPES,
    contract_error,
    unknown_event_types,
)
from devops_agent.conversation.adapters.agentscope.events import event_to_dict

_HANDLERS = Path(__file__).resolve().parents[2] / "web" / "src" / "api" / "stream" / "handlers"


class FakeEnum:
    def __init__(self, value: str) -> None:
        self.value = value


@dataclass
class FakeModelEnd:
    type: object
    created_at: str
    session_id: str
    reply_id: str
    model_name: str
    input_tokens: int
    output_tokens: int
    finished_reason: object


@dataclass
class FakeConfirm:
    type: object
    created_at: str
    session_id: str
    reply_id: str
    tool_calls: list[dict[str, str]]


@dataclass
class FakeMemory:
    type: object
    created_at: str
    session_id: str
    reply_id: str
    layer: str
    state: str
    tokens_before: int
    tokens_after: int


def test_golden_model_call_end() -> None:
    """golden：完整投影形状。新增/删除字段必须同时改这里。"""
    data = event_to_dict(
        FakeModelEnd(
            type=FakeEnum("MODEL_CALL_END"),
            created_at="2026-11-23T14:00:00+00:00",
            session_id="s1",
            reply_id="r1",
            model_name="qwen3.8-flash",
            input_tokens=100,
            output_tokens=50,
            finished_reason=FakeEnum("stop"),
        )
    )
    assert data == {
        "type": "MODEL_CALL_END",
        "created_at": "2026-11-23T14:00:00+00:00",
        "session_id": "s1",
        "reply_id": "r1",
        "model_name": "qwen3.8-flash",
        "input_tokens": 100,
        "output_tokens": 50,
        "finished_reason": "stop",
    }
    assert contract_error(data) is None


def test_confirm_event_keeps_renderable_tool_calls() -> None:
    """确认事件必须保留精简 tool_calls，否则前端卡片是空壳。"""
    data = event_to_dict(
        FakeConfirm(
            type=FakeEnum("REQUIRE_USER_CONFIRM"),
            created_at="t",
            session_id="s1",
            reply_id="r1",
            tool_calls=[{"id": "c1", "name": "Bash", "input": '{"command": "ls"}'}],
        )
    )
    assert data["type"] == "REQUIRE_USER_CONFIRM"
    assert data["tool_calls"] == [
        {"tool_call_id": "c1", "name": "Bash", "input": "ls", "risk": "exec"}
    ]
    assert contract_error(data) is None


def test_memory_fields_survive_projection() -> None:
    """记忆事件的结构化字段不能被投影层丢掉（历史上丢过，前端只看到空壳）。"""
    data = event_to_dict(
        FakeMemory(
            type=FakeEnum("MEMORY_RETRIEVE_END"),
            created_at="t",
            session_id="s1",
            reply_id="r1",
            layer="long",
            state="ok",
            tokens_before=10,
            tokens_after=8,
        )
    )
    for key in ("layer", "state", "tokens_before", "tokens_after"):
        assert key in data
    assert contract_error(data) is None


def test_every_projection_has_base_fields() -> None:
    """基础字段永远存在，缺失时补空串 —— 下游不必写 getattr 兜底。"""
    data = event_to_dict(FakeEnum("UNKNOWN"))
    for key in EVENT_BASE_FIELDS:
        assert key in data
    assert contract_error(data) is None


def test_unknown_event_types_are_reported_but_not_fatal() -> None:
    """未知类型只报告、不抛异常：框架升级新增事件时投影层应透传而不是丢帧。"""
    assert unknown_event_types([{"type": "FUTURE_EVENT"}]) == ["FUTURE_EVENT"]
    assert contract_error({"type": "FUTURE_EVENT"}) is None


def test_frontend_handlers_are_covered_by_event_types() -> None:
    """前端 handler 消费的每个 type 都必须登记在 `EVENT_TYPES`。

    反过来不要求：后端有些事件（如内部 delta）前端暂时不渲染。
    这条测试的失败信息会直接列出缺失的 type。
    """
    pattern = re.compile(r"^  ([A-Z][A-Z0-9_]+):", re.MULTILINE)
    consumed: set[str] = set()
    for path in sorted(_HANDLERS.glob("*.ts")):
        if path.name.endswith(".test.ts"):
            continue
        consumed.update(pattern.findall(path.read_text(encoding="utf-8")))
    missing = sorted(consumed - EVENT_TYPES)
    assert missing == [], f"前端已消费但未登记的事件类型: {missing}"
