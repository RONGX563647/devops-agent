"""配置 CLI 与新增读接口：doctor / tree / env / resolved。"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from devops_agent import config as cfg
from devops_agent.app import app
from devops_agent.config import __main__ as cli
from devops_agent.config import store as config_store

client = TestClient(app)


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    target = tmp_path / "config"
    shutil.copytree(cfg.config_dir(), target)
    monkeypatch.setenv(cfg.CONFIG_DIR_ENV, str(target))
    monkeypatch.setenv(cfg.CONFIG_DB_ENV, str(tmp_path / "config.db"))
    cfg.clear_cache()
    config_store.invalidate()
    try:
        yield target
    finally:
        cfg.clear_cache()
        config_store.invalidate()


def test_config_tree_lists_classes(isolated: Path) -> None:
    body = client.get("/api/config/tree").json()
    assert body["by_class"]["runtime"] > 0
    assert "reviewed" in body["by_class"]
    assert body["rows"]


def test_config_env_endpoint_masks_secrets(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-not-in-response")
    body = client.get("/api/config/env").json()
    assert body["declared"] > 0
    assert all("sk-not-in-response" not in json.dumps(row) for row in body["env"])


def test_config_resolved_reports_single_key(isolated: Path) -> None:
    body = client.get("/api/config/resolved", params={"key": "sandbox.mode"}).json()
    assert body["key"] == "sandbox.mode"
    assert body["class"] == "runtime"


def test_config_resolved_rejects_unknown_key(isolated: Path) -> None:
    assert client.get("/api/config/resolved", params={"key": "no.such.key"}).status_code == 404


def test_domain_payload_carries_class_and_owner(isolated: Path) -> None:
    body = client.get("/api/config/sandbox").json()
    assert body["class"] == "runtime"
    assert body["owner"] == "execution"
    assert body["writable_via"] == "/api/config/sandbox"


def test_domain_index_carries_classes(isolated: Path) -> None:
    body = client.get("/api/config").json()
    assert body["classes"]["policy"] == "reviewed"


def test_cli_doctor_prints_table(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "sandbox.mode" in out


def test_cli_doctor_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["doctor", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["rows"]
    assert "by_class" in payload


def test_cli_export_round_trips(isolated: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config_store.patch("sandbox", {"ttl_seconds": 1234})
    assert cli.main(["export", "sandbox"]) == 0
    out = capsys.readouterr().out
    assert "ttl_seconds" in out
