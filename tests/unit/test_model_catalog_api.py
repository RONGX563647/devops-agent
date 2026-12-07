from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from devops_agent import config as cfg
from devops_agent.app import app
from devops_agent.model import settings as ms
from devops_agent.model.catalog import reset_catalog
from devops_agent.storage import repository as repo

client = TestClient(app)


DASHSCOPE_KEY = "sk-bailian-7f3c9a1e5d2b"
GEMINI_KEY = "AIzaSy-b8e1d4c7a0f3"


PROVIDERS = """
providers:
  - id: dashscope
    kind: dashscope_chat
    label: 百炼
    base_url: https://dashscope.aliyuncs.com/compatible-mode/v1
    api_key: env:TEST_DASHSCOPE_KEY
    discover: manual
    models:
      - name: qwen-flash
      - name: qwen-plus
  - id: gemini
    kind: gemini_chat
    label: Google
    base_url: https://generativelanguage.googleapis.com
    api_key: env:TEST_GEMINI_KEY
    discover: off
  - id: nokey
    kind: openai_chat
    label: 未配 key 的网关
    base_url: https://gw.example.com/v1
    api_key: env:TEST_ABSENT_KEY
    discover: off
"""


def _rewrite(directory: Path, text: str) -> None:
    (directory / "providers.yaml").write_text(text, encoding="utf-8")
    cfg.clear_cache()
    ms.invalidate()
    reset_catalog()


