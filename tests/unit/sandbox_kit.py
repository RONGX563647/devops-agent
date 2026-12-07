from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

SH = shutil.which("sh") or "sh"


class Shell:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.writes: list[str] = []

    async def exec_shell(
        self, argv: list[str], *, cwd: str | None = None, timeout: float | None = None
    ) -> Any:
        args = list(argv)
        if args and args[0] == "/bin/sh":
            args[0] = SH
        self.calls.append(args)
        done = subprocess.run(  # noqa: S603 - 参数由测试自己拼，无 shell=True
            args,
            cwd=cwd,
            capture_output=True,
            timeout=timeout or 120,
            check=False,
        )
        return SimpleNamespace(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr)

    async def write_file(self, path: str, data: bytes) -> None:
        self.writes.append(path)
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    async def read_file(self, path: str) -> bytes:
        return Path(path).read_bytes()

    def ran(self, needle: str) -> bool:
        return any(needle in " ".join(call) for call in self.calls)


def git(root: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603 - 同上
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def make_repo(root: Path, *, extra: dict[str, str] | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    git(root, "config", "user.email", "host@local")
    git(root, "config", "user.name", "host")
    (root / "README.md").write_text("seed\n", encoding="utf-8")
    for name, body in (extra or {}).items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root


def posix(path: Path) -> str:
    return path.as_posix()
