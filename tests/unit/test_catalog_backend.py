"""工具 backend 注入与 tool_cwd 透传（Docker 执行面的接线点）。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from agentscope.tool import ExecResult, LocalBackend, Toolkit

from devops_agent.tooling.catalog import build_toolkit_for

_ALL = ["bash", "read", "glob", "grep", "write", "edit"]
_TOOL_NAMES = ("Bash", "Read", "Glob", "Grep", "Write", "Edit")

_REMOTE_HELPER = "/root/.agentscope/_glob_helper.py"


class _RemoteBackend:
    """非 `LocalBackend` 的替身：POSIX 拼接 + 记录 argv（模拟容器内 backend）。

    `Glob` 用 `isinstance(backend, LocalBackend)` 决定解释器与脚本路径，
    所以「远端」必须用真不是 `LocalBackend` 的替身，不能拿 LocalBackend 冒充。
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


def _call_glob(toolkit: Toolkit) -> None:
    async def run() -> None:
        tool = await toolkit.get_tool("Glob")
        assert tool is not None
        await tool.call(pattern="**/*.py")

    asyncio.run(run())


def test_remote_glob_helper_uses_container_path(tmp_path: Path) -> None:
    """远端 backend 不能用宿主安装路径：容器里解析成 `/workspace/E:\\…` 必失败。

    断言落在 argv 上而不是私有属性上——「路径对了、解释器错了」同样找不到文件。
    """
    backend = _RemoteBackend()
    toolkit = build_toolkit_for(
        ["glob"], tmp_path, backend_factory=lambda: backend, tool_cwd="/workspace"
    )
    _call_glob(toolkit)

    argv = backend.calls[0]
    assert argv[0] == "python3"
    assert argv[1] == _REMOTE_HELPER
    assert argv[3] == "--base-dir=/workspace"


def test_local_backend_from_a_factory_keeps_the_host_path(tmp_path: Path) -> None:
    """注入的 backend 是本机 backend 时，路径必须跟着解释器回到宿主。

    回归点：判据若用「有没有注入 factory」，这一组合会得到
    `sys.executable + /root/.agentscope/_glob_helper.py` —— 宿主上没有这个文件。
    """
    backend = _CapturingLocal()
    toolkit = build_toolkit_for(["glob"], tmp_path, backend_factory=lambda: backend)
    _call_glob(toolkit)

    argv = backend.calls[0]
    assert argv[0] == sys.executable
    assert argv[1].endswith("_glob_helper.py")
    assert not argv[1].startswith("/root/.agentscope/")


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
