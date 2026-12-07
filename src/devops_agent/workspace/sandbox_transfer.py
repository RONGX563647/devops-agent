from __future__ import annotations

from pathlib import Path
from typing import Any

CHUNK = 1 << 20


class SandboxTransferError(RuntimeError):
    def __init__(self, command: str, exit_code: int, stderr: str) -> None:
        self.command = command
        self.exit_code = exit_code
        self.stderr = stderr
        body = stderr.strip() or f"exit {exit_code}"
        super().__init__(f"{command}: {body}")


async def run(
    backend: Any, argv: list[str], *, cwd: str | None = None, timeout: float | None = None
) -> str:
    result = await backend.exec_shell(argv, cwd=cwd, timeout=timeout)
    code = int(getattr(result, "exit_code", 0) or 0)
    stdout = _text(getattr(result, "stdout", b""))
    if code != 0:
        raise SandboxTransferError(" ".join(argv), code, _text(getattr(result, "stderr", b"")))
    return stdout


def _text(raw: Any) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw or "")


async def push_file(backend: Any, local: Path, remote: str) -> int:
    parts: list[str] = []
    size = 0
    with local.open("rb") as handle:
        for index, chunk in enumerate(iter(lambda: handle.read(CHUNK), b"")):
            part = f"{remote}.part.{index:04d}"
            await backend.write_file(part, chunk)
            parts.append(part)
            size += len(chunk)
    if not parts:
        await backend.write_file(remote, b"")
        return 0
    listed = " ".join(parts)
    await run(backend, ["/bin/sh", "-c", f"cat {listed} > {remote} && rm -f {listed}"])
    return size


async def pull_file(backend: Any, remote: str, local: Path) -> int:
    await run(backend, ["/bin/sh", "-c", f"rm -f {remote}.part.*"])
    await run(backend, ["split", "-b", str(CHUNK), "-d", "-a", "6", remote, f"{remote}.part."])
    listing = await run(backend, ["/bin/sh", "-c", f"ls {remote}.part.* | sort"])
    size = 0
    with local.open("wb") as out:
        for name in listing.split():
            data = await backend.read_file(name)
            out.write(data)
            size += len(data)
    await run(backend, ["/bin/sh", "-c", f"rm -f {remote}.part.*"])
    return size


__all__ = ["CHUNK", "SandboxTransferError", "pull_file", "push_file", "run"]
