"""工具 backend 注入与 tool_cwd 透传（Docker 执行面的接线点）。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from agentscope.tool import ExecResult, LocalBackend, Toolkit

from devops_agent.execution.target import CONTAINER_GLOB_HELPER
from devops_agent.tooling.catalog import build_toolkit_for

_ALL = ["bash", "read", "glob", "grep", "write", "edit"]
_TOOL_NAMES = ("Bash", "Read", "Glob", "Grep", "Write", "Edit")


class _RemoteBackend:
    """非 `LocalBackend` 的替身：POSIX 拼接 + 记录 argv（模拟容器内 backend）。

    `Glob` 用 `isinstance(backend, LocalBackend)` 判断「本机还是容器」，所以要
    测容器的 argv 就不能继承 `LocalBackend`。
    """

    def __init__(self, root: str = "/workspace") -> None:
        self._root = root
        self.calls: list[list[str]] = []

    async def getcwd(self) -> str:
        return self._root

    def isabs(self, path: str) -> bool:
        return path.startswith("/")

    def join_path(self, path: str, *paths: str) -> str:
        return "/".join([path.rstrip("/"), *(part.strip("/") for part in paths)])

    async def is_dir(self, path: str) -> bool:
        return True

    async def exec_shell(
        self,
        command: list[str],
        *,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> ExecResult:
        self.calls.append(list(command))
        return ExecResult(exit_code=0, stdout=b"[]", stderr=b"")


class _CapturingLocal(LocalBackend):
    """本机 backend 的替身：只截获 argv，不真的去跑脚本。"""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[list[str]] = []

    async def exec_shell(
        self,
        command: list[str],
        *,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> ExecResult:
        self.calls.append(list(command))
        return ExecResult(exit_code=0, stdout=b"[]", stderr=b"")


def _backends(toolkit: Toolkit) -> dict[str, object]:
    async def collect() -> dict[str, object]:
        result: dict[str, object] = {}
        for name in _TOOL_NAMES:
            tool = await toolkit.get_tool(name)
            assert tool is not None
            result[name] = tool._backend
        return result

    return asyncio.run(collect())


def test_injected_backend_is_shared(tmp_path: Path) -> None:
    """Docker 模式：六个工具共用一个无状态 backend。"""
    shared = LocalBackend()
    toolkit = build_toolkit_for(
        _ALL, tmp_path, backend_factory=lambda: shared, tool_cwd="/workspace"
    )
    backends = _backends(toolkit)
    assert all(item is shared for item in backends.values())


def test_tool_cwd_anchors_bash(tmp_path: Path) -> None:
    toolkit = build_toolkit_for(["bash"], tmp_path, tool_cwd="/workspace")
    shell = asyncio.run(toolkit.get_tool("Bash"))
    assert shell is not None
    assert shell._cwd == "/workspace"


def test_default_backends_stay_local_and_distinct(tmp_path: Path) -> None:
    """不注入时保持既有语义：每个工具独占一个锚在工作目录的 backend。"""
    toolkit = build_toolkit_for(["grep", "glob"], tmp_path)

    async def inspect() -> tuple[str, str, object, object]:
        grep = await toolkit.get_tool("Grep")
        glob = await toolkit.get_tool("Glob")
        assert grep is not None and glob is not None
        return (
            await grep._backend.getcwd(),
            await glob._backend.getcwd(),
            grep._backend,
            glob._backend,
        )

    grep_cwd, glob_cwd, grep_backend, glob_backend = asyncio.run(inspect())
    assert grep_cwd == glob_cwd == str(tmp_path.resolve())
    assert grep_backend is not glob_backend


def _call_glob(toolkit: Toolkit) -> None:
    async def run() -> None:
        tool = await toolkit.get_tool("Glob")
        assert tool is not None
        await tool.call(pattern="**/*.py")

    asyncio.run(run())


def test_glob_runs_the_container_side_helper(tmp_path: Path) -> None:
    """容器模式必须用沙箱内的脚本路径 + `python3`。

    回归点：`Glob` 省略 `glob_helper_path` 时会用 `importlib.resources` 解析出
    **宿主**上的脚本路径，容器里的 `/bin/sh` 找不到它，表现为
    `_glob_helper.py: No such file or directory`。
    """
    backend = _RemoteBackend()
    toolkit = build_toolkit_for(
        ["glob"],
        tmp_path,
        backend_factory=lambda: backend,
        tool_cwd="/workspace",
        glob_helper_path=CONTAINER_GLOB_HELPER,
    )
    _call_glob(toolkit)

    argv = backend.calls[0]
    assert argv[0] == "python3"
    assert argv[1] == CONTAINER_GLOB_HELPER
    assert argv[2] == "--pattern=**/*.py"
    assert argv[3] == "--base-dir=/workspace"


def test_glob_stays_on_the_host_interpreter_locally(tmp_path: Path) -> None:
    """本机模式保持原样：当前解释器 + 宿主脚本路径，不受容器接线影响。"""
    backend = _CapturingLocal()
    toolkit = build_toolkit_for(["glob"], tmp_path, backend_factory=lambda: backend)
    _call_glob(toolkit)

    argv = backend.calls[0]
    assert argv[0] == sys.executable
    assert argv[1].endswith("_glob_helper.py")
    assert not argv[1].startswith(CONTAINER_GLOB_HELPER)
