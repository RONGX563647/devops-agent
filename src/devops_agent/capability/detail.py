from __future__ import annotations

from pathlib import Path
from typing import Any

from devops_agent.capability.models import Capability

_DETAIL_MAX_BYTES = 24 * 1024

_DETAIL_MAX_FILES = 200


def detail_block(capability: Capability) -> dict[str, Any]:
    if capability.kind == "skill":
        return _skill_detail(capability)
    return _mcp_detail(capability)


def _mcp_detail(capability: Capability) -> dict[str, Any]:
    spec = capability.spec
    env_refs = spec.get("env_refs")
    header_refs = spec.get("header_refs")
    return {
        "command": str(spec.get("command") or ""),
        "args": [str(item) for item in (spec.get("args") or [])],
        "url": str(spec.get("url") or ""),
        "env_keys": _sorted_keys(env_refs),
        "header_keys": _sorted_keys(header_refs),
    }


def _sorted_keys(refs: object) -> list[str]:
    if not isinstance(refs, dict):
        return []
    return sorted(str(key) for key in refs)


def _skill_detail(capability: Capability) -> dict[str, Any]:
    root = Path(capability.local_path) if capability.local_path else None
    entry = str(capability.spec.get("entry") or "SKILL.md")
    content, truncated, readable = _read_entry(root, entry)
    return {
        "local_path": capability.local_path,
        "entry": entry,
        "source": str(capability.spec.get("source") or ""),
        "has_scripts": bool(capability.spec.get("has_scripts")),
        "required_tools": [str(name) for name in (capability.spec.get("required_tools") or [])],
        "files": _files_of(root, capability.spec.get("file_manifest")),
        "content": content,
        "content_truncated": truncated,
        "readable": readable,
    }


def _files_of(root: Path | None, manifest: object) -> list[dict[str, Any]]:
    if isinstance(manifest, list) and manifest:
        rows: list[dict[str, Any]] = []
        for item in manifest:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or "")
            if not path:
                continue
            rows.append(
                {
                    "path": path,
                    "sha256": str(item.get("sha256") or ""),
                    "size": _size_of(root, path),
                }
            )
        return rows
    return _scan_files(root)


def _scan_files(root: Path | None) -> list[dict[str, Any]]:
    if root is None or not root.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for item in sorted(root.rglob("*")):
        if len(rows) >= _DETAIL_MAX_FILES:
            break
        try:
            if not item.is_file() or item.is_symlink():
                continue
            rows.append(
                {
                    "path": item.relative_to(root).as_posix(),
                    "sha256": "",
                    "size": item.stat().st_size,
                }
            )
        except OSError:
            continue
    return rows


def _size_of(root: Path | None, relative: str) -> int | None:
    if root is None:
        return None
    try:
        target = (root / relative).resolve(strict=True)
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            return None
        return target.stat().st_size
    except (OSError, ValueError):
        return None


def _read_entry(root: Path | None, entry: str) -> tuple[str, bool, bool]:
    if root is None:
        return "", False, False
    try:
        target = (root / entry).resolve(strict=True)
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            return "", False, False
        data = target.read_bytes()
    except (OSError, ValueError):
        return "", False, False
    truncated = len(data) > _DETAIL_MAX_BYTES
    return data[:_DETAIL_MAX_BYTES].decode("utf-8", "replace"), truncated, True
