"""组合根入口：`import` 不构造应用，`app` 单例惰性且唯一。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"


def _run(code: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(_SRC)}
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        cwd=_SRC.parent,
        timeout=120,
    )


def test_import_does_not_build_the_app() -> None:
    """只 import 包不应读 .env / 建 FastAPI：CLI 与测试导入它时零副作用。"""
    result = _run(
        "import devops_agent.app as m; "
        "assert 'app' not in vars(m), 'app 在 import 期就被构造了'; "
        "print('lazy')"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "lazy"


def test_app_attribute_is_a_singleton() -> None:
    """`app` 属性两次访问必须是同一个实例；uvicorn 与测试共用这一份。"""
    result = _run(
        "import devops_agent.app as m; a = m.app; b = m.app; assert a is b; print(type(a).__name__)"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "FastAPI"


def test_legacy_main_module_entry_still_resolves() -> None:
    """旧 ASGI 目标 `devops_agent.app.main:app`（IDE 配置常见）必须继续可用。

    回归：入口收敛后 `main.py` 不再有模块级 `app`，uvicorn 报
    `Attribute "app" not found in module "devops_agent.app.main"`。
    """
    result = _run(
        "from devops_agent.app import app as canonical; "
        "from devops_agent.app.main import app as legacy; "
        "assert legacy is canonical; "
        "print(type(legacy).__name__)"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "FastAPI"
