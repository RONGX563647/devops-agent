from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from devops_agent.app.container import ApplicationContainer
from devops_agent.conversation.runtime import assembly
from devops_agent.conversation.runtime.scope_runtime import AgentScopeRuntime
from devops_agent.conversation.runtime.workspace_note import workspace_brief
from devops_agent.conversation.sessions import SessionRegistry
from devops_agent.workspace.adapters.sandbox_runtime import execution_for
from devops_agent.workspace.models import WorkspaceRef

_PROFILE = SimpleNamespace(key="workspace")


def _execution(host: str) -> SimpleNamespace:
    return SimpleNamespace(
        host_workdir=Path(host),
        tool_workdir=host,
        shell=None,
        uses_shared_backend=False,
        backend_factory=None,
        mode="local",
    )


def _request(manager: Any) -> Any:
    app = SimpleNamespace()
    ApplicationContainer.install(app, sandbox_manager=manager)
    return SimpleNamespace(app=app)


class _Manager:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def ensure(self, host_workdir: Any, **_kwargs: Any) -> Any:
        self.calls.append(str(host_workdir))
        return SimpleNamespace(host_workdir=Path(host_workdir), tool_workdir=str(host_workdir))


def test_execution_follows_workspace_root(tmp_path: Path) -> None:
    manager = _Manager()
    ref = WorkspaceRef(id="ws_1", root_path=str(tmp_path))
    target = asyncio.run(execution_for(_request(manager), ref))
    assert manager.calls == [str(tmp_path)]
    assert target is not None


def test_unbound_session_keeps_startup_execution(tmp_path: Path) -> None:
    manager = _Manager()
    assert asyncio.run(execution_for(_request(manager), None)) is None
    assert manager.calls == []


def test_missing_workspace_dir_is_409_not_an_empty_workspace(tmp_path: Path) -> None:
    manager = _Manager()
    gone = WorkspaceRef(id="ws_2", root_path=str(tmp_path / "deleted"))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(execution_for(_request(manager), gone))
    assert exc.value.status_code == 409
    assert exc.value.detail == "workspace_root_missing"
    assert manager.calls == []


def test_factory_prefers_this_turn_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_build(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return "runtime"

    monkeypatch.setattr(assembly, "build_agentscope_runtime", fake_build)
    startup = _execution("/startup")
    base = AgentScopeRuntime(object(), execution=startup)  # type: ignore[arg-type]
    make = assembly.session_runtime_factory(base)
    ref = WorkspaceRef(
        id="ws_1",
        root_path="C:/code/repo",
        name="demo",
        source="worktree",
        branch="agent/demo-1",
    )

    make("s1", _PROFILE, None, workspace=ref, execution="PER_WORKSPACE")

    assert captured["execution"] == "PER_WORKSPACE"
    assert captured["workdir"] == "C:/code/repo"
    assert captured["workspace_id"] == "ws_1"
    assert "demo" in captured["workspace_brief"]


def test_factory_falls_back_to_startup_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        assembly, "build_agentscope_runtime", lambda **kw: captured.update(kw) or "runtime"
    )
    startup = _execution("/startup")
    base = AgentScopeRuntime(object(), execution=startup)  # type: ignore[arg-type]
    assembly.session_runtime_factory(base)("s1", _PROFILE, None)
    assert captured["execution"] is startup
    assert captured["workdir"] is None


def test_registry_rebuilds_when_execution_workdir_changes(tmp_path: Path) -> None:
    built: list[dict[str, Any]] = []

    def factory(session_id: str, profile: Any, state: Any, web_search: Any, **kwargs: Any) -> Any:
        built.append(kwargs)
        return SimpleNamespace()

    registry = SessionRegistry(factory, db_path=tmp_path / "obs.db", max_entries=4)
    ref = WorkspaceRef(id="ws_1", root_path=str(tmp_path))
    first = registry.acquire(
        "s1", _PROFILE, None, workspace=ref, execution=SimpleNamespace(host_workdir=tmp_path / "a")
    )
    second = registry.acquire(
        "s1", _PROFILE, None, workspace=ref, execution=SimpleNamespace(host_workdir=tmp_path / "b")
    )
    same = registry.acquire(
        "s1", _PROFILE, None, workspace=ref, execution=SimpleNamespace(host_workdir=tmp_path / "b")
    )

    assert first is not second
    assert same is second
    assert len(built) == 2
    assert second.execution_host == str(tmp_path / "b")


def test_workspace_brief_tells_the_model_where_it_is() -> None:
    ref = WorkspaceRef(
        id="ws_1",
        root_path="C:/managed/ws_1/repo",
        name="devops-agent",
        source="git",
        remote_url="https://github.com/org/devops-agent.git",
        branch="main",
    )
    text = workspace_brief(ref)
    assert "C:/managed/ws_1/repo" in text
    assert "devops-agent" in text
    assert "远端克隆" in text
    assert "main" in text
    assert "https://github.com/org/devops-agent.git" in text


def test_workspace_brief_says_so_when_unbound() -> None:
    text = workspace_brief(None, "C:/startup")
    assert "没有绑定工作区" in text
    assert "C:/startup" in text


def test_real_runtime_actually_runs_in_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from devops_agent.conversation.runtime.workspace_note import WorkspaceNoteMiddleware
    from devops_agent.permission.model import resolve

    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "http://localhost:1")
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "dummy")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "stub")

    root = tmp_path / "repo"
    root.mkdir()
    base = AgentScopeRuntime(object(), execution=_execution(str(tmp_path / "startup")))  # type: ignore[arg-type]
    runtime = assembly.session_runtime_factory(base)(
        "s1",
        resolve("workspace"),
        None,
        workspace=WorkspaceRef(
            id="ws_1",
            root_path=str(root),
            name="demo",
            source="worktree",
            branch="agent/demo-1",
        ),
        execution=_execution(str(root)),
    )

    assert Path(runtime._workdir) == root  # noqa: SLF001 - 装配结果只能从这里观测
    assert Path(runtime._tool_workdir) == root  # noqa: SLF001
    chain = runtime._agent._model_call_middlewares  # noqa: SLF001
    notes = [m._brief for m in chain if isinstance(m, WorkspaceNoteMiddleware)]
    assert notes and str(root) in notes[0]
