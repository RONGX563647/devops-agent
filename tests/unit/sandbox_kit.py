"""沙箱测试工具：一个「本机替身沙箱」+ 造仓库的小函数。

`Shell` 把 `exec_shell` 直接跑在本机 `sh` 上、`read_file` / `write_file` 直接
读写文件。于是 git / split / head 都是**真的**，测的是真实的分块拼接与分支行为，
而不是「mock 被调用了几次」。

代价是依赖 PATH 里的 POSIX 工具（Git for Windows 自带）。换来的是能钉住三个用
mock 永远发现不了的坑：分块顺序、`_fetch` 的 upstream 取错分支、空仓重播的
`rm -rf`。前两个都已在这套测试里抓到过真 bug。

模块名不以 `test_` 开头，pytest 不会收集它。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

SH = shutil.which("sh") or "sh"


class Shell:
    """本机替身沙箱：命令真跑，文件真写。"""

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
    """跑一次 git 并返回 stdout（失败即抛，测试里不需要容错）。"""
    done = subprocess.run(  # noqa: S603 - 同上
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def make_repo(root: Path, *, extra: dict[str, str] | None = None) -> Path:
    """建一个有初始提交的真仓库（宿主侧）。"""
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
    """`sh` 认正斜杠；Windows 的反斜杠在单引号脚本里是转义符。"""
    return path.as_posix()
