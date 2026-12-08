#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "config" / "dependency-baseline.json"
NPM_REGISTRY = "https://registry.npmjs.org"
AUDITED_EXTRAS = ("dev", "openjudge")

Finding = tuple[str, str]


class DependencyScanError(RuntimeError):
    pass


def _run(argv: list[str], cwd: Path) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, check=False, timeout=300
        )
    except OSError as exc:
        return 1, "", f"{type(exc).__name__}: {exc}"
    except subprocess.TimeoutExpired:
        return 1, "", "超时"
    return result.returncode, result.stdout or "", result.stderr or ""


def _json_payload(stdout: str) -> dict[str, object]:
    start = stdout.find("{")
    if start < 0:
        raise DependencyScanError("输出里没有 JSON")
    try:
        payload = json.loads(stdout[start:])
    except json.JSONDecodeError as exc:
        raise DependencyScanError(f"输出不是合法 JSON：{exc}") from exc
    return payload


def _export_requirements(root: Path) -> Path:
    handle = tempfile.NamedTemporaryFile(
        "w", suffix="-requirements.txt", delete=False, encoding="utf-8"
    )
    handle.close()
    target = Path(handle.name)
    argv = [
        "uv",
        "export",
        "--frozen",
        "--no-emit-project",
        "--no-hashes",
        "--format",
        "requirements-txt",
        "-o",
        str(target),
    ]
    for extra in AUDITED_EXTRAS:
        argv.extend(["--extra", extra])
    code, stdout, stderr = _run(argv, root)
    if code != 0 or not target.exists():
        target.unlink(missing_ok=True)
        raise DependencyScanError(
            f"uv export 失败（需要 uv 在 PATH 上）：{stderr.strip()[:300] or stdout.strip()[:300]}"
        )
    return target


def scan_python(root: Path) -> list[Finding]:
    requirements = _export_requirements(root)
    try:
        code, stdout, stderr = _run(
            [
                sys.executable,
                "-m",
                "pip_audit",
                "--progress-spinner",
                "off",
                "--format",
                "json",
                "--no-deps",
                "--disable-pip",
                "-r",
                str(requirements),
            ],
            root,
        )
    finally:
        requirements.unlink(missing_ok=True)
    if "No module named pip_audit" in stderr:
        raise DependencyScanError("没装 pip-audit：uv pip install pip-audit")
    if not stdout.strip():
        if code != 0 and stderr.strip():
            raise DependencyScanError(f"pip-audit 执行失败：{stderr.strip()[:200]}")
        return []
    payload = _json_payload(stdout)
    findings: list[Finding] = []
    for item in payload.get("dependencies", []):
        name = str(item.get("name", ""))
        for vuln in item.get("vulns", []):
            findings.append((name, str(vuln.get("id", ""))))
    return findings


def scan_npm(root: Path) -> list[Finding]:
    web = root / "web"
    if not (web / "package-lock.json").exists():
        return []
    npm = shutil.which("npm")
    if npm is None:
        raise DependencyScanError("npm 不在 PATH 上：前端依赖无法扫描")
    code, stdout, stderr = _run([npm, "audit", f"--registry={NPM_REGISTRY}", "--json"], web)
    if not stdout.strip():
        raise DependencyScanError(
            f"npm audit 没有输出（退出码 {code}）：{stderr.strip()[:300] or 'npm audit 拒绝执行'}"
        )
    payload = _json_payload(stdout)
    findings: list[Finding] = []
    for name, item in (payload.get("vulnerabilities") or {}).items():
        for via in item.get("via") or []:
            if isinstance(via, dict) and via.get("url"):
                findings.append((name, str(via["url"]).rsplit("/", 1)[-1]))
    return findings


def load_baseline(path: Path = BASELINE) -> set[Finding]:
    if not path.exists():
        return set()
    raw = json.loads(path.read_text(encoding="utf-8"))
    rows = raw.get("accepted", []) if isinstance(raw, dict) else raw
    known: set[Finding] = set()
    for row in rows:
        if isinstance(row, dict):
            name = str(row.get("package", "")).strip()
            vuln = str(row.get("id", "")).strip()
            if name and vuln:
                known.add((name, vuln))
    return known


def main() -> int:
    parser = argparse.ArgumentParser(description="依赖漏洞扫描（新增阻断，已知放行）")
    parser.add_argument("--list", action="store_true", help="只列出发现，不比对基线")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args()
    root = Path(args.root).resolve()

    try:
        findings = scan_python(root) + scan_npm(root)
    except DependencyScanError as exc:
        print(f"依赖漏洞门禁未运行：{exc}", file=sys.stderr)
        return 2
    if args.list:
        for name, vuln in sorted(set(findings)):
            print(f"{name} {vuln}")
        print(f"\n共 {len(set(findings))} 条")
        return 0
    known = load_baseline()
    new = sorted(set(findings) - known)
    stale = sorted(known - set(findings))
    if new:
        for name, vuln in new:
            print(f"新增依赖漏洞：{name} {vuln}", file=sys.stderr)
    if stale:
        for name, vuln in stale:
            print(f"基线项已不再命中，请从 {BASELINE.name} 删除：{name} {vuln}", file=sys.stderr)
    if new or stale:
        print(f"\n依赖漏洞门禁：新增 {len(new)} 条，基线失效 {len(stale)} 条", file=sys.stderr)
        return 1
    print(f"依赖漏洞门禁：通过（已知 {len(known)} 条已记录在基线）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
