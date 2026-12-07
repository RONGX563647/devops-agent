#!/usr/bin/env python3
"""依赖漏洞扫描 —— Python 与 npm 两侧，用已知漏洞基线挡住新增。

为什么要有基线：依赖漏洞不是「零容忍」的事故 —— 有些漏洞没有修复版本，
有些修复要跨大版本。现在两侧都有已知漏洞（全量扫描会报出来），一刀切
「有洞就红」会让 CI 永远红，于是没人看。

所以规则是：**基线里的漏洞放行，基线外的新增漏洞阻断**。基线记录在
`config/dependency-baseline.json`，每条写明「为什么现在不能修」。

两侧的坑：

- **pip-audit**：不带参数会扫整个环境，把 `pip`/`setuptools` 自身的漏洞算进来
  （实测 15 条全是这两个）。带 `.` 参数只扫项目声明的依赖，实测 0 条。
- **npm audit**：默认 registry 走 `npmmirror` 时该镜像**不实现 audit API**
  （返回 `NOT_IMPLEMENTED`），所以显式指向 `registry.npmjs.org`。

用法：

    python scripts/check_dependencies.py          # 扫描并比对基线
    python scripts/check_dependencies.py --list   # 只列出发现，不比对
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "config" / "dependency-baseline.json"
NPM_REGISTRY = "https://registry.npmjs.org"

#: 一条已知漏洞的标识：`包名 + 漏洞 id`。
Finding = tuple[str, str]


class DependencyScanError(RuntimeError):
    """扫描本身没跑成（工具缺失 / 输出不可解析）——不等于「没有漏洞」。"""


def _run(argv: list[str], cwd: Path) -> tuple[int, str, str]:
    """跑一条命令，返回 `(退出码, stdout, stderr)`。

    stdout 与 stderr 必须分开：两个工具都会在 stderr 里写提示（npm 的
    warning、pip-audit 的横幅），拼在一起 JSON 就解析不了。
    """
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
    """从 stdout 里取 JSON 对象。

    pip-audit 在 JSON 之前还会打一行 `No known vulnerabilities found`
    （那是给人看的），所以不能直接 `json.loads(整段 stdout)`。
    """
    start = stdout.find("{")
    if start < 0:
        raise DependencyScanError("输出里没有 JSON")
    try:
        payload = json.loads(stdout[start:])
    except json.JSONDecodeError as exc:
        raise DependencyScanError(f"输出不是合法 JSON：{exc}") from exc
    return payload


def scan_python(root: Path) -> list[Finding]:
    """项目声明依赖里的已知漏洞（`pip-audit .` 只看本项目，不看 pip 自身）。

    工具缺失时抛错而不是返回空列表：门禁「没跑」与「跑了没发现」必须分开，
    否则漏装 pip-audit 的机器会一直绿。
    """
    code, stdout, stderr = _run(
        [sys.executable, "-m", "pip_audit", "--progress-spinner", "off", "--format", "json", "."],
        root,
    )
    if "No module named pip_audit" in stderr:
        raise DependencyScanError("没装 pip-audit：pip install pip-audit")
    if not stdout.strip():
        # pip-audit 找不到漏洞时也返回非零且输出为空 —— 这是「通过」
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
    """npm 侧：显式指向 npmjs.org（npmmirror 不实现 audit API）。"""
    web = root / "web"
    if not (web / "package-lock.json").exists():
        return []
    code, stdout, stderr = _run(["npm", "audit", f"--registry={NPM_REGISTRY}", "--json"], web)
    if not stdout.strip():
        raise DependencyScanError(
            f"npm audit 没有输出（退出码 {code}）：{stderr.strip()[:300] or '可能是 npm 不在 PATH'}"
        )
    payload = _json_payload(stdout)
    findings: list[Finding] = []
    for name, item in (payload.get("vulnerabilities") or {}).items():
        for via in item.get("via") or []:
            # `via` 里字符串是「指向另一个包」，真正的公告在那个包名下；
            # 只有带 url 的对象才是公告本身。
            if isinstance(via, dict) and via.get("url"):
                findings.append((name, str(via["url"]).rsplit("/", 1)[-1]))
    return findings


def load_baseline(path: Path = BASELINE) -> set[Finding]:
    """读已知漏洞基线；缺文件返回空集。"""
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
