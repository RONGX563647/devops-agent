"""能力执行端口 —— 能力域与「在哪里跑」之间的稳定契约（SPEC-0024 §6.2）。

为什么单独抽端口：能力域只负责注册、启停与暴露判定，不 import agentscope /
opensandbox；探测、工具调用与技能文件落地由执行适配器实现。装配根按当前
`ExecutionTarget` 注入具体 runner，能力域只拿到端口。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class McpServerSpec:
    """一次 MCP 连接所需的非敏感配置（`vault://` 引用在 spawn 前解析）。"""

    capability_id: str
    name: str
    transport: str  # stdio / http / sse
    placement: str  # local / opensandbox / auto / remote
    command: str = ""
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    url: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    timeout_seconds: float = 8.0


@dataclass(frozen=True, slots=True)
class DiscoveredTool:
    """探测到的一个 MCP 工具（只读与否由服务端注解决定）。"""

    name: str
    description: str = ""
    input_schema: Mapping[str, object] = field(default_factory=dict)
    read_only: bool = False


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """探测结果：失败也返回（不抛异常），由服务层转成错误码与健康状态。"""

    ok: bool
    tools: tuple[DiscoveredTool, ...] = ()
    error_code: str = ""
    error: str = ""


@dataclass(frozen=True, slots=True)
class SkillFiles:
    """技能落地的输入：文件内容按相对路径给出，源目录仅用于本地校验。"""

    capability_id: str
    name: str
    root: str
    files: tuple[tuple[str, str], ...] = ()  # (相对路径, 文本内容)


@dataclass(frozen=True, slots=True)
class MaterializeResult:
    """技能落地结果；沙箱放置失败必须显式返回，不得静默回落宿主。"""

    ok: bool
    path: str = ""
    sandbox_id: str = ""
    error: str = ""


class CapabilityRunner(Protocol):
    """能力执行端口：探测、调用与技能落地。"""

    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        """连接 MCP 并列出工具；失败通过返回值表达。"""
        ...

    async def call_mcp(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> str:
        """调用一个已发现工具，返回文本结果。"""
        ...

    async def materialize_skill(self, skill: SkillFiles) -> MaterializeResult:
        """把技能文件放到目标执行面（本地或沙箱）。"""
        ...


def tools_from_schemas(schemas: Sequence[Mapping[str, object]]) -> tuple[DiscoveredTool, ...]:
    """测试与适配器共用的 schema → 工具转换（只在端口层做形状校验）。"""
    tools: list[DiscoveredTool] = []
    for item in schemas:
        name = str(item.get("name") or "")
        if not name:
            continue
        schema = item.get("input_schema") or item.get("inputSchema") or {}
        tools.append(
            DiscoveredTool(
                name=name,
                description=str(item.get("description") or ""),
                input_schema=schema if isinstance(schema, Mapping) else {},
                read_only=bool(item.get("read_only") or item.get("readOnlyHint")),
            )
        )
    return tuple(tools)
