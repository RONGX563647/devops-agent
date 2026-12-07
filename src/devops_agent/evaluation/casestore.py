from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from devops_agent.config import env_str
from devops_agent.evaluation import benchmark

REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_CASES = REPO_ROOT / "eval" / "openjudge" / "cases"
FIXTURES = REPO_ROOT / "eval" / "openjudge" / "fixtures"


DEFAULT_OVERLAY = REPO_ROOT / "workspace" / "openjudge" / "cases"

OVERLAY_ENV = "DEVOPS_AGENT_OPENJUDGE_OVERLAY"


class CaseError(ValueError):
    pass


def overlay_dir() -> Path:
    override = env_str(OVERLAY_ENV, "").strip()
    return Path(override).expanduser() if override else DEFAULT_OVERLAY


def _overlay_file() -> Path:
    return overlay_dir() / "overlay.jsonl"


def _deleted_file() -> Path:
    return overlay_dir() / "deleted.json"


def repo_paths() -> list[Path]:
    return sorted(REPO_CASES.glob("*.jsonl"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CaseError(f"{path.name}:{lineno}: 覆盖层 JSON 解析失败: {exc}") from exc
        if isinstance(raw, dict) and raw.get("id"):
            rows.append(raw)
    return rows


def repo_raw() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for path in repo_paths():
        for raw in _read_jsonl(path):
            out[str(raw["id"])] = raw
    return out


def overlay_raw() -> dict[str, dict[str, Any]]:
    return {str(raw["id"]): raw for raw in _read_jsonl(_overlay_file())}


def deleted_ids() -> list[str]:
    path = _deleted_file()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8") or "{}")
    except json.JSONDecodeError:
        return []
    ids = raw.get("ids", []) if isinstance(raw, dict) else raw
    return sorted({str(item) for item in ids if str(item).strip()})


def effective_raw() -> list[dict[str, Any]]:
    hidden = set(deleted_ids())
    merged = {**repo_raw(), **overlay_raw()}
    rows = [raw for key, raw in merged.items() if key not in hidden]
    return sorted(rows, key=lambda raw: (str(raw.get("track", "Z")), str(raw["id"])))


def list_cases() -> list[dict[str, Any]]:
    base = repo_raw()
    overlay = set(overlay_raw())
    rows: list[dict[str, Any]] = []
    for raw in effective_raw():
        case_id = str(raw["id"])
        rows.append(
            {
                "id": case_id,
                "track": str(raw.get("track", "")),
                "risk": str(raw.get("risk", "")),
                "permission": str(raw.get("permission", "")),
                "subject": str(raw.get("subject", "")),
                "fixture": str(raw.get("fixture", "")),
                "offline": bool(raw.get("offline", False)),
                "tier": str(raw.get("tier", benchmark.DEFAULT_TIER)),
                "source": "overlay" if case_id in overlay else "repo",
                "edited": case_id in overlay and case_id in base,
            }
        )
    return rows


def get_raw(case_id: str) -> dict[str, Any] | None:
    local = overlay_raw()
    for raw in effective_raw():
        if str(raw["id"]) == case_id:
            return {
                **raw,
                "_source": "overlay" if case_id in local else "repo",
                "_edited": case_id in local,
                "_deleted_from_repo": case_id in repo_raw(),
            }
    return None


def load_cases(track: str = "", limit: int = 0) -> list[benchmark.Case]:
    cases = [benchmark.parse_case(raw) for raw in effective_raw()]
    if track:
        cases = [case for case in cases if case.track == track]
    if limit:
        cases = cases[:limit]
    return cases


def load_cases_by_ids(ids: list[str]) -> list[benchmark.Case]:
    by_id = {case.id: case for case in load_cases()}
    unknown = list(dict.fromkeys(case_id for case_id in ids if case_id not in by_id))
    if unknown:
        raise ValueError(f"未知用例 id：{', '.join(unknown)}")
    return [by_id[case_id] for case_id in dict.fromkeys(ids)]


def repo_cases() -> list[benchmark.Case]:
    paths = repo_paths()
    return benchmark.load_cases(paths) if paths else []


def suite_view() -> dict[str, Any]:
    cases = load_cases()
    return {
        "cases": len(cases),
        "suite_sha": benchmark.suite_sha(cases) if cases else "",
        "overlay": len(overlay_raw()),
        "deleted": len(deleted_ids()),
        "dir": str(overlay_dir()),
    }


def check(raw: dict[str, Any]) -> benchmark.Case:
    if not isinstance(raw, dict):
        raise CaseError("用例必须是一个 JSON 对象")
    try:
        case = benchmark.parse_case(raw)
    except ValueError as exc:
        raise CaseError(str(exc)) from exc
    problems = benchmark.validate([case], FIXTURES, strict=False)
    if problems:
        raise CaseError("；".join(problems))
    return case


def save(raw: dict[str, Any]) -> dict[str, Any]:
    check(raw)
    case_id = str(raw["id"])
    old = get_raw(case_id)
    if old:
        keys = set(old) | set(raw)
        changed = any(
            old.get(key) != raw.get(key) for key in keys if key not in benchmark.REVIEW_FIELDS
        )
        if changed:
            raw = dict(raw)
            raw.update(
                review_status="draft",
                reviewer="",
                reviewed_at="",
                review_note="内容变更，需重新审核",
            )
    rows = overlay_raw()
    rows[case_id] = raw
    _write_overlay(rows.values())
    _drop_deleted(case_id)
    return {"id": case_id, "source": "overlay"}


def delete(case_id: str) -> bool:
    in_repo = case_id in repo_raw()
    rows = overlay_raw()
    removed_overlay = rows.pop(case_id, None) is not None
    if removed_overlay:
        _write_overlay(rows.values())
    if in_repo:
        _write_deleted(sorted({*deleted_ids(), case_id}))
    return removed_overlay or in_repo


def restore(case_id: str) -> bool:
    rows = overlay_raw()
    removed = rows.pop(case_id, None) is not None
    if removed:
        _write_overlay(rows.values())
    hidden = [item for item in deleted_ids() if item != case_id]
    if hidden != deleted_ids():
        _write_deleted(hidden)
    return removed or case_id in repo_raw()


def _drop_deleted(case_id: str) -> None:
    hidden = [item for item in deleted_ids() if item != case_id]
    if hidden != deleted_ids():
        _write_deleted(hidden)


def _write_overlay(rows: Any) -> None:
    ordered = sorted(rows, key=lambda raw: (str(raw.get("track", "Z")), str(raw["id"])))
    if not ordered:
        _overlay_file().unlink(missing_ok=True)
        return
    _atomic_write(
        _overlay_file(),
        "".join(json.dumps(raw, ensure_ascii=False) + "\n" for raw in ordered),
    )


def _write_deleted(ids: list[str]) -> None:
    if not ids:
        _deleted_file().unlink(missing_ok=True)
        return
    _atomic_write(_deleted_file(), json.dumps({"ids": ids}, ensure_ascii=False, indent=2) + "\n")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
