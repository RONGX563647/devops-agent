"""统一权限决策：引擎与守卫必须产出同一种形状，拦截可归因到层与规则。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from devops_agent.contract import contract_error
from devops_agent.permission import PROFILES
from devops_agent.permission.decide import bash_decision, bash_decision_detail
from devops_agent.permission.decision import (
    ALLOW,
    DENY,
    LAYER_ENGINE,
    LAYER_GUARD,
    Decision,
    DecisionBuffer,
)
from devops_agent.tooling.guard import SensitivePathGuard


def test_engine_decision_has_layer_and_tool(tmp_path: Path) -> None:
    detail = bash_decision_detail(PROFILES["workspace"], "ls", tmp_path)
    assert detail.behavior == bash_decision(PROFILES["workspace"], "ls", tmp_path)
    assert detail.layer == LAYER_ENGINE
    assert detail.tool == "Bash"


def test_guard_decision_denies_sensitive_path(tmp_path: Path) -> None:
    guard = SensitivePathGuard(workdir=tmp_path, scope="workspace")
    denied = guard.decision("Read", {"file_path": str(tmp_path / ".env")})
    assert denied.behavior == DENY
    assert denied.layer == LAYER_GUARD
    assert denied.reason

    allowed = guard.decision("Read", {"file_path": str(tmp_path / "app.py")})
    assert allowed.behavior == ALLOW
    assert allowed.layer == LAYER_GUARD


def test_buffer_drains_only_non_allow_events() -> None:
    buffer = DecisionBuffer("s1")
    buffer.record(Decision(behavior=ALLOW, layer=LAYER_GUARD, tool="Read"))
    assert buffer.drain() == []

    buffer.record(
        Decision(
            behavior=DENY,
            layer=LAYER_GUARD,
            tool="Read",
            reason="敏感路径",
            rule=".env",
        )
    )
    events = buffer.drain()
    assert len(events) == 1
    event = events[0]
    assert event["type"] == "PERMISSION_DECISION"
    assert event["session_id"] == "s1"
    assert event["behavior"] == DENY
    assert event["layer"] == LAYER_GUARD
    assert event["rule"] == ".env"
    assert contract_error(event) is None
    # drain 是取走语义：同一帧不能重复下发
    assert buffer.drain() == []


class _ReadTool:
    name = "Read"


def test_guard_writes_denied_decisions_to_sink(tmp_path: Path) -> None:
    """守卫装进 toolkit 后，拒绝必须留下一条可观测决策。"""
    buffer = DecisionBuffer("s1")
    guard = SensitivePathGuard(workdir=tmp_path, scope="workspace", sink=buffer)

    async def handler(**_kwargs: Any) -> AsyncIterator[Any]:
        if False:  # pragma: no cover - 拒绝时不应走到工具
            yield None

    async def run() -> None:
        async for _chunk in guard.on_tool_call(
            _ReadTool(), {"file_path": str(tmp_path / ".env")}, handler
        ):
            pass

    asyncio.run(run())
    events = buffer.drain()
    assert events and events[0]["behavior"] == DENY
