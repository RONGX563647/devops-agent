"""子进程能力兼容 —— Windows 上 SelectorEventLoop 也能跑 shell / glob / grep。

问题现场（真实会话，一次跑了 56 步）：Bash、Glob、Grep 全部报

    The current event loop doesn't support subprocesses
    (e.g. SelectorEventLoop on Windows), use a ProactorEventLoop instead.

`asyncio` 的结论是对的：Windows 上只有 ProactorEventLoop 实现
`create_subprocess_exec`，Selector 循环里它直接抛 `NotImplementedError`。
而 Selector 循环不是我们选的 —— `uvicorn --reload` / `--workers > 1` 在 Windows
上会主动 `set_event_loop_policy(WindowsSelectorEventLoopPolicy())`（它自己要起
重载子进程）。于是「开发时用 --reload 启动」= 「Agent 的所有文件与命令工具全废」，
表现成模型在那儿反复换写法重试，用户只看到它一直失败。

为什么不直接改回 Proactor 策略：uvicorn 换策略是为了它自己的 reloader，抢回来会
把热重载弄坏；而运行中的循环也没法原地换类型。这里走窄路：只替换 agentscope
`LocalBackend.exec_shell` 这一个入口，循环不支持子进程时改用线程 + `subprocess`。
影响面只有本地执行面，不碰全局 asyncio，也不改变 POSIX / Docker 行为。
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_SUBPROCESS_HINT = "doesn't support subprocesses"
_installed = False


@dataclass(slots=True)
class ExecResult:
    """与框架 `ExecResult` 同形的返回值（exit_code / stdout / stderr）。

    刻意不 import 框架的私有类：`agentscope.tool._builtin._backend.ExecResult`
    在小版本升级时可能改名。工具层只按这三个字段消费，本地同形对象足以满足
    鸭子类型，且把「私有面」缩到只剩 patch 的类本身。
    """

    exit_code: int
    stdout: bytes
    stderr: bytes


def supports_subprocess() -> bool:
    """当前事件循环能否 `create_subprocess_exec`；非 Windows 恒为 True。"""
    if sys.platform != "win32":
        return True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # 没有运行中的循环：不构成问题
        return True
    return not isinstance(loop, asyncio.SelectorEventLoop)


def loop_kind() -> str:
    """当前循环的类名（`/health` 与启动日志用，便于一眼看出是哪种循环）。"""
    try:
        return type(asyncio.get_running_loop()).__name__
    except RuntimeError:
        return ""


async def _run_via_thread(command: list[str], cwd: str | None, timeout: float | None) -> Any:
    """线程里跑 `subprocess.run`，返回与 `ExecResult` 同形的对象。

    只在没有子进程支持的循环上用。`asyncio.to_thread` 依赖线程池，任何循环都有。
    """
    extra: dict[str, Any] = {}
    if sys.platform == "win32":
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def _call() -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(  # noqa: S603 - 命令由工具层给定，与原生实现同源
            command,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
            **extra,
        )

    try:
        done = await asyncio.to_thread(_call)
    except subprocess.TimeoutExpired:
        return ExecResult(exit_code=-1, stdout=b"", stderr=b"timed out")
    except (FileNotFoundError, NotADirectoryError, OSError) as exc:
        # 与原生实现一致：可执行文件找不到等同于 shell 的 127
        return ExecResult(exit_code=127, stdout=b"", stderr=str(exc).encode("utf-8"))
    return ExecResult(
        exit_code=done.returncode or 0,
        stdout=done.stdout or b"",
        stderr=done.stderr or b"",
    )


def _backend_module() -> Any:
    """惰性导入公开的 `LocalBackend`；单独成函数以便测试替换导入结果。

    不再走 `agentscope.tool._builtin._backend`：那是私有模块，改名后兼容层会
    静默失效。`agentscope.tool.LocalBackend` 与私有模块里的是同一个类对象，
    所以 patch 行为不变，但依赖面从未公开 API 收回到公开 API。
    """
    from agentscope.tool import LocalBackend  # noqa: PLC0415 - 依赖可选

    return LocalBackend


def install() -> bool:
    """替换 `LocalBackend.exec_shell`；已装过或依赖不可用时是空操作。"""
    global _installed
    if _installed:
        return True
    try:
        backend_cls = _backend_module()
    except ModuleNotFoundError as exc:
        if (exc.name or "") == "agentscope":
            # 没装 agentscope：本仓库之外的调用方，无需兼容也不该刷 warning
            logger.debug("未安装 agentscope，跳过子进程兼容")
        else:
            # agentscope 在、但私有模块路径变了：这是升级信号，必须留痕
            logger.warning(
                "agentscope 本地执行面导入失败（私有模块可能改名），子进程兼容未安装；"
                "无子进程的循环上 Bash/Glob/Grep 会失败",
                exc_info=True,
            )
        return False
    except Exception:  # noqa: BLE001 - 私有实现变化不能拦住进程启动
        logger.warning("agentscope 本地执行面结构变化，子进程兼容未安装", exc_info=True)
        return False

    original = backend_cls.exec_shell

    async def exec_shell(
        self: Any,
        command: list[str],
        *,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        if supports_subprocess():
            return await original(self, command, cwd=cwd, timeout=timeout)
        return await _run_via_thread(command, cwd, timeout)

    backend_cls.exec_shell = exec_shell
    _installed = True
    return True


def report() -> dict[str, Any]:
    """能力自述：`/health` 用它说明「工具能不能真的执行命令」。"""
    capable = supports_subprocess()
    return {
        "loop": loop_kind(),
        "supports_subprocess": capable,
        # 装过兼容层时，结论以线程回落为准：哪怕循环不支持，工具也还能用
        "exec_available": capable or _installed,
        "patched": _installed,
    }


__all__ = ["install", "loop_kind", "report", "supports_subprocess"]
