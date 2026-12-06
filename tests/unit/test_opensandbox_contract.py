"""OpenSandbox SDK 契约核对（SPEC-0026 §16 O-1）。

为什么需要这份测试：本仓库的销毁路径依赖 SDK 的 `connect` / `kill` / `destroy`，
但 SPEC-0026 落地时 SDK 未安装，只能写成「若存在则调用」。契约一变（比如
`delete()` 被移除、`connect()` 改签名），本仓库会在运行时才发现，而那时线上
已经在计费了。

这里直接 introspect 已安装的 SDK，把「我们依赖的那几个符号」钉成断言：
- `Sandbox.connect(sandbox_id=..., connection_config=...)` 是 classmethod；
- 终止方法按 `destroy → kill → delete` 依次尝试；
- `ConnectionConfig` 接受 `api_key` / `domain` / `protocol` / `request_timeout`。

装不了 `[opensandbox]` extra 时整份跳过（不是失败）：没装 SDK 就没有契约可核对。
"""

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
    """`Sandbox.connect` 必须能按 `sandbox_id=` + `connection_config=` 调用。"""
    sandbox_cls = _sandbox_class()
    assert isinstance(inspect.getattr_static(sandbox_cls, "connect"), classmethod)
    params = inspect.signature(sandbox_cls.connect).parameters
    assert "sandbox_id" in params
    assert "connection_config" in params


def test_termination_methods_exist_in_preferred_order() -> None:
    """终止方法至少要有 `destroy` 或 `kill`；两者都没有时销毁路径不可用。"""
    sandbox_cls = _sandbox_class()
    assert hasattr(sandbox_cls, "destroy") or hasattr(sandbox_cls, "kill")


def test_connection_config_accepts_our_keywords() -> None:
    """我们构造 `ConnectionConfig` 用的四个参数必须都被 SDK 接受。"""
    from opensandbox.config.connection import ConnectionConfig

    params = inspect.signature(ConnectionConfig).parameters
    for name in ("api_key", "domain", "protocol", "request_timeout"):
        assert name in params, f"ConnectionConfig 不接受 {name}"


def test_agentscope_workspace_exposes_sandbox_id() -> None:
    """框架的 `sandbox_id` property 是绑定行落库的唯一来源。"""
    from agentscope.workspace import OpenSandboxWorkspace

    assert isinstance(OpenSandboxWorkspace.sandbox_id, property)


def test_our_destroy_order_matches_sdk() -> None:
    """我们的销毁顺序里，第一个可用的方法必须真的是 SDK 提供的那一个。"""
    sandbox_cls = _sandbox_class()
    for method in ("destroy", "kill", "delete"):
        action = getattr(sandbox_cls, method, None)
        if action is None:
            continue
        assert inspect.iscoroutinefunction(action), f"{method}() 不是协程"
        return
    pytest.fail("SDK 既没有 destroy() 也没有 kill()，销毁路径不可用")
