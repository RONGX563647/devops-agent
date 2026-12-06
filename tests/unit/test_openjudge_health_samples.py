"""评测健康样本：批次通过率 × 权重，读不到就空（不能拖垮探针）。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from devops_agent.evaluation import store

_DB_ENV = "DEVOPS_AGENT_OPENJUDGE_DB_PATH"


def _use_db(monkeypatch: pytest.MonkeyPatch, path: Path) -> Path:
    monkeypatch.setenv(_DB_ENV, str(path))
    return path


def _weight(monkeypatch: pytest.MonkeyPatch, value: float) -> None:
    monkeypatch.setattr(
        "devops_agent.config.load_health",
        lambda: SimpleNamespace(source_weights={"openjudge": value}),
    )


def _seed_batch(path: Path, tracks: dict[str, object]) -> None:
    with store.connect(path) as conn:
        store.init_db(conn)
        store.insert_batch(
            conn,
            suite_sha="suite",
            plan_sha="plan",
            rubric_sha="rubric",
            prompt_sha="prompt",
            model="m",
            oj_version="0.2.5",
            config_id="cfg",
            started_at="2026-12-06T00:00:00+00:00",
            finished_at="2026-12-06T00:01:00+00:00",
            verdict="pass",
            summary={"tracks": tracks},
        )


def test_missing_batches_returns_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_db(monkeypatch, tmp_path / "oj.db")
    _weight(monkeypatch, 0.7)
    assert store.machine_samples() == []


def test_zero_weight_skips_the_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """权重为 0 表示该维度关闭：连库都不应该打开。"""
    _use_db(monkeypatch, tmp_path / "never-created.db")
    _weight(monkeypatch, 0.0)
    assert store.machine_samples() == []
    assert not (tmp_path / "never-created.db").exists()


def test_track_pass_rates_are_returned_with_weight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _use_db(monkeypatch, tmp_path / "oj.db")
    _weight(monkeypatch, 0.7)
    _seed_batch(path, {"MT": {"pass_rate": 0.75}, "CP": {"pass_rate": 0.5}})
    assert sorted(store.machine_samples()) == [(0.5, 0.7), (0.75, 0.7)]


def test_corrupt_database_does_not_raise(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _use_db(monkeypatch, tmp_path / "broken.db")
    path.write_bytes(b"not a database")
    _weight(monkeypatch, 0.7)
    assert store.machine_samples() == []
