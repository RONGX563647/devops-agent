from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Iterator

import pytest

from devops_agent.execution import subprocess_compat as compat


@pytest.fixture
def restored_backend() -> Iterator[None]:
    from agentscope.tool._builtin import _backend

    original = _backend.LocalBackend.exec_shell
    was_installed = compat._installed
    try:
        yield
    finally:
        _backend.LocalBackend.exec_shell = original  # type: ignore[method-assign]
        compat._installed = was_installed


def test_report_exposes_loop_and_capability() -> None:
    payload = compat.report()
    assert set(payload) == {"loop", "supports_subprocess", "exec_available", "patched"}
    assert isinstance(payload["supports_subprocess"], bool)

    assert payload["exec_available"] is True or not payload["supports_subprocess"]


def test_install_warns_when_private_backend_moves(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    compat._installed = False

    def broken() -> None:
        raise ModuleNotFoundError("no _backend", name="agentscope.tool._builtin._backend")

    monkeypatch.setattr(compat, "_backend_module", broken)
    with caplog.at_level(logging.WARNING):
        assert compat.install() is False
    assert any("子进程兼容未安装" in record.getMessage() for record in caplog.records)


def test_install_is_silent_when_agentscope_absent(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    compat._installed = False

    def absent() -> None:
        raise ModuleNotFoundError("no agentscope", name="agentscope")

    monkeypatch.setattr(compat, "_backend_module", absent)
    with caplog.at_level(logging.DEBUG):
        assert compat.install() is False
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


def test_install_is_idempotent(restored_backend: None) -> None:
    from agentscope.tool._builtin import _backend

    compat._installed = False
    assert compat.install() is True
    patched = _backend.LocalBackend.exec_shell
    assert compat.install() is True
    assert _backend.LocalBackend.exec_shell is patched


def test_exec_shell_falls_back_to_threads(restored_backend: None) -> None:
    from agentscope.tool._builtin import _backend

    compat._installed = False
    compat.install()
    monkey = pytest.MonkeyPatch()
    monkey.setattr(compat, "supports_subprocess", lambda: False)
    try:
        backend = _backend.LocalBackend()
        result = asyncio.run(
            backend.exec_shell(
                [sys.executable, "-c", "print('compat-ok')"],
                cwd=None,
                timeout=30,
            )
        )
    finally:
        monkey.undo()
    assert result.exit_code == 0
    assert b"compat-ok" in result.stdout


def test_exec_shell_reports_missing_binary_as_127(restored_backend: None) -> None:
    from agentscope.tool._builtin import _backend

    compat._installed = False
    compat.install()
    monkey = pytest.MonkeyPatch()
    monkey.setattr(compat, "supports_subprocess", lambda: False)
    try:
        result = asyncio.run(
            _backend.LocalBackend().exec_shell(["definitely-not-a-real-binary-xyz"])
        )
    finally:
        monkey.undo()
    assert result.exit_code == 127


def test_exec_shell_uses_native_path_when_supported(restored_backend: None) -> None:
    from agentscope.tool._builtin import _backend

    if not compat.supports_subprocess():
        pytest.skip("当前循环本就起不了子进程")
    compat._installed = False
    compat.install()
    result = asyncio.run(
        _backend.LocalBackend().exec_shell([sys.executable, "-c", "print('native')"], timeout=30)
    )
    assert result.exit_code == 0
    assert b"native" in result.stdout


def test_thread_fallback_returns_framework_exec_result(restored_backend: None) -> None:
    from agentscope.tool import ExecResult as FrameworkResult
    from agentscope.tool._builtin import _backend

    compat._installed = False
    compat.install()
    monkey = pytest.MonkeyPatch()
    monkey.setattr(compat, "supports_subprocess", lambda: False)
    try:
        backend = _backend.LocalBackend()
        success = asyncio.run(
            backend.exec_shell([sys.executable, "-c", "print('done')"], timeout=30)
        )
        failure = asyncio.run(
            backend.exec_shell([sys.executable, "-c", "raise SystemExit(3)"], timeout=30)
        )
    finally:
        monkey.undo()
    assert isinstance(success, FrameworkResult)
    assert success.ok() is True
    assert failure.exit_code == 3
    assert failure.ok() is False


def test_exec_result_requires_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(compat, "_exec_result_type", None)
    with pytest.raises(RuntimeError, match="install"):
        compat._exec_result(exit_code=0, stdout=b"", stderr=b"")


def test_public_and_private_local_backend_are_same_class() -> None:
    from agentscope.tool import LocalBackend
    from agentscope.tool._builtin import _backend

    assert LocalBackend is _backend.LocalBackend
