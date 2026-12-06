"""能力详情投影（SPEC-0024 §5.5.3）—— 读盘、脱敏、截断都收在这里。

`CapabilityService.describe` 只负责取行；「技能装了哪些文件、SKILL.md 写了什么、
MCP 要哪些凭据名」由本模块组装。单独成文件有两个理由：服务的其余部分只跟数据库
打交道，而这几个函数要碰磁盘；service 也已接近文件规模硬线。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from devops_agent.capability.models import Capability

# 详情里回给前端的正文上限：SKILL.md 是给人看的说明书，不是数据文件。
_DETAIL_MAX_BYTES = 24 * 1024
# 扫描目录时的文件数上限：内置技能没有 manifest，只能现扫，但绝不能无界。
_DETAIL_MAX_FILES = 200


def detail_block(capability: Capability) -> dict[str, Any]:
    """详情端点专属的内容块：技能看文件，MCP 看配置。"""
    if capability.kind == "skill":
        return _skill_detail(capability)
    return _mcp_detail(capability)


def _mcp_detail(capability: Capability) -> dict[str, Any]:
    """MCP 的启动方式与「需要哪些环境变量」，值永远只给引用/掩码。"""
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
    """`env_refs`/`header_refs` 是 `{名字: 引用}`；只取键名，顺序稳定方便对比。"""
    if not isinstance(refs, dict):
        return []
    return sorted(str(key) for key in refs)


def _skill_detail(capability: Capability) -> dict[str, Any]:
    """技能的宿主目录、文件清单（带真实大小）与 SKILL.md 正文。"""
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
    """文件清单：优先用导入时的 manifest，没有就现扫目录（内置技能）。"""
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
    """目录现扫；跳过符号链接与目录，超过上限就停（不递归到工作区之外）。"""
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
    """单个文件的真实大小；读不到给 `None`（前端显示 `—`，不假装是 0）。"""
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
    """读 SKILL.md 正文；越界/不存在都返回空串而不是抛错（详情不该 500）。"""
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
