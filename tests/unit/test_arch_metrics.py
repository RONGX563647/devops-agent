"""架构度量脚本的单测：子包扇出、框架表面、仓储写表解析。

脚本本身不进覆盖率，但它是 CI 门禁的计算核心；用临时源码树验证口径，
避免「门禁脚本自己错了却一直绿灯」。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_metrics():
    # 变异测试（mutmut）把源码复制到 `mutants/` 再跑测试，那一刻 `parents[2]`
    # 指向 `mutants/`，里面没有 `scripts/` —— 收集阶段就 FileNotFoundError。
    # 向上找真正含 `scripts/arch_metrics.py` 的目录，两种布局下都成立。
    root = next(
        candidate
        for candidate in Path(__file__).resolve().parents
        if (candidate / "scripts" / "arch_metrics.py").is_file()
    )
    spec = importlib.util.spec_from_file_location(
        "arch_metrics_under_test", root / "scripts" / "arch_metrics.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses 在装饰时按 __module__ 回查 sys.modules；不注册会直接 AttributeError。
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_subpackage_fanout_counts_other_top_modules(tmp_path: Path) -> None:
    metrics = _load_metrics()
    src = tmp_path / "src"
    _write(
        src / "pkg" / "sub" / "a.py",
        "from devops_agent.other import x\nfrom devops_agent.pkg.inside import y\n",
    )
    _write(src / "pkg" / "inside.py", "")
    _write(src / "other" / "__init__.py", "")
    assert metrics.subpackage_fanout({"pkg/sub": 8}, src=src) == {"pkg/sub": 1}


def test_framework_surface_flags_private_paths(tmp_path: Path) -> None:
    metrics = _load_metrics()
    src = tmp_path / "src"
    _write(
        src / "pkg" / "a.py",
        "from agentscope.tool import Toolkit\nfrom agentscope.tool._base import ToolBase\n",
    )
    _write(src / "pkg" / "b.py", "from devops_agent.contract import x\n")
    assert metrics.framework_surface(src=src) == {
        "framework_files": 1,
        "framework_import_sites": 2,
        "framework_private_refs": 1,
    }


def test_repository_write_tables_reads_write_sql(tmp_path: Path) -> None:
    metrics = _load_metrics()
    src = tmp_path / "src"
    _write(
        src / "storage" / "repository" / "runs.py",
        'def create_run(conn):\n    conn.execute("INSERT INTO runs (id) VALUES (1)")\n'
        'def get_run(conn):\n    conn.execute("SELECT * FROM runs")\n',
    )
    assert metrics.repository_write_tables(src=src) == {"create_run": {"runs"}}


def test_table_write_violations_use_owner_map(tmp_path: Path) -> None:
    metrics = _load_metrics()
    src = tmp_path / "src"
    _write(
        src / "storage" / "repository" / "runs.py",
        'def save_run(conn):\n    conn.execute("UPDATE runs SET x=1")\n',
    )
    _write(
        src / "conversation" / "a.py",
        "from devops_agent.storage import repository as repo\nrepo.save_run(None)\n",
    )
    config = {
        "tables": {"telemetry": ["runs"]},
        "table_write_exceptions": [{"source": "conversation", "table": "runs"}],
    }
    # 有例外时放行
    assert metrics.table_write_violations(config, src=src) == []
    # 去掉例外后必须报出真实写方，避免永久豁免
    config["table_write_exceptions"] = []
    violations = metrics.table_write_violations(config, src=src)
    assert len(violations) == 1 and "conversation 写 runs" in violations[0]
