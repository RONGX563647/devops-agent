"""执行适配器的纯逻辑分支：配置解析、工具映射与沙箱落地（不连真实 MCP）。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from devops_agent.execution.adapters.capability_runner import (
    LocalCapabilityRunner,
    SandboxCapabilityRunner,
    _chunk_text,
    _client_spec,
    _expand,
    _tool_from_raw,
)
from devops_agent.ports import McpServerSpec, SkillFiles


def _spec(transport: str = "stdio") -> McpServerSpec:
    return McpServerSpec(
        capability_id="cap_1",
        name="demo",
        transport=transport,
        placement="local",
        command="echo",
        args=("hi",),
        url="https://example.com/mcp",
    )


def test_expand_plaintext_and_missing_vault(monkeypatch: pytest.MonkeyPatch) -> None:
    """明文原样保留；缺失的 vault 引用显式报错。"""
    assert _expand({"TOKEN": "plain"}) == {"TOKEN": "plain"}
    monkeypatch.setattr(
        "devops_agent.execution.adapters.capability_runner.resolver",
        lambda: lambda name: None,
    )
    with pytest.raises(RuntimeError):
        _expand({"TOKEN": "vault://missing"})


def test_client_spec_stateful_for_stdio() -> None:
    """stdio 必须显式 connect，http 为无状态。"""
    stdio, stateful = _client_spec(_spec("stdio"))
    assert stateful is True
    assert stdio.mcp_config.type == "stdio_mcp"
    http, stateful_http = _client_spec(_spec("http"))
    assert stateful_http is False
    assert http.mcp_config.type == "http_mcp"


def test_tool_from_raw_and_chunk_text() -> None:
    """注解映射读写；ToolChunk 文本拼接。"""
    raw = SimpleNamespace(
        name="search",
        description="搜索",
        input_schema={"type": "object"},
        annotations=SimpleNamespace(read_only_hint=True),
    )
    tool = _tool_from_raw(raw)
    assert tool.read_only is True
    assert tool.input_schema == {"type": "object"}
    chunk = SimpleNamespace(content=[SimpleNamespace(text="a"), SimpleNamespace(text="b")])
    assert _chunk_text(chunk) == "a\nb"
    assert _chunk_text(SimpleNamespace(content=[])) == str(SimpleNamespace(content=[]))


def test_sandbox_stdio_is_explicitly_unsupported() -> None:
    """沙箱内 stdio 不静默回落宿主，而是明确报不支持。"""
    runner = SandboxCapabilityRunner(backend=None, tool_workdir="/workspace")  # type: ignore[arg-type]
    result = asyncio.run(runner.probe_mcp(_spec("stdio")))
    assert result.ok is False
    assert result.error_code == "capability_transport_unsupported"


class _FakeBackend:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def join_path(self, *parts: str) -> str:
        return "/".join(parts)

    async def write_file(self, path: str, data: bytes) -> None:
        self.files[path] = data


def test_sandbox_materialize_writes_to_backend() -> None:
    """技能文件写进沙箱 backend 的相对路径。"""
    backend = _FakeBackend()
    runner = SandboxCapabilityRunner(backend, "/workspace", "sbx-1")  # type: ignore[arg-type]
    result = asyncio.run(
        runner.materialize_skill(
            SkillFiles(
                capability_id="cap_2",
                name="review",
                root="review",
                files=(("SKILL.md", "# hi"),),
            )
        )
    )
    assert result.ok is True
    assert result.sandbox_id == "sbx-1"
    assert backend.files["/workspace/skills/review/SKILL.md"] == b"# hi"


def test_local_materialize_is_noop() -> None:
    """本地技能已由导入接口落盘，runner 只返回路径。"""
    result = asyncio.run(
        LocalCapabilityRunner().materialize_skill(
            SkillFiles(capability_id="cap_3", name="x", root="/tmp/x")
        )
    )
    assert result.ok is True
    assert result.path == "/tmp/x"
