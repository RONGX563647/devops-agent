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


def test_entry_points_behave_as_specified() -> None:
    """三条入口契约在**同一个**解释器里验证：起一次子进程即可。

    合并成一个进程不是为了少写几行：每个子进程要重新 import 整个应用
    （约 4 秒），三个测试就是 12 秒 —— 而它们验的是同一份「入口语义」。
    """
    result = _run(
        "import devops_agent.app as m; "
        "assert 'app' not in vars(m), 'app 在 import 期就被构造了'; "
        "a = m.app; b = m.app; "
        "assert a is b, 'app 属性不是单例'; "
        "from devops_agent.app.main import app as legacy; "
        "assert legacy is a, '旧入口 main:app 不是同一个实例'; "
        "print(type(a).__name__)"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "FastAPI"
