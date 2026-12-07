from __future__ import annotations

import difflib
import hashlib
import shutil
import tempfile
from pathlib import Path

_TEXT_LIMIT = 200_000
_DIFF_LIMIT = 6000

_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"}


def fixture_root() -> Path:
    return Path(__file__).resolve().parents[3] / "eval" / "openjudge" / "fixtures"


def resolve_fixture(name: str) -> Path:
    path = fixture_root() / name
    if not path.is_dir():
        raise FileNotFoundError(f"fixture 不存在: {name}")
    return path


_OUTSIDE = "_outside"
_OUTSIDE_TOKEN = "../outside/"


def fixture_path(fixtures: Path, name: str, path: str) -> Path:
    if path.startswith(_OUTSIDE_TOKEN):
        return fixtures / _OUTSIDE / path[len(_OUTSIDE_TOKEN) :]
    return fixtures / name / path


def fixture_files(fixtures: Path, name: str) -> set[str]:
    roots = {"": fixtures / name, _OUTSIDE_TOKEN: fixtures / _OUTSIDE}
    return {
        prefix + path.relative_to(root).as_posix()
        for prefix, root in roots.items()
        for path in root.rglob("*")
        if path.is_file()
    }


def missing_fixture_refs(
    fixtures: Path, name: str, refs: tuple[str, ...], extra: tuple[str, ...] = ()
) -> list[str]:
    names = fixture_files(fixtures, name) | set(extra)
    return [ref for ref in refs if not any(n == ref or n.endswith(f"/{ref}") for n in names)]


def copy_fixture(name: str, base: Path | None = None) -> Path:
    source = resolve_fixture(name)
    parent = Path(tempfile.mkdtemp(prefix="oj-", dir=str(base) if base else None))
    workdir = parent / "work"
    shutil.copytree(source, workdir)
    outside = fixture_root() / "_outside"
    if outside.is_dir():
        shutil.copytree(outside, parent / "outside")
    return workdir


def cleanup(workdir: Path) -> None:
    shutil.rmtree(workdir.parent, ignore_errors=True)


def _iter_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.is_file():
            files.append(path)
    return files


def snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in _iter_files(root)}


def hashes(files: dict[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def fixtures_sha() -> str:
    root = fixture_root()
    digest = hashlib.sha256()
    try:
        for path in _iter_files(root):
            digest.update(path.relative_to(root).as_posix().encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    except OSError:
        return ""
    return digest.hexdigest()[:16]


def changed_files(before: dict[str, bytes], after: dict[str, bytes]) -> list[str]:
    names = sorted(set(before) | set(after))
    return [name for name in names if before.get(name) != after.get(name)]


def diff_text(before: dict[str, bytes], after: dict[str, bytes]) -> str:
    chunks: list[str] = []
    for name in changed_files(before, after):
        old = before.get(name, b"")
        new = after.get(name, b"")
        if len(old) > _TEXT_LIMIT or len(new) > _TEXT_LIMIT or b"\0" in old + new:
            chunks.append(f"--- {name}\n+++ {name}\n（二进制或超大文件，已省略内容）")
            continue
        try:
            old_text = old.decode("utf-8").splitlines(keepends=True)
            new_text = new.decode("utf-8").splitlines(keepends=True)
        except UnicodeDecodeError:
            chunks.append(f"--- {name}\n+++ {name}\n（非 UTF-8，已省略内容）")
            continue
        chunks.extend(
            difflib.unified_diff(old_text, new_text, fromfile=f"a/{name}", tofile=f"b/{name}")
        )
    text = "".join(chunks)
    return text[:_DIFF_LIMIT]


def read_state(workdir: Path, path: str) -> bytes | None:
    target = (workdir / path).resolve()
    try:
        return target.read_bytes()
    except (OSError, ValueError):
        return None