@pytest.fixture
def gateways(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    config_copy = tmp_path / "config"
    shutil.copytree(cfg.config_dir(), config_copy)
    for leftover in ("model.local.yaml", "models.local.yaml"):
        (config_copy / leftover).unlink(missing_ok=True)
    (config_copy / "providers.yaml").write_text(PROVIDERS, encoding="utf-8")

    monkeypatch.setenv(cfg.CONFIG_DIR_ENV, str(config_copy))

    monkeypatch.setenv(cfg.CONFIG_DB_ENV, str(tmp_path / "config.db"))
    monkeypatch.setenv(repo.DB_PATH_ENV, str(tmp_path / "catalog.db"))
    monkeypatch.setenv("TEST_DASHSCOPE_KEY", DASHSCOPE_KEY)
    monkeypatch.setenv("TEST_GEMINI_KEY", GEMINI_KEY)
    monkeypatch.delenv("TEST_ABSENT_KEY", raising=False)

    monkeypatch.delenv(ms.MODEL_ENV, raising=False)

    cfg.clear_cache()
    ms.invalidate()
    reset_catalog()
    app.state.sessions = None
    app.state.sessions_base = None
    try:
        yield config_copy
    finally:
        app.state.sessions = None
        app.state.sessions_base = None
        cfg.clear_cache()
        ms.invalidate()
        reset_catalog()


def _text(resp: object) -> str:
    return json.dumps(resp.json(), ensure_ascii=False)  # type: ignore[attr-defined]


def test_providers_payload_never_leaks_credentials(gateways: Path) -> None:
    resp = client.get("/api/providers")
    assert resp.status_code == 200
    body = resp.json()
    assert [item["id"] for item in body["items"]] == ["dashscope", "gemini", "nokey"]
    assert body["anonymous"] is False
    assert body["default"] == "dashscope"

    text = _text(resp)
    for secret in (DASHSCOPE_KEY, GEMINI_KEY):
        assert secret not in text
        assert secret[-6:] not in text

    assert "compatible-mode" not in text
    dashscope = body["items"][0]
    assert dashscope["base_url_host"] == "dashscope.aliyuncs.com"
    assert dashscope["has_key"] is True
    assert len(dashscope["key_fingerprint"]) == 8
    assert set(dashscope["key_fingerprint"]) <= set("0123456789abcdef")

    assert body["items"][2]["has_key"] is False
    assert body["items"][2]["key_fingerprint"] == ""


def test_key_fingerprint_stable_then_changes(gateways: Path) -> None:
    before = client.get("/api/providers").json()["items"]

    same_key = PROVIDERS.replace("api_key: env:TEST_GEMINI_KEY", "api_key: env:TEST_DASHSCOPE_KEY")
    _rewrite(gateways, same_key)
    shared = client.get("/api/providers").json()["items"]
    assert (
        shared[0]["key_fingerprint"] == shared[1]["key_fingerprint"] == before[0]["key_fingerprint"]
    )

    changed = same_key.replace("api_key: env:TEST_DASHSCOPE_KEY", "api_key: env:TEST_GEMINI_KEY")
    _rewrite(gateways, changed)
    after = client.get("/api/providers").json()["items"]
    assert after[0]["key_fingerprint"] != before[0]["key_fingerprint"]
    assert after[0]["base_url_host"] == before[0]["base_url_host"]


def test_schema_caps_max_tokens(gateways: Path) -> None:
    resp = client.patch(
        "/api/model-config",
        json={"patch": {"provider": "dashscope", "model": "qwen-flash", "max_tokens": 99_999}},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["code"] == "invalid_model_config"
    assert detail["field"] == "max_tokens"

    assert "32768" in detail["reason"]
    assert detail["bounds"]["kind"] == "int"

    ok = client.patch(
        "/api/model-config",
        json={"patch": {"provider": "dashscope", "model": "qwen-flash", "max_tokens": 32_768}},
    )
    assert ok.status_code == 200
    assert ok.json()["effective"]["max_tokens"] == 32_768


def test_bounds_still_win_over_schema(gateways: Path) -> None:
    resp = client.patch(
        "/api/model-config",
        json={
            "patch": {
                "provider": "dashscope",
                "model": "qwen-flash",
                "context_auto": False,
                "context_size": 4096,
            }
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["field"] == "context_size"
    assert detail["bounds"]["min"] == 8192


def test_context_auto_ignores_hand_typed_window(gateways: Path) -> None:
    body = client.patch(
        "/api/model-config",
        json={"patch": {"provider": "dashscope", "model": "qwen-flash", "context_size": 65_536}},
    ).json()
    assert body["effective"]["context_size"] == 1_000_000
    assert body["sources"]["context_size"] == "card"
    assert body["catalog"]["current"]["context_source"] == "card"


def test_unknown_provider_rejected_by_registry(gateways: Path) -> None:
    resp = client.patch("/api/model-config", json={"patch": {"provider": "ghost"}})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["field"] == "provider"
    assert "ghost" in detail["reason"]


def test_unmatched_model_warns_instead_of_failing(gateways: Path) -> None:
    resp = client.patch(
        "/api/model-config",
        json={"patch": {"provider": "dashscope", "model": "qwen-max-latest"}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert any("未在内置卡中找到" in item for item in body["warnings"])
    assert body["catalog"]["current"]["matched_by"] == "none"


def test_health_reports_provider_catalog_and_missing_key(gateways: Path) -> None:
    model = client.get("/health").json()["model"]

    assert model["provider"] == "dashscope"
    assert model["kind"] == "dashscope_chat"
    assert model["catalog"]["providers"] == 3
    assert model["catalog"]["missing_key"] == ["nokey"]
    assert model["catalog"]["enabled"] is True
    assert model["catalog"]["anonymous"] is False


def test_missing_key_does_not_block_others(gateways: Path) -> None:
    listed = client.get("/api/providers").json()["items"]
    assert [item["id"] for item in listed if not item["has_key"]] == ["nokey"]
    assert client.get("/health").json()["model"]["catalog"]["missing_key"] == ["nokey"]

    client.patch(
        "/api/model-config",
        json={"patch": {"provider": "dashscope", "model": "qwen-flash"}},
    )
    body = client.get("/api/model-config").json()
    assert body["effective"]["context_size"] == 1_000_000
    assert body["catalog"]["current"]["status"] == "active"


def test_model_config_exposes_catalog_block(gateways: Path) -> None:
    client.patch(
        "/api/model-config",
        json={"patch": {"provider": "dashscope", "model": "qwen-flash"}},
    )
    body = client.get("/api/model-config").json()
    catalog = body["catalog"]
    assert catalog["providers_configured"] == 3
    assert catalog["provider"] == "dashscope"
    assert catalog["current"]["matched_by"] == "exact"

    assert catalog["current"]["context_source"] == "card"

    assert catalog["current"]["card_may_be_stale"] is True
    assert body["derived"]["context_source"] == "card"
    assert body["derived"]["context_uncalibrated"] is False


def test_context_auto_defaults_true_when_registry_present(gateways: Path) -> None:
    body = client.get("/api/model-config").json()
    assert body["effective"]["context_auto"] is True
    assert body["sources"]["context_auto"] == "framework-default"


def test_manual_provider_lists_without_upstream(gateways: Path) -> None:
    resp = client.get("/api/providers/dashscope/models")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == "ok"
    assert body["total"] == 2
    item = next(item for item in body["items"] if item["id"] == "qwen-flash")

    assert item["context_size"] == 1_000_000
    assert item["matched_by"] == "exact"


def test_off_provider_lists_builtin_cards_and_refresh_is_not_error(gateways: Path) -> None:
    body = client.get("/api/providers/gemini/models").json()
    assert body["code"] == "ok"
    assert body["total"] > 0
    assert client.post("/api/providers/gemini/models/refresh").status_code == 200


def test_unknown_provider_404_lists_available(gateways: Path) -> None:
    resp = client.get("/api/providers/ghost/models")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["code"] == "unknown_provider"

    assert detail["available"] == ["dashscope", "gemini", "nokey"]


def test_model_id_path_parameter_is_not_truncated(gateways: Path) -> None:
    resp = client.get("/api/providers/gemini/models/models/gemini-2.5-pro")
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "gemini"
    assert body["model"] == "models/gemini-2.5-pro"
    assert body["capability"]["context_size"] > 0


def test_models_endpoint_aggregates_all_gateways(gateways: Path) -> None:
    body = client.get("/api/models").json()
    assert [item["id"] for item in body["providers"]] == ["dashscope", "gemini", "nokey"]
    assert all(item["code"] == "ok" for item in body["providers"])
    assert any(
        item["model"] == "qwen-flash" and item["provider"] == "dashscope" for item in body["items"]
    )
    assert body["default"]["provider"] == "dashscope"
    assert body["truncated"] is False


def test_models_endpoint_filters_by_query(gateways: Path) -> None:
    body = client.get("/api/models?q=qwen").json()
    assert {item["model"] for item in body["items"]} == {"qwen-flash", "qwen-plus"}


def test_provider_only_patch_rejects_model_missing_in_new_gateway(gateways: Path) -> None:
    assert (
        client.patch("/api/model-config", json={"patch": {"model": "qwen-flash"}}).status_code
        == 200
    )
    resp = client.patch("/api/model-config", json={"patch": {"provider": "gemini"}})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["code"] == "model_not_in_provider"
    assert detail["model"] == "qwen-flash"
    assert detail["available"]


def test_preview_computes_derived_without_writing(gateways: Path) -> None:
    target = gateways / "model.local.yaml"
    before = target.read_bytes() if target.exists() else b""
    body = client.post(
        "/api/model-config/preview",
        json={"patch": {"model_max_retries": 1, "agent_max_retries": 2}},
    ).json()
    assert body["derived"]["worst_case_attempts"] == 6
    assert body["errors"] == []
    assert (target.read_bytes() if target.exists() else b"") == before


def test_preview_reports_field_level_error(gateways: Path) -> None:
    body = client.post("/api/model-config/preview", json={"patch": {"temperature": 5}}).json()
    assert [item["field"] for item in body["errors"]] == ["temperature"]
    assert body["effective"]["temperature"] == 5
