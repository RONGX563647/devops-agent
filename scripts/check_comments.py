from __future__ import annotations

import argparse
import ast
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "config" / "comment-baseline.json"
WEB = ROOT / "web"
WEB_SRC = WEB / "src"

PYTHON_SCOPES = ("src", "tests", "scripts")
WEB_SUFFIXES = (".ts", ".tsx")
ROUTE_DECORATORS = frozenset({"get", "post", "put", "delete", "patch", "websocket", "api_route"})
DIRECTIVE = re.compile(r"^(#!|#\s*(?:noqa|type:\s*ignore|pragma)\b)", re.IGNORECASE)
WEB_PROBE = ROOT / "scripts" / "web_comments.cjs"


def _docstring(node: ast.AST) -> ast.Expr | None:
    body = getattr(node, "body", None)
    if not body:
        return None
    first = body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        if isinstance(first.value.value, str):
            return first
    return None


def _is_route(node: ast.AST) -> bool:
    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return False
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute) and target.attr in ROUTE_DECORATORS:
            return True
    return False


def python_hits(path: Path) -> list[tuple[int, str]]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        doc = _docstring(node)
        if doc is None or _is_route(node):
            continue
        first_line = doc.value.value.strip().splitlines()[0][:60]
        found.append((doc.value.lineno, f"docstring: {first_line}"))
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT and not DIRECTIVE.match(token.string):
            found.append((token.start[0], token.string.strip()[:60]))
    return sorted(found)


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _in_scope(path: Path) -> bool:
    try:
        relative = path.relative_to(ROOT)
    except ValueError:
        return False
    return relative.parts[0] in PYTHON_SCOPES


def _python_files() -> list[Path]:
    found: list[Path] = []
    for scope in PYTHON_SCOPES:
        found.extend(
            path for path in sorted((ROOT / scope).rglob("*.py")) if "__pycache__" not in path.parts
        )
    return found


def _web_files() -> list[Path]:
    if not WEB_SRC.exists():
        return []
    return sorted(path for path in WEB_SRC.rglob("*") if path.suffix in WEB_SUFFIXES)


def _scan_python(paths: list[Path]) -> dict[str, int]:
    measured: dict[str, int] = {}
    for path in paths:
        found = python_hits(path)
        if found:
            measured[_relative(path)] = len(found)
    return measured


