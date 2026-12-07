from __future__ import annotations

import shutil
import sqlite3
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import devops_agent.config.store as cs
from devops_agent import config as cfg
from devops_agent.app import create_app
from devops_agent.config.store import health, schema, store
from devops_agent.conversation.ports import EchoRuntime

_GARBAGE = b"not a sqlite database"


@pytest.fixture
def conf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    target = tmp_path / "config"
    target.mkdir()
    shutil.copy(cfg.config_dir() / "policy.yaml", target / "policy.yaml")
    monkeypatch.setenv(cfg.CONFIG_DIR_ENV, str(target))
    monkeypatch.setenv(cs.MODE_ENV, "db")
    monkeypatch.setenv(cs.CONFIG_DB_ENV, str(tmp_path / "config.db"))
    cfg.clear_cache()
    cs.invalidate()
    health.reset()
    try:
        yield target
    finally:
        cfg.clear_cache()
        cs.invalidate()
        health.reset()


def _corrupt_db() -> None:
    Path(cfg.config_dir()).parent.joinpath("config.db").write_bytes(_GARBAGE)


def test_corrupt_db_degrades_to_defaults(conf: Path) -> None:
    _corrupt_db()
    snapshot = cs.resolved("input")
    assert snapshot.values["max_references"] == cfg.InputPolicy().max_references
    assert snapshot.version == 0

    status = health.snapshot()
    assert status["degraded"] is True
    assert "DatabaseError" in status["error"]
    assert status["layers"]["db"]["failures"] >= 1


def test_corrupt_db_does_not_block_app_startup(conf: Path) -> None:
    _corrupt_db()
    app = create_app(runtime=EchoRuntime())
    client = TestClient(app, raise_server_exceptions=False)

    assert client.get("/api/config/input").status_code == 200
    payload = client.get("/health").json()
    assert payload["status"] == "ok"
    assert payload["config"]["degraded"] is True
    assert payload["config"]["mode"] == "db"


def test_corrupt_db_rejects_writes_and_audit(conf: Path) -> None:
    _corrupt_db()
    with pytest.raises(cs.ConfigUnavailable):
        cs.patch("input", {"max_references": 9})
    with pytest.raises(cs.ConfigUnavailable):
        cs.audit("input")
    with pytest.raises(cs.ConfigUnavailable):
        cs.export_yaml("input")


def test_corrupt_db_api_returns_503(conf: Path) -> None:
    from fastapi import FastAPI

    from devops_agent.config.adapters.http import router

    _corrupt_db()
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/api/config/input/audit")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "config_unavailable"


def test_model_db_failure_is_recorded(conf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    import devops_agent.model.settings as model_settings

    resolve_mod = importlib.import_module("devops_agent.model.settings.resolve")

    def boom(_key: str) -> None:
        raise sqlite3.DatabaseError("file is not a database")

    monkeypatch.setattr(resolve_mod, "load_setting", boom)
    model_settings.invalidate()
    resolved = model_settings.resolve(stored=model_settings.stored_defaults(force=True))
    assert resolved["model"].value is not None
    assert health.snapshot()["layers"]["model"]["failures"] >= 1


def test_concurrent_patches_get_monotonic_versions(conf: Path) -> None:
    patches = [
        {"fetch_timeout_seconds": 9.0},
        {"max_references": 9},
        {"max_redirects": 7},
        {"per_url_chars": 9000},
        {"min_chars": 500},
        {"min_total_chars": 1500},
        {"total_chars": 26000},
        {"total_ms": 9000},
        {"head_ratio": 0.6},
        {"max_file_bytes": 300_000},
    ]
    barrier = threading.Barrier(len(patches))

    def worker(item: dict[str, object]) -> int:
        barrier.wait()
        return cs.patch("input", item).version

    with ThreadPoolExecutor(max_workers=len(patches)) as pool:
        versions = sorted(pool.map(worker, patches))

    assert versions == list(range(1, len(patches) + 1))
    assert cs.resolved("input").version == len(patches)
    assert len({entry["version"] for entry in cs.audit("input", 50)}) == len(patches)


def test_conflict_is_raised_inside_transaction(conf: Path) -> None:
    cs.patch("input", {"max_references": 7})
    with pytest.raises(cs.ConfigConflict) as caught:
        cs.patch("input", {"max_references": 8}, expected=99)
    assert caught.value.version == 1


def test_drift_clears_after_reconfirming_new_default(conf: Path) -> None:
    cs.patch("health", {"latency_baseline_ms": 4000})
    with schema.connect() as conn:
        conn.execute(
            """UPDATE config_entries SET default_at_write='3000'
               WHERE domain='health' AND key='latency_baseline_ms'"""
        )
    cs.invalidate()
    assert cs.resolved("health").drifted == ["latency_baseline_ms"]

    cs.patch("health", {"latency_baseline_ms": 3500})
    assert cs.resolved("health").drifted == []


def test_reset_rejects_unknown_key(conf: Path) -> None:
    cs.patch("input", {"max_references": 9})
    with pytest.raises(cs.InvalidConfig, match="未知配置键"):
        cs.reset("input", ["max_referances"])
    assert cs.resolved("input").values["max_references"] == 9


def test_persisted_reflects_actual_write(conf: Path) -> None:
    assert cs.patch("input", {"fetch_timeout_seconds": 5.0}).persisted is False
    assert cs.patch("input", {"max_references": 8}).persisted is True
    assert cs.reset("input", ["max_references"]).persisted is True

    assert cs.reset("input", all_=True).persisted is False


def test_index_opens_one_connection(conf: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    cs.patch("input", {"max_references": 9})
    calls = {"n": 0}
    original = schema.connect

    def spy(*args: object, **kwargs: object) -> Iterator[sqlite3.Connection]:
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(schema, "connect", spy)
    cs.index()
    assert calls["n"] == 1


def test_invalid_mode_is_rejected(conf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cs.MODE_ENV, "dbb")
    with pytest.raises(ValueError, match="不合法"):
        cs.mode()


def test_policy_file_is_read_as_root(conf: Path) -> None:
    (conf / "policy.yaml").write_text(
        "meta:\n  note: x\nconfirm:\n  display_limit: 1234\n", encoding="utf-8"
    )
    cs.invalidate()
    assert cs.resolved("policy").values["confirm"]["display_limit"] == 1234


def test_health_reports_effective_model_not_just_env(
    conf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from devops_agent.conversation.runtime.bootstrap import describe_runtime
    from devops_agent.model.settings import file_store

    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "env-model")
    file_store.save({"model": "file-model"})

    class _NotEcho:
        pass

    assert describe_runtime(_NotEcho()).get("model") == "file-model"  # type: ignore[arg-type]


def test_export_uses_file_layout_for_root_domain(conf: Path) -> None:
    text = cs.export_yaml("policy")
    body = [line for line in text.splitlines() if not line.startswith("#")]
    assert body == ["{}"]
    assert "policy:" not in text


def test_unknown_domain_still_raises(conf: Path) -> None:
    with pytest.raises(store.UnknownDomain):
        cs.resolved("nope")
