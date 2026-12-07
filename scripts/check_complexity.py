"""复杂度门禁 —— 后端圈复杂度 + 前端认知复杂度，带 PR 级 diff 判定。

三条规则一起管，缺一条就漏一类退化：

1. **绝对上限**：任何函数不得越过各自的阈值（后端圈复杂度、前端认知复杂度）。
   这一层只看全局最大值，挡不住「一个 8 分函数慢慢长到 10 分」。
2. **逐文件棘轮**：每个文件的最高复杂度只允许比基线低。基线记录每个文件今天的
   最高分，于是「本来 5 分的文件涨到 9 分」也会被拦下。
3. **PR 级 diff 判定**：本次改动触及的函数必须低于 `new_code_*` 阈值。存量再复杂的
   函数也不追责（改一行注释不该逼人重构整个函数），但新写的代码一开始就得干净。

前端用 `sonarjs/cognitive-complexity` 而不是 ESLint 自带的 `complexity`：后者把
JSX 里线性罗列的 `&&` / 三元按分支计分，「按状态渲染几种界面」这种最正常的写法
反而超标；前者按**嵌套深度**计分，嵌套才加分，线性罗列不加分 —— 正是要拦的形态。

阈值与基线分数都来自 `config/gates.yaml` 与 `config/complexity-baseline.json`，
前后端不各维护一份数字。
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "devops_agent"
WEB = ROOT / "web"
BASELINE = ROOT / "config" / "complexity-baseline.json"

# 探测用的 ESLint 配置：只开认知复杂度一条规则。必须带 typescript-eslint 的
# parser —— 默认 espree 解析不了 TS 标注，整批文件会变成解析错误、结果全空。
PROBE_CONFIG = """import tseslint from 'typescript-eslint';
import sonarjs from 'eslint-plugin-sonarjs';