def web_hits(files: list[Path], *, required: bool) -> dict[str, list[tuple[int, str]]] | None:
    if not files:
        return {}
    node = shutil.which("node")
    if node is None or not (WEB / "node_modules" / "typescript" / "package.json").exists():
        if required:
            raise SystemExit("找不到 node 或 web/node_modules/typescript：先在 web/ 跑 npm ci")
        print("skip: web 注释扫描（缺 node 或 web/node_modules/typescript）", file=sys.stderr)
        return None
    manifest = tempfile.NamedTemporaryFile(
        "w", suffix=".txt", delete=False, encoding="utf-8", newline="\n"
    )
    try:
        with manifest:
            manifest.write("\n".join(str(path.resolve()) for path in files))
        proc = subprocess.run(
            [node, str(WEB_PROBE), manifest.name],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
    finally:
        Path(manifest.name).unlink(missing_ok=True)
    if proc.returncode != 0:
        raise SystemExit(
            f"web 注释扫描失败（node 退出码 {proc.returncode}）：{proc.stderr[-2000:]}"
        )
    payload = json.loads(proc.stdout or "{}")
    if payload.get("unavailable"):
        if required:
            raise SystemExit("web/node_modules/typescript 不可用：先在 web/ 跑 npm ci")
        print("skip: web 注释扫描（typescript 不可用）", file=sys.stderr)
        return None
    return {
        str(path): [(int(line), str(body)) for line, body in hits] for path, hits in payload.items()
    }


def _scan_web(paths: list[Path], *, required: bool) -> dict[str, int] | None:
    found = web_hits(paths, required=required)
    if found is None:
        return None
    return {_relative(Path(path)): len(hits) for path, hits in found.items()}


def _load() -> dict[str, dict[str, int]]:
    if not BASELINE.exists():
        return {"python": {}, "web": {}}
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    return {
        "python": {str(path): int(count) for path, count in (data.get("python") or {}).items()},
        "web": {str(path): int(count) for path, count in (data.get("web") or {}).items()},
    }


def _write(python_measured: dict[str, int], web_measured: dict[str, int]) -> None:
    payload = {
        "description": (
            "非契约注释存量（docstring + 行内注释；路由 docstring、导出 JSDoc 与机器指令不计）。"
            "只允许减少：新增文件必须零注释，存量文件按基线棘轮（SPEC-0028 / SPEC-0029 Phase E）。"
        ),
        "python": dict(sorted(python_measured.items())),
        "web": dict(sorted(web_measured.items())),
    }
    BASELINE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    written = f"python {len(python_measured)} 个 / web {len(web_measured)} 个"
    print(f"wrote {_relative(BASELINE)}（{written}）")


def _ratchet(
    label: str,
    measured: dict[str, int],
    allowed: dict[str, int],
    *,
    vanished: bool = True,
) -> list[str]:
    failures: list[str] = []
    for path, count in sorted(measured.items()):
        limit = allowed.get(path)
        if limit is None:
            failures.append(f"{label}: {path}: {count} 处注释（新文件必须零注释）")
        elif count > limit:
            failures.append(f"{label}: {path}: {count} 处注释，超过基线 {limit}（只允许减少）")
        elif count < limit:
            print(
                f"note: {label}: {path}: {count} 处注释，基线 {limit}，请下调基线",
                file=sys.stderr,
            )
    if vanished:
        for path in sorted(allowed):
            if path not in measured:
                print(
                    f"note: {label}: {path}: 已无注释（基线 {allowed[path]}），请从基线删除该行",
                    file=sys.stderr,
                )
    return failures


def _staged_files() -> list[Path]:
    proc = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        print("skip: comment gate（读不到暂存区）", file=sys.stderr)
        return []
    return [ROOT / name for name in proc.stdout.split("\0") if name]


def _under_web_src(path: Path) -> bool:
    try:
        path.relative_to(WEB_SRC)
    except ValueError:
        return False
    return True


def _staged(baseline: dict[str, dict[str, int]]) -> list[str]:
    staged = _staged_files()
    python_paths = [path for path in staged if path.suffix == ".py" and _in_scope(path)]
    web_paths = [path for path in staged if path.suffix in WEB_SUFFIXES and _under_web_src(path)]
    failures = _ratchet(
        "python",
        _scan_python(python_paths),
        baseline["python"],
        vanished=False,
    )
    web_measured = _scan_web(web_paths, required=False)
    if web_measured:
        failures += _ratchet("web", web_measured, baseline["web"], vanished=False)
    return failures


def _report(failures: list[str], summary: str) -> int:
    if failures:
        print("\n".join(f"error: {item}" for item in failures), file=sys.stderr)
        print(
            f"\n共 {len(failures)} 处超标；删注释后运行 --write-baseline 下调基线。",
            file=sys.stderr,
        )
        return 1
    print(f"comments: ok ({summary})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="非契约注释棘轮（SPEC-0028 / SPEC-0029）")
    parser.add_argument("--staged", action="store_true", help="只查已暂存的文件（pre-commit）")
    parser.add_argument("--write-baseline", action="store_true", help="用当前实测值覆盖基线")
    args = parser.parse_args()

    baseline = _load()
    if args.staged:
        return _report(_staged(baseline), "staged")

    python_measured = _scan_python(_python_files())
    if args.write_baseline:
        web_measured = _scan_web(_web_files(), required=False)
        _write(python_measured, baseline["web"] if web_measured is None else web_measured)
        return 0

    web_measured = _scan_web(_web_files(), required=True) or {}
    failures = _ratchet("python", python_measured, baseline["python"])
    failures += _ratchet("web", web_measured, baseline["web"])
    summary = f"python={sum(python_measured.values())}, web={sum(web_measured.values())}"
    return _report(failures, summary)


if __name__ == "__main__":
    raise SystemExit(main())
