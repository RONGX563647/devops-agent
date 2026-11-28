"""工具可用性清单 —— 装配、热切与提示词共用的唯一事实来源。

同一条信息此前散在三处：系统提示写死四个工具、装配按档位拼名字、预检另算一遍
缺失依赖。三处一旦分叉，模型就会调用一个根本没注册的工具，或反复撞 exit 127
（缺 `rg`）与「当前事件循环不支持子进程」这两堵墙。

本模块只做纯计算：给定档位工具、联网开关、外部依赖缺失与子进程能力，算出
「真正注册了哪些工具、哪些不可用及原因」。提示词（尾部清单）与工具装配都从这里取，
不再各自维护一份。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from devops_agent.contract import SEARCH_TOOL_NAME
from devops_agent.tooling.preflight import dependency_of, missing_tools

# 工具名（小写，装配用）→ 模型与界面看到的名称
_DISPLAY_NAMES: dict[str, str] = {
    "bash": "Bash",
    "read": "Read",
    "glob": "Glob",
    "grep": "Grep",
    "write": "Write",
    "edit": "Edit",
    SEARCH_TOOL_NAME: SEARCH_TOOL_NAME,
}

# 依赖子进程的工具：事件循环不支持子进程时它们一个都跑不起来
_SUBPROCESS_TOOLS: tuple[str, ...] = ("bash", "glob", "grep")


def display_name(tool: str) -> str:
    """工具展示名；未登记的名字原样返回（新增工具不至于凭空消失）。"""
    return _DISPLAY_NAMES.get(tool, tool)


@dataclass(frozen=True, slots=True)
class ToolInventory:
    """本轮真正注册的工具，以及被排除的工具与原因。

    Attributes:
        registered: 实际注册的工具名（小写，保持装配顺序）。
        unavailable: 被排除的工具名 → 原因（如「缺少 rg」）。
    """

    registered: tuple[str, ...]
    unavailable: dict[str, str] = field(default_factory=dict)

    def note(self) -> str:
        """给模型看的一句话清单：共有几个、叫什么、哪些不能用。"""
        names = "、".join(display_name(name) for name in self.registered) or "无"
        text = f"本会话可用工具（共 {len(self.registered)} 个）：{names}。"
        if self.unavailable:
            reasons = "；".join(
                f"{display_name(tool)}（{reason}）" for tool, reason in self.unavailable.items()
            )
            text += f"不可用：{reasons}。不要调用不可用的工具，改用已注册的同类工具。"
        return text


def _subprocess_reasons(exec_available: bool) -> dict[str, str]:
    """子进程能力缺失时，依赖它的三个工具都不可用。"""
    if exec_available:
        return {}
    return {tool: "当前事件循环不支持子进程" for tool in _SUBPROCESS_TOOLS}


def _missing_reasons(missing: Iterable[str] | None) -> dict[str, str]:
    """把缺失的工具翻译成「缺哪个可执行文件」；省略时现场探测。"""
    reasons: dict[str, str] = {}
    for tool in missing_tools() if missing is None else missing:
        binary = dependency_of(tool)
        reasons[tool] = f"缺少 {binary}" if binary else "外部依赖缺失"
    return reasons


def resolve_inventory(
    tools: Sequence[str],
    *,
    search: bool = False,
    exec_available: bool = True,
    missing: Iterable[str] | None = None,
) -> ToolInventory:
    """算出实际注册清单与不可用清单。

    `missing` 省略时现场探测外部依赖（`rg` 等）；测试传空集合即可与机器状态无关。
    `exec_available=False`（事件循环不支持子进程且兼容层没装上）会排除
    bash / glob / grep —— 注册了也只会得到运行时错误。

    联网工具不在档位 `tools` 里，由 `search` 单独追加在末尾。
    """
    wanted = list(tools)
    if search:
        wanted.append(SEARCH_TOOL_NAME)
    requested = set(wanted)
    reasons = {**_subprocess_reasons(exec_available), **_missing_reasons(missing)}
    unavailable = {tool: reason for tool, reason in reasons.items() if tool in requested}
    registered = tuple(tool for tool in wanted if tool not in unavailable)
    return ToolInventory(registered=registered, unavailable=unavailable)
