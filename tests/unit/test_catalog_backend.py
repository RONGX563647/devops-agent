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
    backend = _CapturingLocal()
    toolkit = build_toolkit_for(["glob"], tmp_path, backend_factory=lambda: backend)
    _call_glob(toolkit)

    argv = backend.calls[0]
    assert argv[0] == sys.executable
    assert argv[1].endswith("_glob_helper.py")
    assert not argv[1].startswith("/root/.agentscope/")


def test_default_backends_stay_local_and_distinct(tmp_path: Path) -> None:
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
