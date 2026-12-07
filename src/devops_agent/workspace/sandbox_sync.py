from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.workspace import sandbox_transfer as transfer

TRUNCATE_BYTES = 2 * 1024 * 1024

_PATCH = "/tmp/sync.patch"


_ADD = ("add", "-A")


def patch_name(
    reason: str, session_id: str, stamp: str | None = None, *, partial: bool = False
) -> str:
    when = stamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    tag = _short(session_id)
    suffix = ".patch.partial" if partial else ".patch"
    return f"{reason or 'sync'}-{tag}-{when}{suffix}"


def _short(session_id: str) -> str:
    clean = "".join(ch for ch in session_id if ch.isalnum())[:12]
    return clean or "nosession"


async def sync_out(
    backend: Any,
    *,
    workdir: str,
    artifacts: Path,
    reason: str,
    session_id: str,
    max_bytes: int,
    timeout: float,
) -> dict[str, object]:
    if not await _is_repo(backend, workdir):
        return _empty("sandbox_history_unavailable")
    if not await _has_head(backend, workdir):
        return _empty("sandbox_history_unavailable")

    await transfer.run(backend, ["git", "-C", workdir, *_ADD])
    has_diff = await transfer.run(
        backend,
        ["/bin/sh", "-c", f"git -C {workdir} diff --cached --quiet HEAD; echo $?"],
    )
    if has_diff.strip() not in ("1",):
        return _empty("")

    stat = await transfer.run(backend, ["git", "-C", workdir, "diff", "--cached", "--stat", "HEAD"])
    await transfer.run(
        backend,
        [
            "/bin/sh",
            "-c",
            f"git -C {workdir} diff --binary --cached HEAD > {_PATCH}.tmp"
            f" && mv {_PATCH}.tmp {_PATCH}",
        ],
        timeout=timeout,
    )
    size = int((await transfer.run(backend, ["/bin/sh", "-c", f"wc -c < {_PATCH}"])).strip() or 0)
    truncated = size > max_bytes
    if truncated:
        keep = min(TRUNCATE_BYTES, max_bytes)
        await transfer.run(
            backend,
            [
                "/bin/sh",
                "-c",
                f"head -c {keep} {_PATCH} > {_PATCH}.tmp && mv {_PATCH}.tmp {_PATCH}",
            ],
        )

    artifacts.mkdir(parents=True, exist_ok=True)
    target = artifacts / patch_name(reason, session_id, partial=truncated)
    staging = target.with_name(f"{target.name}.tmp")
    await transfer.pull_file(backend, _PATCH, staging)
    if truncated:
        _prepend_stat(staging, stat)
    staging.replace(target)

    committed = await _commit(backend, workdir, session_id)
    await transfer.run(backend, ["/bin/sh", "-c", f"rm -f {_PATCH}"])
    return {
        "path": str(target),
        "bytes": target.stat().st_size,
        "truncated": truncated,
        "committed": committed,
    }


def _prepend_stat(patch: Path, stat: str) -> None:
    body = patch.read_bytes()
    header = f"# truncated: stat follows\n{stat}\n".encode()
    patch.write_bytes(header + body)


def _empty(code: str) -> dict[str, object]:
    return {"path": "", "bytes": 0, "truncated": False, "committed": False, "code": code}


async def _is_repo(backend: Any, workdir: str) -> bool:
    out = await transfer.run(
        backend, ["/bin/sh", "-c", f"git -C {workdir} rev-parse --git-dir >/dev/null 2>&1; echo $?"]
    )
    return out.strip() == "0"


async def _has_head(backend: Any, workdir: str) -> bool:
    out = await transfer.run(
        backend,
        ["/bin/sh", "-c", f"git -C {workdir} rev-parse --verify HEAD >/dev/null 2>&1; echo $?"],
    )
    return out.strip() == "0"


async def _commit(backend: Any, workdir: str, session_id: str) -> bool:
    message = f"agent: session {session_id} turn"
    try:
        await transfer.run(
            backend,
            [
                "git",
                "-C",
                workdir,
                "-c",
                "user.name=devops-agent",
                "-c",
                "user.email=agent@local",
                "commit",
                "-q",
                "-m",
                message,
            ],
        )
    except transfer.SandboxTransferError:
        return False
    return True


__all__ = ["TRUNCATE_BYTES", "patch_name", "sync_out"]
