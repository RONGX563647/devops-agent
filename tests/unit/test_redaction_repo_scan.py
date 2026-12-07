from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from devops_agent.input.pipeline.redact import redact_preview
from devops_agent.security import redaction as rules
from devops_agent.security.capture import capture_output

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
ALLOWLIST = Path(__file__).resolve().parents[1] / "fixtures" / "redaction_allowlist.json"


def _allowlisted() -> set[str]:
    if not ALLOWLIST.exists():
        return set()
    data: Any = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    return set(data if isinstance(data, list) else [])


def test_source_tree_is_untouched_by_redaction() -> None:
    allowed = _allowlisted()
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        if redact_preview(text) != text:
            offenders.append(f"input:{rel}")
        captured, _ = capture_output(
            text, register=lambda item: item.name, profile=rules.PROFILE_CODE
        )
        if captured != text:
            offenders.append(f"code:{rel}")
    assert offenders == [], "脱敏误伤源码：" + "、".join(offenders)


def test_allowlist_is_empty_by_default() -> None:
    assert _allowlisted() == set()
