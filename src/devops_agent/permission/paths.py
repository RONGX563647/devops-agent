from __future__ import annotations

import fnmatch
import os
import posixpath
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

SENSITIVE_FILES: frozenset[str] = frozenset(
    {
        ".env",
        ".envrc",
        ".env.local",
        ".env.development",
        ".env.development.local",
        ".env.test",
        ".env.test.local",
        ".env.staging",
        ".env.production",
        ".env.production.local",
        ".gitconfig",
        ".gitmodules",
        ".bashrc",
        ".bash_profile",
        ".zshrc",
        ".zprofile",
        ".profile",
        ".netrc",
        ".npmrc",
        ".pypirc",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "credentials",
        "*.pem",
        "*.key",
        "*.p12",
        "*.pfx",
    }
)


SENSITIVE_DIRS: frozenset[str] = frozenset({".git", ".ssh", ".aws", ".kube", ".gnupg", ".docker"})


WRITE_ONLY_DIRS: frozenset[str] = frozenset({".vscode", ".idea"})


GREP_EXCLUSIONS: tuple[str, ...] = tuple(
    pattern for name in sorted(SENSITIVE_FILES) for pattern in (f"!{name}", f"!**/{name}")
)


@dataclass(frozen=True, slots=True)
class Policy:
    roots: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True)
class Verdict:
    denied: bool
    reason: str = ""


ALLOW = Verdict(denied=False)


def normalize(raw: str, base: Path, *, real: bool = True) -> Path:
    text = os.path.expanduser(raw.strip().strip("'\" "))
    if not text:
        return base

    text = text.replace("\\", "/")
    if not real:
        joined = text if text.startswith("/") else f"{str(base).replace(chr(92), '/')}/{text}"
        return Path(posixpath.normpath(joined))
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = base / candidate
    return Path(os.path.realpath(candidate))


def _parts(path: Path) -> tuple[str, ...]:
    return tuple(part.casefold() for part in path.parts)


def _basename_hit(basename: str) -> str | None:
    for name in SENSITIVE_FILES:
        if name.startswith("*."):
            if fnmatch.fnmatch(basename, name):
                return name
            continue
        if basename == name:
            return name
    return None


def _dir_hit(parts: tuple[str, ...], *, write: bool) -> str | None:
    candidates = SENSITIVE_DIRS | WRITE_ONLY_DIRS if write else SENSITIVE_DIRS
    for part in parts:
        if part in candidates:
            return part
    return None


def build_policy(roots: Iterable[str | Path] = (), *, real: bool = True) -> Policy:
    if not real:
        cleaned = (Path(posixpath.normpath(str(root).replace("\\", "/"))) for root in roots)
        return Policy(roots=tuple(cleaned))
    resolved = tuple(Path(os.path.realpath(str(root))) for root in roots)
    return Policy(roots=resolved)


def _within_roots(parts: tuple[str, ...], policy: Policy) -> bool:
    roots = [_parts(root) for root in policy.roots]
    return not roots or any(parts[: len(root)] == root for root in roots)


def check(
    raw: str,
    *,
    base: Path,
    policy: Policy,
    write: bool = False,
    within_root: bool = False,
    real: bool = True,
) -> Verdict:
    path = normalize(raw, base, real=real)
    parts = _parts(path)
    if not parts:
        return ALLOW

    name = _basename_hit(parts[-1])
    if name is not None:
        return Verdict(True, f"受保护文件 {name}")

    directory = _dir_hit(parts, write=write)
    if directory is not None:
        return Verdict(True, f"受保护目录 {directory}")

    if within_root and not _within_roots(parts, policy):
        return Verdict(True, "超出工作区范围")
    return ALLOW


def file_patterns(name: str) -> tuple[str, ...]:
    return (name, f"**/{name}", f"*/{name}")


def dir_glob_patterns(name: str) -> tuple[str, ...]:
    return (f"{name}/**", f"**/{name}/**", f"{name}", f"**/{name}")
