from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_openjudge_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_OPENJUDGE_DB_PATH", str(tmp_path / "openjudge.db"))
    monkeypatch.setenv("DEVOPS_AGENT_OPENJUDGE_OVERLAY", str(tmp_path / "openjudge-overlay"))


@pytest.fixture(autouse=True)
def _isolate_config_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from devops_agent.config.store import invalidate

    monkeypatch.setenv("DEVOPS_AGENT_CONFIG_DB", str(tmp_path / "config.db"))
    invalidate()
