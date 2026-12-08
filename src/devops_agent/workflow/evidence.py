from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.workflow.models import ArtifactRecord, WorkflowError
from devops_agent.workflow.service import WorkflowService


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def artifact_root() -> Path:
    return Path("workspace") / "artifacts"


class EvidenceWriter:
    def __init__(self, service: WorkflowService, root: Path | None = None) -> None:
        self._service = service
        self._root = root or artifact_root()

    def record_stage(
        self,
        run_id: str,
        stage_id: str,
        *,
        kind: str,
        payload: dict[str, Any],
        summary: str,
    ) -> ArtifactRecord | None:
        body = _canonical(payload)
        digest = _sha256(body)
        path = self._write(run_id, stage_id, kind, body)
        try:
            record = self._service.append_artifact(
                run_id, stage_id, kind, path=str(path), sha256=digest, summary=summary
            )
        except WorkflowError:
            return None
        if not record.path or not record.sha256:
            return None
        return record

    def _write(self, run_id: str, stage_id: str, kind: str, body: str) -> Path:
        target = self._root / _safe(run_id) / f"{_safe(stage_id)}-{_safe(kind)}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        return target


def _safe(text: str) -> str:
    cleaned = "".join(ch for ch in text if ch.isalnum() or ch in "-_")
    return cleaned or "unknown"


def stage_payload(
    *,
    run_id: str,
    stage_id: str,
    name: str,
    status: str,
    agent_key: str,
    output: str,
    error: str,
    ended_at: str | None,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "stage_id": stage_id,
        "name": name,
        "status": status,
        "agent_key": agent_key,
        "output": output,
        "error": error,
        "ended_at": ended_at or datetime.now(UTC).isoformat(),
    }