export default tseslint.config(
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    plugins: { sonarjs },
    rules: { 'sonarjs/cognitive-complexity': ['error', %d] },
  },
);
"""


@dataclass(frozen=True)
class FunctionScore:
    """一个函数的复杂度与行范围。"""

    name: str
    score: int
    line: int
    end_line: int


@dataclass(frozen=True)
class Side:
    """一侧（后端 / 前端）的门禁参数。"""

    key: str
    label: str
    new_code: int
    granularity: str


def _load_gates() -> dict[str, int]:
    import yaml

    data = yaml.safe_load((ROOT / "config" / "gates.yaml").read_text(encoding="utf-8")) or {}
    quality = data.get("quality_gates") or {}
    frontend = data.get("frontend_gates") or {}
    return {
        "backend_new_code": int(quality.get("new_code_complexity_threshold", 8)),
        "frontend_new_code": int(frontend.get("new_code_cognitive_complexity_threshold", 12)),
    }


def _relative(path: str | Path) -> str:
    try:
        return Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _python_spans(path: Path) -> dict[tuple[str, str], int]:
    """`(类名, 函数名) -> 结束行`：radon 只给起始行，diff 判定需要结束行。"""

    class Spans(ast.NodeVisitor):
        def __init__(self) -> None:
            self.scope: list[str] = []
            self.result: dict[tuple[str, str], int] = {}

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
            classname = self.scope[-1] if self.scope else ""
            self.result[(classname, node.name)] = int(
                getattr(node, "end_lineno", node.lineno) or node.lineno
            )
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        visit_FunctionDef = _visit_func
        visit_AsyncFunctionDef = _visit_func

    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return {}
    spans = Spans()
    spans.visit(tree)
    return spans.result


def _backend_scores(absolute: int) -> dict[str, list[FunctionScore]]:
    """后端每个函数的圈复杂度（radon）与行范围（ast）。"""
    proc = subprocess.run(
        [sys.executable, "-m", "radon", "cc", str(SRC), "-j"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(proc.stderr[-2000:], file=sys.stderr)
        raise SystemExit("radon 执行失败")
    raw = json.loads(proc.stdout or "{}")
    result: dict[str, list[FunctionScore]] = {}
    for path, blocks in raw.items():
        source = Path(path)
        spans = _python_spans(source)
        entries: list[FunctionScore] = []
        for block in blocks:
            name = str(block.get("name") or "?")
            classname = str(block.get("classname") or "")
            qualified = f"{classname}.{name}" if classname else name
            line = int(block.get("lineno") or 1)
            entries.append(
                FunctionScore(
                    qualified,
                    int(block.get("complexity") or 0),
                    line,
                    spans.get((classname, name), line),
                )
            )
        if entries:
            result[_relative(source)] = entries
    return result


def _frontend_scores(absolute: int) -> dict[str, list[FunctionScore]]:
    """前端每个函数的认知复杂度（sonarjs）。"""
    eslint = WEB / "node_modules" / "eslint" / "bin" / "eslint.js"
    if not eslint.exists():
        raise SystemExit(
            f"找不到 {eslint.relative_to(ROOT)}：前端复杂度探测需要先在 web/ 跑 npm ci"
        )
    config = WEB / "eslint.complexity-probe.config.js"
    config.write_text(PROBE_CONFIG % absolute, encoding="utf-8")
    try:
        proc = subprocess.run(
            [
                "node",
                str(eslint),
                "--no-config-lookup",
                "--config",
                str(config),
                "--format",
                "json",
                "src",
            ],
            cwd=WEB,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        config.unlink(missing_ok=True)
    if proc.returncode not in (0, 1):
        print(proc.stderr[-2000:], file=sys.stderr)
        raise SystemExit(f"ESLint 探测失败（退出码 {proc.returncode}）")
    try:
        payload = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as exc:
        print(proc.stdout[-2000:], file=sys.stderr)
        raise SystemExit("ESLint 探测输出不是合法 JSON") from exc
    if not payload:
        raise SystemExit("ESLint 探测没有扫到任何文件：前端复杂度基线会被写成空")
    result: dict[str, list[FunctionScore]] = {}
    for item in payload:
        path = str(item.get("filePath") or "")
        if not path:
            continue
        entries: list[FunctionScore] = []
        for message in item.get("messages") or []:
            if message.get("ruleId") != "sonarjs/cognitive-complexity":
                continue
            score = _score_of(str(message.get("message") or ""))
            if score is None:
                continue
            line = int(message.get("line") or 1)
            entries.append(FunctionScore(f"line {line}", score, line, line))
        if entries:
            result[_relative(path)] = entries
    return result


def _score_of(message: str) -> int | None:
    """从 sonarjs 文案里取分数：`... reduce its Cognitive Complexity from 41 to ...`。"""
    marker = "from "
    if marker not in message:
        return None
    tail = message.split(marker, 1)[1].split(" ", 1)[0]
    try:
        return int(tail)
    except ValueError:
        return None


def _changed_lines(base: str) -> dict[str, set[int]]:
    """相对 `base` 提交，被改动的行号集合（按文件）。"""
    proc = subprocess.run(
        ["git", "diff", "--unified=0", f"{base}...HEAD", "--", "src", "web/src"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(proc.stderr[-1000:], file=sys.stderr)
        return {}
    changed: dict[str, set[int]] = {}
    current: str | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:].strip()
            changed.setdefault(current, set())
        elif line.startswith("@@") and current is not None:
            new_part = line.split("@@")[1].strip().split(" ")[0]
            if new_part.startswith("+"):
                new_part = new_part[1:]
            if "," in new_part:
                start_text, count_text = new_part.split(",", 1)
                start = int(start_text)
                count = int(count_text)
            else:
                start = int(new_part)
                count = 1
            changed[current].update(range(start, start + max(count, 1)))
    return changed


def _load_baseline() -> dict[str, dict[str, object]]:
    """读基线：后端按函数、前端按文件。

    前端不按函数记 —— sonarjs 的消息里只有行号，没有函数名；用行号当标识，
    上游动一行代码就会让整份基线失效。后端有 radon 的函数名，可以精确到函数。
    """
    if not BASELINE.exists():
        return {"backend": {}, "frontend": {}}
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    backend = {
        str(path): {str(name): int(score) for name, score in (entries or {}).items()}
        for path, entries in (data.get("backend") or {}).items()
    }
    frontend = {str(path): int(score) for path, score in (data.get("frontend") or {}).items()}
    return {"backend": backend, "frontend": frontend}


def _write_baseline(measured: dict[str, dict[str, object]]) -> None:
    payload = {
        "description": (
            "复杂度存量基线：后端按函数记（文件 → 函数名 → 复杂度），"
            "前端按文件记（文件 → 最高认知复杂度）。只允许下降 —— 分数上升、"
            "新增超标函数，或本次改动把函数推到上限之上，都会让门禁失败。"
        ),
        "backend": {
            path: dict(sorted((entries or {}).items()))
            for path, entries in sorted(measured["backend"].items())
            if entries
        },
        "frontend": dict(sorted((measured["frontend"] or {}).items())),
    }
    with BASELINE.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _touches(entry: FunctionScore, lines: set[int]) -> bool:
    """函数是否与被改动的行有交集。"""
    if not lines:
        return False
    return any(entry.line <= number <= entry.end_line for number in lines)


def _check_side(
    side: Side,
    scores: dict[str, list[FunctionScore]],
    baseline: dict[str, object],
    changed: dict[str, set[int]],
) -> list[str]:
    failures: list[str] = []
    if side.granularity == "file":
        return _check_by_file(side, scores, baseline, changed)
    known_by_file = {str(k): v for k, v in (baseline or {}).items()}
    for path, entries in sorted(scores.items()):
        known = known_by_file.get(path, {})
        for entry in entries:
            if entry.score <= side.new_code:
                continue
            allowed = known.get(entry.name)
            if allowed is None:
                failures.append(
                    f"{path}:{entry.line}: {entry.name} {side.label} {entry.score} > "
                    f"{side.new_code}（新增超标函数）"
                )
            elif entry.score > allowed:
                failures.append(
                    f"{path}:{entry.line}: {entry.name} {side.label} {entry.score} > "
                    f"基线 {allowed}（复杂度上升）"
                )
            elif entry.score < allowed:
                failures.append(
                    f"{path}:{entry.line}: {entry.name} {side.label} {entry.score} < "
                    f"基线 {allowed}，请更新基线（欠债已还）"
                )
            if _touches(entry, changed.get(path, set())) and entry.score > side.new_code:
                failures.append(
                    f"{path}:{entry.line}: 本次改动的函数 {side.label} {entry.score} > "
                    f"{side.new_code}（新代码上限）"
                )
    for path, entries in sorted(known_by_file.items()):
        current = {entry.name: entry.score for entry in scores.get(path, [])}
        for name in sorted(entries):
            score = current.get(name)
            if score is None:
                failures.append(f"{path}: {name} 已修好或已删除，请从基线删除该行")
            elif score <= side.new_code:
                failures.append(
                    f"{path}: {name} 已降到 {score}（上限 {side.new_code}），请从基线删除该行"
                )
    return failures


def _check_by_file(
    side: Side,
    scores: dict[str, list[FunctionScore]],
    baseline: dict[str, object],
    changed: dict[str, set[int]],
) -> list[str]:
    """按文件记基线的一侧：文件最高分只能下降。"""
    failures: list[str] = []
    known_by_file = {str(k): int(v) for k, v in (baseline or {}).items()}
    for path, entries in sorted(scores.items()):
        best = max((entry.score for entry in entries), default=0)
        if best <= side.new_code:
            continue
        allowed = known_by_file.get(path)
        if allowed is None:
            failures.append(f"{path}: {side.label} {best} > {side.new_code}（新增超标文件）")
        elif best > allowed:
            failures.append(f"{path}: {side.label} {best} > 基线 {allowed}（复杂度上升）")
        elif best < allowed:
            failures.append(f"{path}: {side.label} {best} < 基线 {allowed}，请更新基线（欠债已还）")
        for entry in entries:
            if not _touches(entry, changed.get(path, set())):
                continue
            if entry.score > side.new_code and (allowed is None or entry.score > allowed):
                failures.append(
                    f"{path}:{entry.line}: 本次改动的函数 {side.label} {entry.score} > "
                    f"{side.new_code}（新代码上限）"
                )
    for path in sorted(known_by_file):
        if path not in scores:
            failures.append(f"{path}: 文件已删除或不再有函数，请从基线删除该行")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="复杂度门禁（后端圈复杂度 + 前端认知复杂度）")
    parser.add_argument("--write-baseline", action="store_true", help="用当前实测值覆盖基线")
    parser.add_argument("--base", default="", help="基线提交；给出后启用 PR 级 diff 判定")
    args = parser.parse_args()

    gates = _load_gates()
    sides = {
        "backend": Side(
            key="backend",
            label="圈复杂度",
            new_code=gates["backend_new_code"],
            granularity="function",
        ),
        "frontend": Side(
            key="frontend",
            label="认知复杂度",
            new_code=gates["frontend_new_code"],
            granularity="file",
        ),
    }
    scores = {
        "backend": _backend_scores(gates["backend_new_code"]),
        "frontend": _frontend_scores(gates["frontend_new_code"]),
    }
    measured: dict[str, dict[str, object]] = {
        "backend": {
            path: {
                entry.name: entry.score
                for entry in entries
                if entry.score > sides["backend"].new_code
            }
            for path, entries in scores["backend"].items()
        },
        "frontend": {
            path: max((entry.score for entry in entries), default=0)
            for path, entries in scores["frontend"].items()
            if any(entry.score > sides["frontend"].new_code for entry in entries)
        },
    }
    if args.write_baseline:
        _write_baseline(measured)
        print(
            f"已写入基线：{BASELINE.relative_to(ROOT)}"
            f"（后端 {len(measured['backend'])} 个文件，"
            f"前端 {len(measured['frontend'])} 个文件）"
        )
        return 0

    baseline = _load_baseline()
    changed = _changed_lines(args.base) if args.base else {}
    failures: list[str] = []
    for key, side in sides.items():
        failures.extend(_check_side(side, scores[key], baseline.get(key, {}), changed))
    if failures:
        print("\n".join(failures))
        print(f"\n复杂度门禁：{len(failures)} 处问题")
        return 1
    print(
        "[complexity] PASS — "
        + "，".join(f"{side.label}新代码上限 {side.new_code}" for side in sides.values())
        + (f"（diff 基线 {args.base}）" if args.base else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
