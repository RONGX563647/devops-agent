from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from devops_agent.devtools.prompt_lint.rules import Finding


def _known_row(row: Any) -> tuple[str, str] | None:
    if not isinstance(row, dict):
        return None
    rule = str(row.get("rule") or "").strip()
    where = str(row.get("where") or "").strip()
    return (rule, where) if rule and where else None


def load_known_issues(path: str | None) -> set[tuple[str, str]]:
    if not path:
        return set()
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = raw.get("accepted", []) if isinstance(raw, dict) else raw
    return {entry for entry in (_known_row(row) for row in rows) if entry is not None}


def apply_known_issues(
    errors: Sequence[Finding], known: set[tuple[str, str]]
) -> tuple[list[Finding], list[Finding], list[tuple[str, str]]]:
    if not known:
        return list(errors), [], []
    blocking: list[Finding] = []
    accepted: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for item in errors:
        key = (item.rule, item.where)
        if key in known:
            accepted.append(item)
            seen.add(key)
        else:
            blocking.append(item)
    stale = sorted(known - seen)
    return blocking, accepted, stale


def stale_findings(stale: Sequence[tuple[str, str]]) -> list[Finding]:
    return [
        Finding(
            rule="baseline",
            level="error",
            where=f"{rule} {where}",
            message="白名单项已不再命中，请从清单删除",
            hint="豁免长期滞留会让新违规被静默接受",
        )
        for rule, where in stale
    ]


def print_findings(findings: Sequence[Finding]) -> None:
    for item in findings:
        stream = sys.stderr if item.level == "error" else sys.stdout
        print(f"[{item.level}] {item.rule} {item.where}: {item.message}", file=stream)
        if item.hint:
            print(f"         hint: {item.hint}", file=stream)
