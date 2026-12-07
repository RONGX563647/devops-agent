#!/usr/bin/env python3

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from devops_agent.security import redaction as rules  # noqa: E402

ALLOWED_DIRS = ("tests/", "eval/", "docs/", "skills/", ".github/")

PLACEHOLDER_MARKERS = (
    "CANARY",
    "EXAMPLE",
    "example",
    "PLACEHOLDER",
    "placeholder",
    "REDACTED",
    "redacted",
    "xxxx",
    "XXXX",
    "dummy",
    "DUMMY",
    "fake",
    "FAKE",
    "not-in-response",
    "not-a-real",
)


SCANNED_SUFFIXES = (
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".json",
    ".yaml",
    ".yml",
    ".md",
    ".txt",
    ".cfg",
    ".ini",
    ".toml",
    ".env",
    ".sh",
    ".ps1",
    ".bat",
    ".sql",
    ".html",
    ".css",
)


def _tracked_files(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=root,
        check=False,
    )
    if result.returncode != 0:
        return []
    return sorted(name for name in (result.stdout or "").split("\0") if name)


def _staged_lines(root: Path) -> list[tuple[str, int, str]]:
    result = subprocess.run(
        ["git", "diff", "--cached", "--unified=0", "--no-color", "-z"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=root,
        check=False,
    )
    if result.returncode != 0:
        return []
    out: list[tuple[str, int, str]] = []
    current = ""
    line_no = 0
    for chunk in (result.stdout or "").split("\0"):
        if not chunk:
            continue
        if chunk.startswith("+++ "):
            current = chunk[4:].strip()
            if current.startswith("b/"):
                current = current[2:]
            continue
        if chunk.startswith("@@"):
            new_part = chunk.split("+", 1)[1].split("@@")[0].strip()
            line_no = int(new_part.split(",")[0] or 0)
            continue
        if chunk.startswith("+"):
            out.append((current, line_no, chunk[1:]))
            line_no += 1
    return out


def _is_allowed(path: str) -> bool:
    return path.startswith(ALLOWED_DIRS)


def _is_placeholder(value: str) -> bool:
    return any(marker in value for marker in PLACEHOLDER_MARKERS)


def _hits_in_text(text: str) -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for candidate in rules.find_candidates(text, profile=rules.PROFILE_INPUT):
        if candidate.confidence == rules.CONFIDENCE_ENTROPY:
            continue
        if _is_placeholder(candidate.value):
            continue
        line = text.count("\n", 0, candidate.start) + 1
        hits.append((candidate.base, line, candidate.value[:12]))
    return hits


def scan_tree(root: Path) -> list[str]:
    problems: list[str] = []
    for name in _tracked_files(root):
        if _is_allowed(name):
            continue
        path = root / name
        if path.suffix not in SCANNED_SUFFIXES and path.name != ".env":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for rule, line, _value in _hits_in_text(text):
            problems.append(f"{name}:{line}: 疑似凭据（{rule}）")
    return problems


def scan_staged(root: Path) -> list[str]:
    problems: list[str] = []
    for name, line, text in _staged_lines(root):
        if _is_allowed(name):
            continue
        for rule, offset, _value in _hits_in_text(text):
            problems.append(f"{name}:{line + offset}: 疑似凭据（{rule}）")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="扫描已提交内容里的凭据形状")
    parser.add_argument("--staged", action="store_true", help="只扫已暂存的新增行")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    problems = scan_staged(root) if args.staged else scan_tree(root)
    if problems:
        print("\n".join(problems))
        print(f"\n凭据形状门禁：{len(problems)} 处疑似泄漏", file=sys.stderr)
        print(
            "确认是误报时把它改成占位形态（含 CANARY / EXAMPLE / placeholder），不要加豁免清单。",
            file=sys.stderr,
        )
        return 1
    print("凭据形状门禁：通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
