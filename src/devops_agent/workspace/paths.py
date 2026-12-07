from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from devops_agent.workspace import errors


def _real_roots(allowed_roots: Sequence[str]) -> list[Path]:
    roots: list[Path] = []
    for raw in allowed_roots:
        if not str(raw).strip():
            continue
        roots.append(Path(raw).expanduser().resolve())
    return roots


def _within(target: Path, roots: Sequence[Path]) -> bool:
    return any(target == root or target.is_relative_to(root) for root in roots)


def _roots_or_disabled(allowed_roots: Sequence[str], message: str) -> list[Path]:
    roots = _real_roots(allowed_roots)
    if not roots:
        raise errors.WorkspaceError(errors.LOCAL_DISABLED, message)
    return roots


def _resolve_dir(text: str) -> Path:
    if not text:
        raise errors.WorkspaceError(errors.PATH_INVALID, "路径不能为空")
    if ".." in Path(text).parts:
        raise errors.WorkspaceError(errors.PATH_INVALID, "路径不允许包含 ..")
    try:
        target = Path(text).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise errors.WorkspaceError(errors.PATH_INVALID, f"路径不可用: {exc}") from exc
    if not target.is_dir():
        raise errors.WorkspaceError(errors.PATH_INVALID, "必须是目录")
    if target == Path(target.anchor):
        raise errors.WorkspaceError(errors.PATH_INVALID, "不允许引用文件系统根目录")
    if target == Path.home().resolve():
        raise errors.WorkspaceError(errors.PATH_INVALID, "不允许引用用户 home 根目录")
    return target


def resolve_local_root(raw: str, allowed_roots: Sequence[str]) -> Path:
    target = _resolve_dir(str(raw or "").strip())
    roots = _roots_or_disabled(allowed_roots, "未配置 allowed_local_roots，本地导入不可用")
    if not _within(target, roots):
        raise errors.WorkspaceError(
            errors.PATH_INVALID, "路径不在 allowed_local_roots 白名单内", path=str(target)
        )
    return target


def _child_item(child: Path, roots: Sequence[Path]) -> dict[str, str] | None:
    if child.name.startswith(".") or not child.is_dir():
        return None
    try:
        real = child.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not _within(real, roots):
        return None
    return {"name": child.name, "path": str(real)}


def browse_children(
    raw: str,
    allowed_roots: Sequence[str],
    *,
    limit: int = 200,
) -> tuple[Path, list[dict[str, str]]]:
    roots = _roots_or_disabled(allowed_roots, "未配置 allowed_local_roots，目录浏览不可用")
    base = resolve_local_root(raw or str(roots[0]), allowed_roots)
    try:
        children = sorted(base.iterdir(), key=lambda path: path.name.lower())
    except OSError as exc:
        raise errors.WorkspaceError(errors.PATH_INVALID, f"目录不可读: {exc}") from exc
    items: list[dict[str, str]] = []
    for child in children:
        item = _child_item(child, roots)
        if item is None:
            continue
        items.append(item)
        if len(items) >= limit:
            break
    return base, items


def real_roots(allowed_roots: Sequence[str]) -> list[str]:
    return [str(root) for root in _real_roots(allowed_roots)]


def parent_within(base: Path, allowed_roots: Sequence[str]) -> str | None:
    roots = _real_roots(allowed_roots)
    parent = base.parent
    if parent == base:
        return None
    try:
        real = parent.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return str(real) if _within(real, roots) else None


def default_managed_root() -> Path:
    return Path(__file__).resolve().parents[3] / "workspace" / "workspaces"


def managed_root(configured: str) -> Path:
    text = str(configured or "").strip()
    if not text:
        return default_managed_root()
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return Path(os.path.normpath(path))


__all__ = [
    "browse_children",
    "default_managed_root",
    "managed_root",
    "parent_within",
    "real_roots",
    "resolve_local_root",
]
