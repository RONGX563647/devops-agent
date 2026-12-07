from __future__ import annotations

import importlib.util
import inspect
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("opensandbox") is None,
    reason="未安装 [opensandbox] extra，没有 SDK 契约可核对",
)


def _sandbox_class() -> Any:
    from opensandbox import Sandbox

    return Sandbox


def test_connect_is_classmethod_with_expected_keywords() -> None:
    sandbox_cls = _sandbox_class()
    assert isinstance(inspect.getattr_static(sandbox_cls, "connect"), classmethod)
    params = inspect.signature(sandbox_cls.connect).parameters
    assert "sandbox_id" in params
    assert "connection_config" in params


def test_termination_methods_exist_in_preferred_order() -> None:
    sandbox_cls = _sandbox_class()
    assert hasattr(sandbox_cls, "destroy") or hasattr(sandbox_cls, "kill")


def test_connection_config_accepts_our_keywords() -> None:
    from opensandbox.config.connection import ConnectionConfig

    params = inspect.signature(ConnectionConfig).parameters
    for name in ("api_key", "domain", "protocol", "request_timeout"):
        assert name in params, f"ConnectionConfig 不接受 {name}"


def test_agentscope_workspace_exposes_sandbox_id() -> None:
    from agentscope.workspace import OpenSandboxWorkspace

    assert isinstance(OpenSandboxWorkspace.sandbox_id, property)


def test_our_destroy_order_matches_sdk() -> None:
    sandbox_cls = _sandbox_class()
    for method in ("destroy", "kill", "delete"):
        action = getattr(sandbox_cls, method, None)
        if action is None:
            continue
        assert inspect.iscoroutinefunction(action), f"{method}() 不是协程"
        return
    pytest.fail("SDK 既没有 destroy() 也没有 kill()，销毁路径不可用")
