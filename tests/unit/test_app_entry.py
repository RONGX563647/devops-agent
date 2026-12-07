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
