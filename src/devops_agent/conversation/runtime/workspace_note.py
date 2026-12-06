"""工作区说明 —— 追加在模型请求最后一条消息，而不是写进系统提示。

为什么值得单独一个模块：模型此前只从系统提示里拿到一句「工作目录 X」，不知道自己
在哪个工作区、代码是从哪来的。真实会话里出现过两连败的情况 —— 用户问「这个工作区
从远程 clone 的仓库你放在哪了」，模型答「我没有 clone 过任何仓库，我的工作区是
E:\\code\\devops-agent」，而它其实就绑在一个克隆出来的工作区上。

位置与档位说明一致（`runtime/profile_note.py`）：系统提示在请求最前面，那里改一个
字节，后面的工具 schema 与整段历史全部作废；说明放在消息末尾，不写进历史快照，
下一轮不会重复累积。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from agentscope.agent import Agent
from agentscope.message import Msg
from agentscope.middleware import MiddlewareBase

from devops_agent.memory import injected_note

# 来源的中文说法：模型据此回答「这仓库是哪来的」，不用猜
_SOURCE_LABEL = {
    "git": "远端克隆",
    "worktree": "本地仓库的工作树",
    "local": "本地目录（原地引用）",
}

# 沙箱与宿主不一致的两种事实：都必须写进提示词，否则模型会拿旧代码当当前代码。
_STATE_NOTES = {
    "workspace_dirty": "宿主工作树有未提交改动，沙箱里只有已提交内容；"
    "回答代码状态时不要假设这些改动已经在沙箱里。",
    "sandbox_seed_behind": "沙箱没有追上宿主的新提交（有未回灌改动）；"
    "以沙箱当前内容为准，并提醒用户先同步。",
}

_UNBOUND = (
    "本轮没有绑定工作区，执行目录是部署默认目录 {workdir}。"
    "用户问「你在哪个工作区」时按这个事实回答：没有工作区绑定，"
    "目录里的内容就是这个目录的全部内容，不要假设别处还有一份副本。"
)

_BOUND = """本轮工作区：{name}（{source_label}）。
执行目录：{root}
{branch_line}{remote_line}shell 的工作目录与文件工具的路径基准都是这个目录；相对路径都基于它。
回答「你在哪 / 代码放在哪」时直接用上面的路径，不要凭印象换成别的目录，也不要说自己没有工作区。"""

# 远端沙箱：宿主路径对模型不可见，必须把「我执行的地方」与「用户打开的地方」分开说。
# 最后一行不是冗余 —— 用户会问「我的文件在哪」，模型把宿主路径当成 cwd 正是 E-5 的错法。
_SANDBOX = """本轮工作区：{name}（{source_label}，远端沙箱）。
仓库位置（沙箱内）：{repo}
{tree_line}{state_line}{branch_line}{remote_line}宿主副本（你看不到，只在同步时用）：{root}
你的 shell 工作目录与文件工具路径基准是{exec_line}；相对于它的路径都基于它。
这是远端沙箱里的副本：宿主那份不在你的可写范围内，改动要经过一次回灌才出现在宿主。
沙箱内 git 的 origin 是本地 seed bundle，不是真实远端；不要尝试 push，改动通过回灌 patch 交付。
回答「你在哪 / 代码放在哪」时区分这两者，不要拿宿主路径当成自己的工作目录。"""


def _text(workspace: Any, name: str) -> str:
    """取字段的字符串形态：缺失、None、空串都归一成空串。"""
    return str(getattr(workspace, name, "") or "")


def _line(label: str, value: str) -> str:
    """`分支：x` 这样的一行；值为空就整行不出现。

    写 `分支：None` 比不写更糟——模型会把它当成一个真实的分支名念给用户。
    """
    if not value:
        return ""
    return f"{label}：{value}\n"


def workspace_brief(workspace: Any | None, workdir: str = "", execution: Any | None = None) -> str:
    """把工作区摊成一句说明；未绑定时也给出「没有工作区」这个事实。

    `execution` 是本次装配的执行面：远端模式下 `tool_workdir` 才是模型看得见的
    路径（`/workspace/repo` 或会话工作树），宿主 `root_path` 只作审计标签。
    省略 `execution` 时按工作区投影里的 `repo_path` 描述（设计期调用 / 单测）。
    """
    if workspace is None:
        return _UNBOUND.format(workdir=workdir or "未知") if workdir else ""
    source = _text(workspace, "source")
    label = _SOURCE_LABEL.get(source) or source or "未登记来源"
    if _in_sandbox(workspace, execution):
        return _sandbox_brief(workspace, workdir, execution, label)
    return _BOUND.format(
        name=_text(workspace, "name") or _text(workspace, "id"),
        source_label=label,
        root=_text(workspace, "root_path") or workdir or "未知",
        branch_line=_line("分支", _text(workspace, "branch")),
        remote_line=_line("远端", _text(workspace, "remote_url")),
    )


def _in_sandbox(workspace: Any, execution: Any | None) -> bool:
    """这一轮模型看到的是不是沙箱里的那份代码（而不是宿主目录）。"""
    if not _text(workspace, "repo_path"):
        return False
    if _text(workspace, "sandbox_state") in ("", "none"):
        return False
    return str(getattr(execution, "mode", "") or "") in ("", "opensandbox")


def _sandbox_brief(workspace: Any, workdir: str, execution: Any | None, label: str) -> str:
    """远端沙箱版：宿主路径只作「你看不到的那份」，执行基准是沙箱内的路径。"""
    repo = _text(workspace, "repo_path")
    # 有执行面就用它的 `tool_workdir`；设计期 / 单测没有执行面时退回调用方传进来的
    # workdir —— 否则「本会话工作树」这一行会静默消失，模型会把仓库根当成自己的
    # 工作目录（多会话同时改一棵树就是这么来的）。
    cwd = (_text(execution, "tool_workdir") if execution is not None else "") or workdir
    tree = cwd if cwd and cwd != repo else ""
    note = _STATE_NOTES.get(_text(workspace, "sandbox_error"), "")
    return _SANDBOX.format(
        name=_text(workspace, "name") or _text(workspace, "id"),
        source_label=label,
        repo=repo,
        tree_line=_line("本会话工作树", tree),
        state_line=f"注意：{note}\n" if note else "",
        branch_line=_line("分支", _text(workspace, "branch")),
        remote_line=_line("远端", _text(workspace, "remote_url")),
        root=_text(workspace, "root_path") or "未知",
        exec_line=cwd or repo,
    )


class WorkspaceNoteMiddleware(MiddlewareBase):
    """在消息末尾补一句「你在哪个工作区」；只改本次请求，不进入会话历史。"""

    def __init__(self, brief: str = "") -> None:
        self._brief = brief

    def set_brief(self, brief: str) -> None:
        """工作区换了（同会话改绑不该发生，但重建时会走到这里）。"""
        self._brief = brief

    async def on_model_call(
        self,
        agent: Agent,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., Awaitable[Any]],
    ) -> Any:
        if not self._brief:
            return await next_handler(**input_kwargs)
        messages: list[Msg] = list(input_kwargs.get("messages") or [])
        messages.append(injected_note(self._brief, kind="workspace"))
        return await next_handler(messages=messages)


__all__ = ["WorkspaceNoteMiddleware", "workspace_brief"]
