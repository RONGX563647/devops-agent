from __future__ import annotations

import hashlib
import os
from pathlib import Path

from devops_agent.config import env_str
from devops_agent.contract import shell_name
from devops_agent.model import ModelParams, effective_params

DEFAULT_SYSTEM_PROMPT = "你是 DevOps 助手，帮助处理持续交付、项目排期与 Bug 定位。"


WORKDIR_ENV = "DEVOPS_AGENT_WORKDIR"


_TOOL_PROMPT = """常用工具（完整清单与当前可用性见每次请求末尾的说明）：
- shell（工具名 {shell_tool}）：执行命令行，语法为 {shell}，工作目录 {workdir}
- {read_tool} / {glob_tool} / {grep_tool}：读文件、按模式找文件、按正则搜内容
硬性要求：
1. 需要文件内容、目录列表、命令输出时，必须真的发起工具调用；
   不要用「工具调用 xxx」这样的文字描述代替调用。
2. 不要编造命令输出或文件内容。工具失败就据实说明失败原因；
   同一个工具连续失败两次就换手段（例如 {glob_tool} 与 shell 互换）；
   换过两种手段仍然失败就停止尝试，说明缺了什么、用已有信息回答，
   不要继续换第三种写法重试。上下文里标注「本轮未能取到的材料」时，
   不要再尝试抓取或读取它们。
3. 最终回答用中文，可用 Markdown（标题、列表、表格、代码块）；引用工具输出时保持原样。
4. 以请求末尾的清单为准：那里没列出、或标注「不可用」的工具不要调用。"""


def resolve_workdir(workdir: str | os.PathLike[str] | None = None) -> Path:
    if workdir is not None:
        return Path(workdir).expanduser().resolve()
    return Path(env_str(WORKDIR_ENV) or os.getcwd()).expanduser().resolve()


PROMPT_ID = "agent-system"
PROMPT_VERSION = "v5"


def _shell_name() -> str:
    return shell_name()


def _shell_note(shell_label: str) -> str:
    if "cmd.exe" not in shell_label:
        return ""
    return (
        "\n当前 shell 是 cmd.exe（Windows）：用 dir / type / findstr 等 cmd 命令，"
        "不要用 ls / cat / grep；查找文件用 Glob，检索内容用 Grep 工具。"
    )


def _render_system_prompt(workdir_label: str, shell_label: str) -> str:
    tool_prompt = _TOOL_PROMPT.format(
        shell_tool="Bash",
        shell=shell_label,
        workdir=workdir_label,
        read_tool="Read",
        glob_tool="Glob",
        grep_tool="Grep",
    )
    return "\n\n".join([DEFAULT_SYSTEM_PROMPT, tool_prompt + _shell_note(shell_label)])


def build_system_prompt(
    workdir: str | os.PathLike[str] | None = None,
    *,
    shell: str | None = None,
) -> str:
    return _render_system_prompt(str(resolve_workdir(workdir)), shell or _shell_name())


def canonical_system_prompt() -> str:
    return _render_system_prompt("<workdir>", "<shell>")


def prompt_fingerprint() -> str:
    payload = f"{PROMPT_ID}:{PROMPT_VERSION}\n{_render_system_prompt('<workdir>', '<shell>')}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def prompt_bytes_sha(workdir: str | os.PathLike[str] | None = None) -> str:
    return hashlib.sha256(build_system_prompt(workdir).encode("utf-8")).hexdigest()


def profile_note_sha(profile_key: str) -> str:
    from devops_agent.conversation.runtime.profile_note import policy_note  # noqa: PLC0415
    from devops_agent.permission import PROFILES  # noqa: PLC0415 - 避免循环 import

    profile = PROFILES.get(profile_key)
    note = policy_note(profile) if profile is not None else ""
    return hashlib.sha256(note.encode("utf-8")).hexdigest()


def prompt_factors(
    workdir: str | os.PathLike[str] | None = None,
    params: ModelParams | None = None,
) -> dict[str, str]:
    active = params if params is not None else effective_params(stored={})
    return {
        "prompt_sha": prompt_fingerprint(),
        "prompt_bytes_sha": prompt_bytes_sha(workdir),
        "shell_platform": _shell_name(),
        "params_sha": active.fingerprint(),
    }
