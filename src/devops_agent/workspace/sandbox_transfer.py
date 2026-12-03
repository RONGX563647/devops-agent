"""沙箱与宿主之间的分块传输（SPEC-0026 §6.2）。

为什么不一次 `write_file` 写完：`read_file` / `write_file` 都是单次 RPC，
gRPC 默认消息上限常见为 4 MiB —— 假设 64 MiB 能一次写完，只会在真实仓库上
得到一个「看起来成功、内容被截断」的沙箱。所以固定 1 MiB 分块，在沙箱内 `cat`
合并、`split` 切分，宿主侧永远不把整包读进内存。

本模块只做字节搬运与「失败要带出 stderr」，不认识 git，也不决定路径。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# 1 MiB：远低于常见 RPC 上限，又不至于让分块数爆炸（64 MiB → 64 块）
CHUNK = 1 << 20


class SandboxTransferError(RuntimeError):
    """沙箱侧命令非零退出；`stderr` 原样保留，用于区分「缺 git」与「权限不足」。"""

    def __init__(self, command: str, exit_code: int, stderr: str) -> None:
        self.command = command
        self.exit_code = exit_code
        self.stderr = stderr
        body = stderr.strip() or f"exit {exit_code}"
        super().__init__(f"{command}: {body}")


async def run(
    backend: Any, argv: list[str], *, cwd: str | None = None, timeout: float | None = None
) -> str:
    """在沙箱内执行命令并返回 stdout 文本；非零退出抛 `SandboxTransferError`。"""
    result = await backend.exec_shell(argv, cwd=cwd, timeout=timeout)
    code = int(getattr(result, "exit_code", 0) or 0)
    stdout = _text(getattr(result, "stdout", b""))
    if code != 0:
        raise SandboxTransferError(" ".join(argv), code, _text(getattr(result, "stderr", b"")))
    return stdout


def _text(raw: Any) -> str:
    """`ExecResult.stdout` 是 bytes；测试替身可能直接给 str。"""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw or "")


async def push_file(backend: Any, local: Path, remote: str) -> int:
    """把本地文件分块推进沙箱；返回字节数。

    合并在沙箱内完成（`cat parts > remote`），避免把整包读回宿主内存；
    任一分块失败都会留下 `remote.part.*`，调用方负责清理（下次覆盖写无害）。
    """
    parts: list[str] = []
    size = 0
    with local.open("rb") as handle:
        for index, chunk in enumerate(iter(lambda: handle.read(CHUNK), b"")):
            part = f"{remote}.part.{index:04d}"
            await backend.write_file(part, chunk)
            parts.append(part)
            size += len(chunk)
    if not parts:
        # 空文件：仍要落一个空的目标，否则后续 `git clone` 会抱怨文件不存在
        await backend.write_file(remote, b"")
        return 0
    listed = " ".join(parts)
    await run(backend, ["/bin/sh", "-c", f"cat {listed} > {remote} && rm -f {listed}"])
    return size


async def pull_file(backend: Any, remote: str, local: Path) -> int:
    """把沙箱文件分块读回宿主；返回字节数。

    `split` 的 `-d` 是数字后缀、`-a` 固定宽度：不带宽度时 `part.9` 与 `part.10`
    的字典序会错位，拼出来的文件就此损坏（这种 bug 只在 >10 块时出现）。
    """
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
