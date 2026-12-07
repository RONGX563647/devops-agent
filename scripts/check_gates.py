#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

_TOOL_TIMEOUT_SECONDS = 120
_SLOW_TIMEOUT_SECONDS = 300


class _GateTimeout(RuntimeError):
    def __init__(self, label: str, timeout: int) -> None:
        super().__init__(f"{label} 超过 {timeout}s 未返回")
        self.label = label
        self.timeout = timeout


def load_gates() -> dict[str, int]:
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    from devops_agent.config import load_gates as load_app_gates

    gates = load_app_gates()
    return gates.model_dump()


def run(cmd: list[str], *, label: str, timeout: int) -> subprocess.CompletedProcess[str]:
    print(f"$ {' '.join(cmd)}", flush=True)

    env = dict(os.environ)
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        return subprocess.run(
            cmd, cwd=ROOT, env=env, text=True, capture_output=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise _GateTimeout(label, timeout) from None


def _report(name: str, ok: bool, detail: str) -> bool:
    print(f"[{name}] {'PASS' if ok else 'FAIL'} — {detail}", flush=True)
    return ok


def _at_least(actual: str, threshold: int, ok: bool) -> str:
    return f"{actual} {'>=' if ok else '<'} {threshold}"


def _at_most(actual: str, threshold: int, ok: bool) -> str:
    return f"{actual} {'<=' if ok else '>'} {threshold}"


def _pct(value: float) -> str:
    return f"{math.floor(value * 10) / 10:.1f}%"


def _pytest_workers() -> list[str]:
    raw = os.environ.get("DEVOPS_GATE_PYTEST_WORKERS", "").strip()
    if raw == "0":
        return []
    if raw:
        return ["-n", raw]
    return ["-n", str(min(8, os.cpu_count() or 1))]


def check_coverage(threshold: int) -> bool:
    xml_path = ROOT / "coverage.xml"
    if xml_path.exists():
        xml_path.unlink()
    proc = run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=devops_agent",
            "--cov-report=term",
            "--cov-report=xml",
            f"--cov-fail-under={threshold}",
            *_pytest_workers(),
        ],
        label="coverage",
        timeout=_SLOW_TIMEOUT_SECONDS,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:], flush=True)
        print(proc.stderr[-2000:], flush=True)
        return _report("coverage", False, f"pytest 退出码 {proc.returncode}")
    if not xml_path.exists():
        return _report("coverage", False, "coverage.xml 未生成")
    rate = float(ET.parse(xml_path).getroot().attrib["line-rate"]) * 100
    ok = rate >= threshold
    return _report("coverage", ok, _at_least(_pct(rate), threshold, ok))


def check_dead_code(confidence: int) -> bool:
    proc = run(
        [sys.executable, "-m", "vulture", str(SRC), "--min-confidence", str(confidence)],
        label="dead_code",
        timeout=_TOOL_TIMEOUT_SECONDS,
    )
    if proc.stdout.strip():
        print(proc.stdout.strip(), flush=True)
    ok = proc.returncode == 0
    if not ok and proc.stderr.strip():
        print(proc.stderr.strip(), flush=True)
    return _report("dead_code", ok, f"min-confidence={confidence}")


def check_complexity(threshold: int) -> bool:
    proc = run(
        [sys.executable, "-m", "radon", "cc", str(SRC), "-j"],
        label="complexity",
        timeout=_TOOL_TIMEOUT_SECONDS,
    )
    if proc.returncode != 0:
        print(proc.stderr[-2000:], flush=True)
        return _report("complexity", False, "radon 执行失败")
    blocks = [
        (int(block["complexity"]), file, str(block["name"]))
        for file, items in json.loads(proc.stdout).items()
        for block in items
    ]
    worst = max(blocks, default=(0, "-", "-"))
    ok = worst[0] <= threshold
    return _report(
        "complexity",
        ok,
        f"max CC {_at_most(str(worst[0]), threshold, ok)} @ {worst[1]}:{worst[2]}",
    )


def parse_mutation_score(output: str) -> int | None:
    match = re.search(r"Survived mutants \((\d+)/(\d+)\)", output)
    if match is None:
        return None
    survived, total = int(match.group(1)), int(match.group(2))
    if total == 0:
        return None

    return math.floor((total - survived) / total * 100)


def check_mutation(threshold: int) -> bool:
    run_proc = run(
        [sys.executable, "-m", "mutmut", "run"],
        label="mutation",
        timeout=_SLOW_TIMEOUT_SECONDS,
    )
    if run_proc.returncode != 0:
        print(run_proc.stdout[-2000:], flush=True)
        return _report("mutation", False, "mutmut run 失败")
    result = run(
        [sys.executable, "-m", "mutmut", "results"],
        label="mutation",
        timeout=_TOOL_TIMEOUT_SECONDS,
    )
    score = parse_mutation_score(result.stdout)
    if score is None:
        return _report("mutation", False, "无法解析 mutmut results")
    ok = score >= threshold
    return _report("mutation", ok, _at_least(f"{score}%", threshold, ok))


def main() -> int:
    parser = argparse.ArgumentParser(description="从 config/gates.yaml 执行质量门禁")
    parser.add_argument(
        "--only",
        action="append",
        choices=["coverage", "dead_code", "complexity", "mutation"],
        help="只跑指定门禁（可重复）",
    )
    parser.add_argument("--with-mutation", action="store_true", help="追加变异测试（慢）")
    args = parser.parse_args()

    gates = load_gates()
    print("Quality gates from config/gates.yaml:", flush=True)
    for name, value in gates.items():
        print(f"  {name}: {value}", flush=True)

    checks: dict[str, Callable[[], bool]] = {
        "complexity": lambda: check_complexity(gates["complexity_threshold"]),
        "dead_code": lambda: check_dead_code(gates["dead_code_min_confidence"]),
        "coverage": lambda: check_coverage(gates["coverage_fail_under"]),
        "mutation": lambda: check_mutation(gates["mutation_score"]),
    }

    selected = list(args.only) if args.only else ["complexity", "dead_code", "coverage"]
    if args.with_mutation and "mutation" not in selected:
        selected.append("mutation")

    results: list[bool] = []
    for name in selected:
        try:
            results.append(checks[name]())
        except _GateTimeout as exc:
            results.append(_report(exc.label, False, f"超过 {exc.timeout}s 未返回，已中止"))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
