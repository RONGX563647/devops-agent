"""Python 规范检测 —— 把 `skills/.seed/python-architect` 的规则落成可执行检查。

这个 skill 是一份**给人（和智能体）读的规范**，里面大部分规则是判断题
（"DTO 该不该 frozen"、"这个依赖该不该注入"），没法自动判定。但有一批规则是
**机械可判定**的：写了就一定不合规。把它们做成检查，规范才不只是口号。

检测范围：`src/devops_agent/**`（业务源码）。`tests/` 不查 —— skill 自己也说
测试目录要放宽（ANN/D/S101/PLR2004/SLF001），对测试套用业务规范只会刷噪音。

版本前提：本仓库 CI 跑 **Python 3.11**，而 skill 面向 **3.14**。因此
3.14 独有的写法（PEP 649 延迟注解、PEP 758 无括号 except）只作为**信息**提示，
不判违规；3.11 起可用的（`StrEnum` / `TaskGroup` / `X | None`）才是硬规则。

用法：

    python scripts/check_python_standards.py            # 报告（退出码 0）
    python scripts/check_python_standards.py --strict   # 有 error 级违规即退出码 1
    python scripts/check_python_standards.py --rule PY007 --json
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SKILL = "skills/.seed/python-architect/SKILL.md"

#: 旧式 typing 的名字：出现即违规（skill §1「Never the legacy typing.List」）。
LEGACY_TYPING = frozenset({"List", "Dict", "Tuple", "Set", "FrozenSet", "Type", "Optional"})

#: 3.14 才有的能力：只提示、不判违规（本仓库 CI 跑 3.11）。
PY314_ONLY = "3.14 专属"


@dataclass(frozen=True, slots=True)
class Finding:
    """一条违规：规则号 / 级别 / 位置 / 说明。"""

    rule: str
    level: str
    path: str
    line: int
    message: str


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


class Visitor(ast.NodeVisitor):
    """单文件检查器：一次遍历收集所有规则的命中点。"""

    def __init__(self, path: Path, tree: ast.Module) -> None:
        self.path = path
        self.tree = tree
        self.findings: list[Finding] = []
        self._classes: dict[str, ast.ClassDef] = {}
        self._class_stack: list[str] = []
        # 记录每个方法定义，用于判定「覆盖了父类方法」
        self._methods: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []

    # ------------------------------------------------------------- 工具

    def _add(self, rule: str, level: str, node: ast.AST, message: str) -> None:
        self.findings.append(
            Finding(rule, level, _rel(self.path), getattr(node, "lineno", 0), message)
        )

    # ------------------------------------------------------- 导入与注解

    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
        for alias in node.names:
            if alias.name == "unittest":
                self._add("PY013", "error", node, "不要用 unittest：统一用 pytest")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        if node.module == "typing":
            for alias in node.names:
                if alias.name in LEGACY_TYPING:
                    self._add(
                        "PY001",
                        "error",
                        node,
                        f"旧式 typing.{alias.name}：改用内置泛型（list[str] / X | None）",
                    )
        if node.module == "unittest":
            self._add("PY013", "error", node, "不要用 unittest：统一用 pytest")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:  # noqa: N802
        if isinstance(node.value, ast.Name) and node.value.id == "typing":
            if node.attr in LEGACY_TYPING:
                self._add(
                    "PY001",
                    "error",
                    node,
                    f"旧式 typing.{node.attr}：改用内置泛型（list[str] / X | None）",
                )
        self.generic_visit(node)

    # ------------------------------------------------------------ 异常

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:  # noqa: N802
        if node.type is None:
            self._add("PY002", "error", node, "裸 except：必须指定异常类型")
        # except 块里的 raise 是否链式（没有 from 就没有 __cause__）
        for child in ast.walk(node):
            if isinstance(child, ast.Raise) and child.exc is not None and child.cause is None:
                # 重新 raise 同一异常（bare raise）不算
                self._add(
                    "PY005",
                    "error",
                    child,
                    "except 块里的 raise 没有 `from err`：异常链断，排障时看不到根因",
                )
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:  # noqa: N802
        for handler in node.handlers:
            for child in ast.walk(handler):
                if isinstance(child, ast.Raise) and child.exc is not None and child.cause is None:
                    self._add(
                        "PY005",
                        "error",
                        child,
                        "except 块里的 raise 没有 `from err`：异常链断，排障时看不到根因",
                    )
        for final in node.finalbody:
            for child in ast.walk(final):
                if isinstance(child, (ast.Return, ast.Break, ast.Continue)):
                    self._add(
                        "PY009",
                        "error",
                        child,
                        "finally 里有 return/break/continue：会吞掉异常"
                        "（PEP 765 起是 SyntaxWarning）",
                    )
        self.generic_visit(node)

    # ------------------------------------------------------------ 默认值

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        self._check_defaults(node)
        self._methods.append((self._class_stack[-1] if self._class_stack else "", node))
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        self._check_defaults(node)
        self._methods.append((self._class_stack[-1] if self._class_stack else "", node))
        self.generic_visit(node)

    def _check_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = node.args
        # strict=False：位置参数的默认值只对应尾部一段，长度不等是正常的
        pairs = list(
            zip(args.args[len(args.args) - len(args.defaults) :], args.defaults, strict=False)
        )
        pairs += list(zip(args.kwonlyargs, args.kw_defaults, strict=False))
        for arg, default in pairs:
            if default is None:
                continue
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self._add(
                    "PY003",
                    "error",
                    node,
                    f"参数 {arg.arg} 的默认值是可变字面量：每次调用共享同一个对象",
                )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
        self._classes[node.name] = node
        self._class_stack.append(node.name)
        try:
            self._check_enum(node)
            self._check_dataclass(node)
            self.generic_visit(node)
        finally:
            self._class_stack.pop()

    def _check_enum(self, node: ast.ClassDef) -> None:
        """`class X(str, Enum)` → 3.11 起直接用 `StrEnum`（skill §1）。"""
        bases = {b.id for b in node.bases if isinstance(b, ast.Name)}
        if "Enum" in bases and {"str", "int"} & bases:
            self._add(
                "PY010",
                "info",
                node,
                "继承 str/int 的 Enum：3.11+ 用 StrEnum/IntEnum 更直接",
            )

    def _check_dataclass(self, node: ast.ClassDef) -> None:
        """dataclass 的 DTO：建议 slots + frozen（skill §3）。"""
        kwargs: dict[str, ast.expr] = {}
        is_dataclass = False
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call):
                func = dec.func
                name = getattr(func, "id", None) or getattr(func, "attr", None)
                if name == "dataclass":
                    is_dataclass = True
                    kwargs = {kw.arg: kw.value for kw in dec.keywords if kw.arg}
            elif isinstance(dec, ast.Name) and dec.id == "dataclass":
                is_dataclass = True
        if not is_dataclass:
            return
        if "frozen" not in kwargs:
            self._add(
                "PY011",
                "info",
                node,
                "dataclass 未 frozen：值对象建议 @dataclass(slots=True, frozen=True)",
            )
        if "slots" not in kwargs:
            self._add(
                "PY011",
                "info",
                node,
                "dataclass 未 slots：高频实例建议加 slots=True",
            )
        # 裸的可变字段默认值
        for item in node.body:
            if not isinstance(item, ast.AnnAssign) or item.value is None:
                continue
            if isinstance(item.value, (ast.List, ast.Dict, ast.Set)):
                self._add(
                    "PY004",
                    "error",
                    item,
                    f"字段 {item.target.id if isinstance(item.target, ast.Name) else '?'}"
                    " 的默认值是可变字面量：改用 field(default_factory=...)",
                )

    # ------------------------------------------------------------ 并发

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        name = _dotted(node.func)
        if name == "asyncio.gather" and not _has_return_exceptions(node):
            # `return_exceptions=True` 是**刻意**的「收集全部失败」语义：
            # TaskGroup 故意不支持它（永远抛 ExceptionGroup），所以那两处不该报。
            # 不带它的 gather 才是 skill 说的反模式：首个异常抛出后，
            # 其余任务既不被取消也不被等待 —— 协程泄漏。
            self._add(
                "PY006",
                "warning",
                node,
                "asyncio.gather：并发协程优先用 asyncio.TaskGroup"
                "（异常聚合与取消更正确；这里首个异常抛出后其余任务不会被取消）",
            )
        if name in ("asyncio.ensure_future",):
            self._add(
                "PY006",
                "warning",
                node,
                f"{name}：交给 asyncio.create_task 管理生命周期，别丢引用",
            )
        if name == "zip":
            if not any(kw.arg == "strict" for kw in node.keywords):
                self._add(
                    "PY008",
                    "warning",
                    node,
                    "zip() 缺 strict=：长度不等时会被静默截断",
                )
        if name.startswith("os.path."):
            self._add(
                "PY007",
                "warning",
                node,
                f"{name}：路径一律用 pathlib.Path",
            )
        self.generic_visit(node)

    # ------------------------------------------------------ 覆盖与 override

    def check_overrides(self) -> None:
        """子类覆写了父类方法却没有 @override（skill §1）。"""
        for cls_name, method in self._methods:
            if not cls_name:
                continue
            node = self._classes.get(cls_name)
            if node is None:
                continue
            bases = [b.id for b in node.bases if isinstance(b, ast.Name)]
            if not any(base in self._classes for base in bases):
                continue
            if _has_override_decorator(method):
                continue
            for base in bases:
                parent = self._classes.get(base)
                if parent is None:
                    continue
                if any(
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name == method.name
                    for item in parent.body
                ):
                    self._add(
                        "PY012",
                        "warning",
                        method,
                        f"{cls_name}.{method.name} 覆盖了 {base} 的同名方法但没有 @override",
                    )
                    break


def _has_override_decorator(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        if getattr(dec, "id", "") == "override":
            return True
        if isinstance(dec, ast.Call) and getattr(dec.func, "id", "") == "override":
            return True
    return False


def _has_return_exceptions(node: ast.Call) -> bool:
    """`asyncio.gather(..., return_exceptions=True)`：刻意的「收集全部失败」语义。"""
    return any(kw.arg == "return_exceptions" for kw in node.keywords)


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def check_override_comments(path: Path) -> list[Finding]:
    """`# type: ignore[override]` 说明该方法确实覆盖了父类，但没用 `@override`。

    skill §1 要求用 `typing.override`（3.12+）。本仓库 CI 跑 3.11，
    `typing.override` 还不可用，所以这条只作**提示**：升级到 3.12+ 后可以替换。
    """
    findings: list[Finding] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if "type: ignore[override]" in line:
            findings.append(
                Finding(
                    "PY016",
                    "info",
                    _rel(path),
                    number,
                    "用 type: ignore[override] 压制 mypy：3.12+ 可改用 @override 装饰器",
                )
            )
    return findings


def check_file(path: Path) -> list[Finding]:
    """检查单个文件；语法错误直接报出来（不是规则违规）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        return [Finding("PY000", "error", _rel(path), exc.lineno or 0, f"语法错误：{exc.msg}")]
    visitor = Visitor(path, tree)
    visitor.visit(tree)
    visitor.check_overrides()
    return visitor.findings + check_override_comments(path)


