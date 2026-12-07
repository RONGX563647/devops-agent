"""`scripts/check_python_standards.py` 的自检 —— 检查器自己也必须被验证。

没有测试的规范检查器等于没检查：它可能一条违规都报不出来（规则写错），
或者对正常代码误报（规则过宽）。这里用最小样例逐条钉住：

- 每条硬规则至少有一个**应该命中**的样例；
- 合规写法**不命中**（否则检查器会变成噪音源，久了没人看）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from check_python_standards import check_file  # noqa: E402


def _rules(tmp_path: Path, source: str) -> set[str]:
    path = tmp_path / "sample.py"
    path.write_text(source, encoding="utf-8")
    return {item.rule for item in check_file(path)}


def test_legacy_typing_is_reported(tmp_path: Path) -> None:
    assert "PY001" in _rules(tmp_path, "from typing import List\nx: List[int] = []\n")


def test_modern_typing_is_not_reported(tmp_path: Path) -> None:
    assert "PY001" not in _rules(tmp_path, "x: list[int] = []\n")


def test_bare_except_is_reported(tmp_path: Path) -> None:
    assert "PY002" in _rules(tmp_path, "try:\n    pass\nexcept:\n    pass\n")


def test_named_except_is_not_reported(tmp_path: Path) -> None:
    assert "PY002" not in _rules(tmp_path, "try:\n    pass\nexcept ValueError:\n    pass\n")


def test_mutable_parameter_default_is_reported(tmp_path: Path) -> None:
    assert "PY003" in _rules(tmp_path, "def f(items: list[str] = []):\n    return items\n")


def test_mutable_dataclass_default_is_reported(tmp_path: Path) -> None:
    source = (
        "from dataclasses import dataclass\n\n\n@dataclass\nclass Item:\n    tags: list[str] = []\n"
    )
    assert "PY004" in _rules(tmp_path, source)


def test_unchained_raise_in_except_is_reported(tmp_path: Path) -> None:
    source = (
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except ValueError as exc:\n"
        "        raise RuntimeError('boom')\n"
    )
    assert "PY005" in _rules(tmp_path, source)


def test_chained_raise_is_not_reported(tmp_path: Path) -> None:
    source = (
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except ValueError as exc:\n"
        "        raise RuntimeError('boom') from exc\n"
    )
    assert "PY005" not in _rules(tmp_path, source)


def test_asyncio_gather_is_reported(tmp_path: Path) -> None:
    source = "import asyncio\n\n\nasync def f():\n    await asyncio.gather(g())\n"
    assert "PY006" in _rules(tmp_path, source)


def test_gather_with_return_exceptions_is_not_reported(tmp_path: Path) -> None:
    """`return_exceptions=True` 是刻意的「收集全部失败」语义，TaskGroup 不支持。"""
    source = (
        "import asyncio\n\n\n"
        "async def f():\n"
        "    await asyncio.gather(g(), return_exceptions=True)\n"
    )
    assert "PY006" not in _rules(tmp_path, source)


def test_os_path_is_reported(tmp_path: Path) -> None:
    source = "import os\n\n\ndef f():\n    return os.path.join('a', 'b')\n"
    assert "PY007" in _rules(tmp_path, source)


def test_zip_without_strict_is_reported(tmp_path: Path) -> None:
    assert "PY008" in _rules(tmp_path, "def f(a, b):\n    return list(zip(a, b))\n")


def test_zip_with_strict_is_not_reported(tmp_path: Path) -> None:
    source = "def f(a, b):\n    return list(zip(a, b, strict=True))\n"
    assert "PY008" not in _rules(tmp_path, source)


def test_return_in_finally_is_reported(tmp_path: Path) -> None:
    source = "def f():\n    try:\n        pass\n    finally:\n        return 1\n"
    assert "PY009" in _rules(tmp_path, source)


def test_str_enum_is_reported(tmp_path: Path) -> None:
    source = "from enum import Enum\n\n\nclass S(str, Enum):\n    A = 'a'\n"
    assert "PY010" in _rules(tmp_path, source)


def test_dataclass_without_slots_is_reported(tmp_path: Path) -> None:
    source = (
        "from dataclasses import dataclass\n\n\n"
        "@dataclass(frozen=True)\n"
        "class Item:\n"
        "    name: str = ''\n"
    )
    assert "PY011" in _rules(tmp_path, source)


def test_frozen_slots_dataclass_is_not_reported(tmp_path: Path) -> None:
    source = (
        "from dataclasses import dataclass\n\n\n"
        "@dataclass(frozen=True, slots=True)\n"
        "class Item:\n"
        "    name: str = ''\n"
    )
    assert "PY011" not in _rules(tmp_path, source)


def test_missing_override_is_reported(tmp_path: Path) -> None:
    source = (
        "class Base:\n"
        "    def run(self) -> None:\n"
        "        pass\n\n\n"
        "class Child(Base):\n"
        "    def run(self) -> None:\n"
        "        pass\n"
    )
    assert "PY012" in _rules(tmp_path, source)


def test_override_decorator_is_not_reported(tmp_path: Path) -> None:
    source = (
        "from typing import override\n\n\n"
        "class Base:\n"
        "    def run(self) -> None:\n"
        "        pass\n\n\n"
        "class Child(Base):\n"
        "    @override\n"
        "    def run(self) -> None:\n"
        "        pass\n"
    )
    assert "PY012" not in _rules(tmp_path, source)


def test_unittest_is_reported(tmp_path: Path) -> None:
    assert "PY013" in _rules(tmp_path, "import unittest\n")


def test_type_ignore_override_is_reported(tmp_path: Path) -> None:
    source = "class Child:\n    def run(self) -> None:  # type: ignore[override]\n        pass\n"
    assert "PY016" in _rules(tmp_path, source)


def test_clean_module_reports_nothing(tmp_path: Path) -> None:
    source = (
        "from dataclasses import dataclass\n"
        "from pathlib import Path\n\n\n"
        "@dataclass(frozen=True, slots=True)\n"
        "class Item:\n"
        "    name: str = ''\n\n\n"
        "def where(root: Path) -> Path:\n"
        "    return root / 'a'\n"
    )
    assert _rules(tmp_path, source) == set()
