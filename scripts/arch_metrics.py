"""架构度量的共享实现：AST 解析、模块图与内聚统计。

`check_architecture.py` 与 `check_cohesion.py` 都从这里取数，保证同一指标只有
一份算法。模块只读源码，不 import、不执行任何业务代码，因此可以在任意阶段运行。

口径固定（与 spec 第 2 节一致）：

- 顶级模块 = `src/devops_agent/<name>`（包或单文件模块），根模块不含 `__init__.py`；
- 深导入 = 跨顶级模块且路径深度 ≥3 的绝对 import（`from devops_agent.pkg.sub import x`）；
  组合根（`gateway` / `app`）需要挂载各模块适配器，不计入本身；
- 公共符号 = 文件顶层不以 `_` 开头的 def / class / 赋值目标；
- 碎片文件 = 物理行数 <60 的非 `__init__` `.py`（`__init__.py` 是包结构，另行看公共面）；
- 模块直接依赖数统计排除组合根（`gateway` / `app`），它们本就依赖全部模块。
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "devops_agent"

FRAGMENT_LINES = 60
# 组合根（`gateway` 迁移期 / `app` 最终形态）的职责就是装配全部模块，
# 直接依赖数不纳入 `max_module_deps`（否则永远无法满足 ≤8 的目标）。
COMPOSITION_ROOTS = frozenset({"gateway", "app"})
GENERIC_NAME_RE = re.compile(
    r"^(api|api_edit|view|views|schemas|deps|utils|base|common|helper)\.py$"
)
SQL_RE = re.compile(
    r"\b(?:create\s+table(?:\s+if\s+not\s+exists)?|insert\s+into|update|delete\s+from|"
    r"from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.IGNORECASE,
)
# 只认写语句：表归属门禁关心「谁改这张表」，读没有归属问题。
WRITE_SQL_RE = re.compile(
    r"\b(?:insert\s+into|update|delete\s+from)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.IGNORECASE,
)
FRAMEWORK_ROOT = "agentscope"
REPOSITORY_PACKAGE = "devops_agent.storage.repository"


@dataclass(frozen=True)
class ImportRef:
    """一条绝对 import 语句解析出的目标模块与导入符号。"""

    module: str
    lineno: int
    names: tuple[str, ...] = ()
    is_from: bool = False

    @property
    def parts(self) -> tuple[str, ...]:
        return tuple(self.module.split("."))


def py_files(src: Path = SRC) -> list[Path]:
    """返回全部源码文件，排除缓存目录，按路径排序保证输出稳定。"""
    return sorted(path for path in src.rglob("*.py") if "__pycache__" not in path.parts)


def parse(path: Path) -> ast.Module:
    """解析单个文件；语法错误直接上抛，架构门禁不应吞掉坏源码。"""
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def top_module(path: Path, src: Path = SRC) -> str:
    """文件所属的顶级模块名：包取目录名，根文件取去后缀的文件名。"""
    rel = path.relative_to(src)
    return rel.parts[0] if len(rel.parts) > 1 else rel.stem


def is_package(path: Path) -> bool:
    return len(path.relative_to(SRC).parts) > 1


def count_lines(path: Path) -> int:
    with path.open(encoding="utf-8", errors="ignore") as handle:
        return sum(1 for _ in handle)


def absolute_imports(tree: ast.Module) -> list[ImportRef]:
    """收集全部绝对 import（含函数体内），相对 import 不跨顶级模块，忽略。"""
    refs: list[ImportRef] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("devops_agent."):
                    refs.append(ImportRef(alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                continue
            if node.module.startswith("devops_agent."):
                names = tuple(alias.name for alias in node.names)
                refs.append(ImportRef(node.module, node.lineno, names, True))
    return refs


def collect_imports() -> list[tuple[str, ImportRef]]:
    """返回（源顶级模块, import）明细，供模块规则与公共面校验使用。"""
    result: list[tuple[str, ImportRef]] = []
    for path in py_files():
        source = top_module(path)
        result.extend((source, ref) for ref in absolute_imports(parse(path)))
    return result


def public_api(package: Path) -> set[str] | None:
    """读取包 `__init__.py` 的字面量 `__all__`；未声明返回 None。"""
    init = package / "__init__.py"
    if not init.exists():
        return None
    for node in parse(init).body:
        if isinstance(node, ast.Assign):
            if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                continue
            if isinstance(node.value, (ast.List, ast.Tuple)):
                return {
                    element.value
                    for element in node.value.elts
                    if isinstance(element, ast.Constant) and isinstance(element.value, str)
                }
    return None


def public_symbols(tree: ast.Module) -> list[str]:
    """文件顶层的公开符号：def / class / 简单赋值目标，跳过 `__all__` 与私有名。"""
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not node.name.startswith("_"):
                names.append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    names.append(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if not node.target.id.startswith("_"):
                names.append(node.target.id)
    return names


def import_edges(tree: ast.Module) -> set[str]:
    """单文件依赖面的去重键：内部按 `devops_agent.<pkg>`，外部按顶层包名。"""
    edges: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                edges.add(_edge_key(alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                edges.add("<relative>")
            elif node.module:
                edges.add(_edge_key(node.module))
    return edges


def _edge_key(module: str) -> str:
    if module.startswith("devops_agent."):
        return ".".join(module.split(".")[:2])
    return module.split(".")[0]


def has_all(tree: ast.Module) -> bool:
    """`__init__.py` 是否声明了 `__all__`（公共面的唯一凭证）。"""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                return True
    return False


def sql_tables(tree: ast.Module) -> set[str]:
    """从字符串常量里提取 SQL 表名，用于表归属校验的启发式扫描。"""
    tables: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for match in SQL_RE.finditer(node.value):
                tables.add(match.group(1).lower())
    return tables


def _tarjan(nodes: list[str], edges: dict[str, set[str]]) -> list[list[str]]:
    """迭代版 Tarjan，返回所有强连通分量；避免深目录触发递归上限。"""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    counter = 0

    for start in nodes:
        if start in index:
            continue
        work: list[tuple[str, iter[str]]] = [(start, iter(sorted(edges.get(start, ()))))]
        index[start] = low[start] = counter
        counter += 1
        stack.append(start)
        on_stack.add(start)
        while work:
            node, children = work[-1]
            advanced = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter
                    counter += 1
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(edges.get(child, ())))))
                    advanced = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                result.append(sorted(component))
    return result


def _agentscope_refs(tree: ast.Module) -> list[tuple[str, tuple[str, ...]]]:
    """收集一个文件里对 `agentscope` 的绝对 import（模块名, 导入符号）。"""
    refs: list[tuple[str, tuple[str, ...]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == FRAMEWORK_ROOT or alias.name.startswith(FRAMEWORK_ROOT + "."):
                    refs.append((alias.name, ()))
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                continue
            if node.module == FRAMEWORK_ROOT or node.module.startswith(FRAMEWORK_ROOT + "."):
                refs.append((node.module, tuple(alias.name for alias in node.names)))
    return refs


def framework_surface(src: Path = SRC) -> dict[str, int]:
    """框架表面：多少文件、多少 import 点、多少私有路径。

    私有判定是「模块路径含 `._`」或「导入符号以下划线开头」；后者能抓到
    `from agentscope.tool import _backend` 这种把私有类从公开包名里再导出的写法。
    """
    files = 0
    sites = 0
    private = 0
    for path in py_files(src):
        refs = _agentscope_refs(parse(path))
        if not refs:
            continue
        files += 1
        sites += len(refs)
        private += sum(
            1
            for module, names in refs
            if "._" in module or any(name.startswith("_") for name in names)
        )
    return {
        "framework_files": files,
        "framework_import_sites": sites,
        "framework_private_refs": private,
    }


def repository_import_files(src: Path = SRC) -> dict[str, int]:
    """按顶级模块统计「有多少文件直接 import storage.repository」。

    这是 Store 收口的棘轮：每个模块最多一个持久化入口文件。数字下降只能
    靠把散落的 repo 调用的收进 `store.py` / `SessionStore` 这类门面。
    """
    per_module: dict[str, int] = {}
    for path in py_files(src):
        hit = False
        for ref in absolute_imports(parse(path)):
            if ref.module == REPOSITORY_PACKAGE or ref.module.startswith(REPOSITORY_PACKAGE + "."):
                hit = True
            elif ref.module == "devops_agent.storage" and "repository" in ref.names:
                hit = True
        if hit:
            module = top_module(path, src)
            per_module[module] = per_module.get(module, 0) + 1
    return per_module


def repository_write_tables(src: Path = SRC) -> dict[str, set[str]]:
    """从 `storage/repository/*.py` 的函数体里解析「函数名 → 写入的表」。"""
    package = src / "storage" / "repository"
    result: dict[str, set[str]] = {}
    if not package.exists():
        return result
    for path in sorted(package.glob("*.py")):
        tree = parse(path)
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            tables: set[str] = set()
            for child in ast.walk(node):
                if isinstance(child, ast.Constant) and isinstance(child.value, str):
                    tables.update(
                        match.group(1).lower() for match in WRITE_SQL_RE.finditer(child.value)
                    )
            if tables:
                result.setdefault(node.name, set()).update(tables)
    return result


def _table_write_pairs(config: dict, src: Path = SRC) -> list[tuple[str, str, str, str, str, int]]:
    """实际发生的跨模块写表：(源模块, 表, 归属模块, 函数, 文件, 行号)。"""
    owners: dict[str, str] = {}
    for module, tables in config.get("tables", {}).items():
        for table in tables:
            owners[str(table).lower()] = module
    writes = repository_write_tables(src)
    pairs: set[tuple[str, str, str, str, str, int]] = set()
    for path in py_files(src):
        source = top_module(path, src)
        if source == "storage":
            # 仓储自身是表的实现方，不是业务写方。
            continue
        for node in ast.walk(parse(path)):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            base = node.func.value
            if not (isinstance(base, ast.Name) and base.id in ("repo", "repository")):
                continue
            fn = node.func.attr
            for table in sorted(writes.get(fn, ())):
                owner = owners.get(table)
                if owner is None or owner == source:
                    continue
                pairs.add(
                    (
                        source,
                        table,
                        owner,
                        fn,
                        path.relative_to(src.parent).as_posix(),
                        node.lineno,
                    )
                )
    return sorted(pairs)


def table_write_violations(config: dict, src: Path = SRC) -> list[str]:
    """跨模块写表且未登记例外的调用；例外必须写原因。"""
    exceptions = {
        (str(item.get("source", "")), str(item.get("table", "")).lower())
        for item in config.get("table_write_exceptions", [])
    }
    return [
        f"{path}:{line} {source} 写 {table}（归属 {owner}，函数 {fn}）"
        for source, table, owner, fn, path, line in _table_write_pairs(config, src)
        if (source, table) not in exceptions
    ]


def stale_table_exceptions(config: dict, src: Path = SRC) -> list[str]:
    """已经不再命中的例外：必须删掉，否则例外清单会永久漂移。"""
    exceptions = {
        (str(item.get("source", "")), str(item.get("table", "")).lower())
        for item in config.get("table_write_exceptions", [])
    }
    used = {(source, table) for source, table, *_ in _table_write_pairs(config, src)}
    return sorted(
        f"{source} -> {table}（例外已失效，请删除）" for source, table in exceptions - used
    )


def subpackage_fanout(spec: dict[str, object], src: Path = SRC) -> dict[str, int]:
    """按子包统计「依赖了多少个其他顶级模块」。

    模块级 `max_module_deps` 会把 adapters 的合法组合算到 `conversation` 头上；
    这里按层度量：application 应只依赖端口与共享内核，runtime/http 单独看。
    """
    result: dict[str, int] = {}
    for rel in spec:
        base = src / rel
        own = rel.split("/")[0]
        targets: set[str] = set()
        if base.exists():
            for path in base.rglob("*.py"):
                if "__pycache__" in path.parts:
                    continue
                for ref in absolute_imports(parse(path)):
                    parts = ref.parts
                    if len(parts) >= 2 and parts[1] != own:
                        targets.add(parts[1])
        result[rel] = len(targets)
    return result


def measure_architecture(
    apirouter_globs: tuple[str, ...] = (
        "/adapters/",
        "/conversation/http/",
        "/gateway/routes/",
    ),
    config: dict | None = None,
) -> dict:
    """计算 spec 第 2 节的模块级指标。"""
    files = py_files()
    package_dirs = sorted({path.parent for path in files if is_package(path)})
    packages = {path.name for path in package_dirs if path.parent == SRC}
    root_modules = sorted(path.stem for path in SRC.glob("*.py") if path.name != "__init__.py")

    edges: dict[str, set[str]] = defaultdict(set)
    deep_imports = 0
    deep_pairs: set[tuple[str, str]] = set()
    apirouter_total = 0
    apirouter_outside = 0
    total_lines = 0
    fragment_files = 0
    fragment_non_init = 0
    generic_names = 0
    over_soft = 0
    over_hard = 0
    soft = 800
    hard = 1200
    packages_with_all = 0

    for path in files:
        tree = parse(path)
        source = top_module(path)
        total_lines += count_lines(path)
        for ref in absolute_imports(tree):
            parts = ref.parts
            if len(parts) < 2:
                continue
            target = parts[1]
            if target == source:
                continue
            edges[source].add(target)
            if len(parts) >= 3 and source not in COMPOSITION_ROOTS:
                deep_imports += 1
                deep_pairs.add((source, target))
        if path.name == "__init__.py" and path.parent.parent == SRC and has_all(tree):
            packages_with_all += 1
        apirouter_total += _apirouter_calls(tree)
        posix = path.as_posix()
        if _apirouter_calls(tree) and not any(part in posix for part in apirouter_globs):
            apirouter_outside += 1
        lines = count_lines(path)
        # `__init__.py` / `__main__.py` 是包结构与进程入口，不是可合并的碎片。
        if path.name not in ("__init__.py", "__main__.py"):
            if lines < FRAGMENT_LINES:
                fragment_files += 1
                fragment_non_init += 1
            if GENERIC_NAME_RE.match(path.name):
                generic_names += 1
        if lines > soft:
            over_soft += 1
        if lines > hard:
            over_hard += 1

    nodes = sorted(packages | set(root_modules))
    components = _tarjan(nodes, edges)
    cycles = [component for component in components if len(component) > 1]
    max_deps = max(
        (len(targets) for source, targets in edges.items() if source not in COMPOSITION_ROOTS),
        default=0,
    )

    metrics: dict[str, object] = {
        "files": len(files),
        "lines": total_lines,
        "packages": len(packages),
        "root_modules": len(root_modules),
        "packages_with_all": packages_with_all,
        "module_scc_count_gt1": len(cycles),
        "module_scc_max_size": max((len(component) for component in cycles), default=0),
        "module_scc_members": [member for component in cycles for member in component],
        "deep_imports": deep_imports,
        "deep_import_pairs": len(deep_pairs),
        "apirouter_occurrences": apirouter_total,
        "apirouters_outside_adapters": apirouter_outside,
        "max_module_deps": max_deps,
        "fragment_files": fragment_files,
        "fragment_non_init": fragment_non_init,
        "generic_names": generic_names,
        "files_over_soft": over_soft,
        "files_over_hard": over_hard,
    }
    metrics.update(framework_surface())
    repository_files = repository_import_files()
    # 拥有持久化适配器的模块（storage / telemetry）本身就是 Store，
    # 不纳入「一个模块一个入口」的棘轮，否则指标只会惩罚适配器层。
    for module in (config or {}).get("repository_import_exempt", []):
        repository_files.pop(str(module), None)
    metrics["max_repository_files"] = max(repository_files.values(), default=0)
    if config:
        for rel, value in subpackage_fanout(config.get("subpackage_fanout", {})).items():
            metrics["fanout_" + rel.replace("/", "_").replace("-", "_")] = value
    return metrics


def measure_cohesion(soft: int = 800, hard: int = 1200) -> dict:
    """计算单文件内聚指标，并返回明细供报告使用。"""
    per_file: list[dict] = []
    for path in py_files():
        tree = parse(path)
        lines = count_lines(path)
        per_file.append(
            {
                "path": path.relative_to(ROOT).as_posix(),
                "lines": lines,
                "public_symbols": len(public_symbols(tree)),
                "import_edges": len(import_edges(tree)),
                "generic": bool(GENERIC_NAME_RE.match(path.name)),
                "fragment": lines < FRAGMENT_LINES
                and path.name not in ("__init__.py", "__main__.py"),
                "forwarder": lines < FRAGMENT_LINES and _is_forwarder(tree),
            }
        )
    return {
        "max_public_symbols_per_file": max(
            (item["public_symbols"] for item in per_file), default=0
        ),
        "max_import_edges_per_file": max((item["import_edges"] for item in per_file), default=0),
        "files_over_soft": sum(1 for item in per_file if item["lines"] > soft),
        "files_over_hard": sum(1 for item in per_file if item["lines"] > hard),
        "fragment_non_init": sum(1 for item in per_file if item["fragment"]),
        "generic_names": sum(1 for item in per_file if item["generic"]),
        "files": per_file,
    }


def _apirouter_calls(tree: ast.Module) -> int:
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name == "APIRouter":
                count += 1
    return count


def _is_forwarder(tree: ast.Module) -> bool:
    """只有 import / `__all__` / 空 docstring 的文件视为纯转发，建议合并。"""
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                continue
        if isinstance(node, ast.Pass):
            continue
        return False
    return True