def collect(paths: list[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for path in paths:
        findings.extend(check_file(path))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按 python-architect 规范检查业务源码")
    parser.add_argument("--strict", action="store_true", help="有 error 级违规即退出码 1")
    parser.add_argument("--rule", action="append", default=[], help="只看某几条规则（可重复）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--level", default="", help="只看该级别及更严重的（error/warning/info）")
    args = parser.parse_args(argv)

    files = sorted(SRC.rglob("*.py"))
    files = [path for path in files if "__pycache__" not in path.parts]
    findings = collect(files)
    if args.rule:
        wanted = set(args.rule)
        findings = [item for item in findings if item.rule in wanted]
    order = {"error": 0, "warning": 1, "info": 2}
    if args.level:
        limit = order.get(args.level, 2)
        findings = [item for item in findings if order[item.level] <= limit]

    errors = sum(1 for item in findings if item.level == "error")
    warnings = sum(1 for item in findings if item.level == "warning")
    infos = sum(1 for item in findings if item.level == "info")

    if args.json:
        print(
            json.dumps(
                {
                    "skill": SKILL,
                    "files": len(files),
                    "errors": errors,
                    "warnings": warnings,
                    "infos": infos,
                    "findings": [
                        {
                            "rule": item.rule,
                            "level": item.level,
                            "path": item.path,
                            "line": item.line,
                            "message": item.message,
                        }
                        for item in findings
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"python 规范检测（依据 {SKILL}）")
        print(f"扫描 {len(files)} 个文件：错误 {errors}、警告 {warnings}、提示 {infos}")
        by_rule: dict[str, list[Finding]] = {}
        for item in findings:
            by_rule.setdefault(item.rule, []).append(item)
        for rule in sorted(by_rule):
            items = by_rule[rule]
            level = items[0].level
            print(f"\n[{rule}] {level} × {len(items)}")
            for item in items[:12]:
                print(f"  {item.path}:{item.line} {item.message}")
            if len(items) > 12:
                print(f"  …另有 {len(items) - 12} 处")

    if args.strict and errors:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
