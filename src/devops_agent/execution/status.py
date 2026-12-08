from __future__ import annotations

from datetime import datetime
from pathlib import Path

from devops_agent.execution.failures import code_of, detail_of, hint_for
from devops_agent.execution.pool import Entry, SandboxPool
from devops_agent.execution.target import ExecutionTarget, isolation_of

_BOOTSTRAP_SLOW_MS = 30_000


class StatusReporter:
    def __init__(self, pool: SandboxPool, requested_mode: str, required: bool) -> None:
        self.pool = pool
        self.requested_mode = requested_mode
        self.required = required
        self.primary_host: str | None = None

    def report(self, host_workdir: str | Path | None = None) -> dict[str, object]:
        if host_workdir is not None:
            return self._status_of(host_workdir)
        entries = self.pool.entries()
        primary = self._primary_entry(entries)
        payload = self._base_status(primary, len(entries))
        payload["workspaces"] = [self._entry_payload(entry) for entry in entries]
        return payload

    def _status_of(self, host_workdir: str | Path) -> dict[str, object]:
        host = str(Path(host_workdir).expanduser().resolve())
        entry = self.pool.entry_for(host)
        payload = self._base_status(entry, len(self.pool.entries()))
        failure = self.pool.failure_of(host)
        if entry is None and failure is not None:
            payload.update(self._failure_status(failure.code, failure.message))
            payload["state"] = "failed"
            payload["degraded"] = True
        elif entry is None:
            payload["state"] = "unknown"
        payload["workspaces"] = [self._entry_payload(entry)] if entry is not None else []
        return payload

    def _base_status(self, primary: Entry | None, count: int) -> dict[str, object]:
        target = primary.target if primary is not None else None
        effective = self._effective_mode(target, count)
        reason = target.degraded_reason if target is not None else ""
        state = self._aggregate_state()
        code, message, hint, retryable = self._failure_fields(reason)
        init_ms = target.init_ms if target is not None else 0
        payload: dict[str, object] = {
            "requested": self.requested_mode,
            "mode": self.requested_mode,
            "effective": effective,
            "provider": effective,
            "isolation": self._isolation_for(effective),
            "state": state,
            "required": self.required,
            "degraded": bool(reason) or state == "failed",
            "reason": reason,
            "code": code,
            "message": message,
            "hint": hint,
            "retryable": retryable,
            "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "image": self._image_for(effective),
            "containers": count,
            "reused": None,
            "progress": self.pool.progress(),
            "workspaces": [],
        }
        payload.update(self._target_scalars(target))
        payload["bootstrap_skipped"] = self._bootstrap_skipped(effective, init_ms)
        return payload

    @staticmethod
    def _effective_mode(target: ExecutionTarget | None, count: int) -> str:
        if target is not None:
            return target.mode
        return "local" if count == 0 else "mixed"

    @staticmethod
    def _isolation_for(effective: str) -> str:
        return "none" if effective == "mixed" else isolation_of(effective)

    def _failure_fields(self, reason: str) -> tuple[str, str, str, bool]:
        if reason:
            code = code_of(reason)
            message = detail_of(reason)
        else:
            failures = self.pool.failures()
            failure = failures[0] if failures else None
            code = failure.code if failure else ""
            message = failure.message if failure else ""
        hint, retryable = hint_for(code)
        return code, message, hint, retryable

    @staticmethod
    def _target_scalars(target: ExecutionTarget | None) -> dict[str, object]:
        if target is None:
            return {
                "workspace_id": "",
                "sandbox_id": "",
                "host_workdir": "",
                "tool_workdir": "",
                "init_ms": 0,
            }
        return {
            "workspace_id": getattr(target.workspace, "workspace_id", ""),
            "sandbox_id": target.sandbox_id,
            "host_workdir": str(target.host_workdir),
            "tool_workdir": target.tool_workdir,
            "init_ms": target.init_ms,
        }

    def _failure_status(self, code: str, message: str) -> dict[str, object]:
        hint, retryable = hint_for(code)
        return {
            "code": code,
            "message": message,
            "hint": hint,
            "retryable": retryable,
            "effective": "local",
            "provider": "local",
            "isolation": "none",
            "degraded": True,
            "reason": f"{code}: {message}" if message else code,
        }

    def _entry_payload(self, entry: Entry) -> dict[str, object]:
        target = entry.target
        reason = target.degraded_reason
        code = code_of(reason) if reason else ""
        hint, retryable = hint_for(code)
        return {
            "host_workdir": str(target.host_workdir),
            "effective": target.mode,
            "isolation": isolation_of(target.mode),
            "state": "degraded" if reason else "ready",
            "degraded": bool(reason),
            "code": code,
            "message": detail_of(reason),
            "hint": hint,
            "retryable": retryable,
            "init_ms": target.init_ms,
            "sandbox_id": target.sandbox_id,
        }

    def _primary_entry(self, entries: list[Entry]) -> Entry | None:
        if self.primary_host is not None:
            for entry in entries:
                if str(entry.target.host_workdir) == self.primary_host:
                    return entry
        return entries[0] if len(entries) == 1 else None

    def _aggregate_state(self) -> str:
        if self.pool.failures():
            return "failed"
        if any(entry.target.degraded_reason for entry in self.pool.entries()):
            return "degraded"
        if self.pool.entries():
            return "ready"
        if self.pool.progress().get("stage") in ("probing", "initializing"):
            return "checking"
        return "unknown"

    def _image_for(self, effective: str) -> str:
        if effective == "docker":
            return self.pool.policy.docker.base_image
        if effective == "opensandbox":
            return self.pool.policy.opensandbox.image
        return ""

    @staticmethod
    def _bootstrap_skipped(effective: str, init_ms: int) -> bool | None:
        if effective != "opensandbox" or init_ms <= 0:
            return None
        return init_ms < _BOOTSTRAP_SLOW_MS


__all__ = ["StatusReporter"]
