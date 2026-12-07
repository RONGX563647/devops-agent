from __future__ import annotations

import json
from pathlib import Path

from devops_agent.storage import repository as repo

_ALLOWED = ("net", "prefetch", "fallback")


class WebAccessLog:
    def __init__(self) -> None:
        self._fields: dict[str, object] = {}

    def note(self, **fields: object) -> None:
        for key, value in fields.items():
            if key in _ALLOWED:
                self._fields[key] = value

    def flush(self, db_path: Path, run_id: int) -> None:
        if not self._fields:
            return
        payload = json.dumps(self._fields, ensure_ascii=False)
        with repo.connect(db_path) as conn:
            repo.set_run_web_access(conn, run_id, payload)
