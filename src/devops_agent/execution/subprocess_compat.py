from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from typing import Any

logger = logging.getLogger(__name__)

_SUBPROCESS_HINT = "doesn't support subprocesses"
_installed = False

_exec_result_type: Any = None


def _exec_result(*, exit_code: int, stdout: bytes, stderr: bytes) -> Any:
    if _exec_result_type is None:
        raise RuntimeError("执行面未安装：请先调用 install()")
    return _exec_result_type(exit_code=exit_code, stdout=stdout, stderr=stderr)


def supports_subprocess() -> bool:
    if sys.platform != "win32":
        return True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return True
    return not isinstance(loop, asyncio.SelectorEventLoop)


def loop_kind() -> str:
    try:
        return type(asyncio.get_running_loop()).__name__
    except RuntimeError:
        return ""


async def _run_via_thread(command: list[str], cwd: str | None, timeout: float | None) -> Any:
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
        return _exec_result(exit_code=-1, stdout=b"", stderr=b"timed out")
    except (FileNotFoundError, NotADirectoryError, OSError) as exc:
        return _exec_result(exit_code=127, stdout=b"", stderr=str(exc).encode("utf-8"))
    return _exec_result(
        exit_code=done.returncode or 0,
        stdout=done.stdout or b"",
        stderr=done.stderr or b"",
    )


def _backend_module() -> Any:
    global _exec_result_type
    from agentscope.tool import ExecResult, LocalBackend  # noqa: PLC0415 - 依赖可选

    _exec_result_type = ExecResult
    return LocalBackend


def install() -> bool:
    global _installed
    if _installed:
        return True
    try:
        backend_cls = _backend_module()
    except ModuleNotFoundError as exc:
        if (exc.name or "") == "agentscope":
            logger.debug("未安装 agentscope，跳过子进程兼容")
        else:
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
    capable = supports_subprocess()
    return {
        "loop": loop_kind(),
        "supports_subprocess": capable,
        "exec_available": capable or _installed,
        "patched": _installed,
    }


__all__ = ["install", "loop_kind", "report", "supports_subprocess"]
