from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from devops_agent import config as cfg
from devops_agent.app import app
from devops_agent.model import settings as ms
from devops_agent.model.catalog import reset_catalog
from devops_agent.model.catalog.discover import set_transport

client = TestClient(app)

BASE = """
providers:
  - id: dashscope
    kind: openai_chat
    label: 百炼
    base_url: https://dashscope.aliyuncs.com/compatible-mode/v1
    api_key: env:TEST_DASHSCOPE_KEY
    discover: manual
    models:
      - name: qwen-flash
  - id: gemini
    kind: gemini_chat
    label: Google
    base_url: https://generativelanguage.googleapis.com
    api_key: none
    discover: off
default: dashscope
"""


@pytest.fixture
def gateways(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    config_copy = tmp_path / "config"
    shutil.copytree(cfg.config_dir(), config_copy)
    for leftover in ("model.local.yaml", "models.local.yaml"):
        (config_copy / leftover).unlink(missing_ok=True)
    (config_copy / "providers.yaml").write_text(BASE, encoding="utf-8")

    monkeypatch.setenv("DEVOPS_AGENT_ENV_FILE", str(tmp_path / ".env"))
    (tmp_path / ".env").write_text("# 手写注释\nDEVOPS_AGENT_MODEL=qwen\n", encoding="utf-8")
    monkeypatch.setenv(cfg.CONFIG_DIR_ENV, str(config_copy))
    monkeypatch.setenv("TEST_DASHSCOPE_KEY", "sk-test-not-a-real-key")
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
        set_transport(lambda: None)
        cfg.clear_cache()
        ms.invalidate()
        reset_catalog()


def _version() -> str:
    body = client.get("/api/providers").json()
    assert isinstance(body["version"], str)
    return str(body["version"])


def _provider(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "id": "vllm-local",
        "kind": "openai_chat",
        "label": "内网 vLLM",
        "base_url": "http://127.0.0.1:8000/v1",
        "api_key_ref": "VLLM_API_KEY",
        "discover": "manual",
    }
    body.update(over)
    return body


def test_list_exposes_content_version(gateways: Path) -> None:
    before = _version()
    path = gateways / "providers.yaml"
    path.write_text("# 手写注释\n" + BASE, encoding="utf-8")
    cfg.clear_cache()
    reset_catalog()
    assert _version() == before


def test_create_writes_file_and_is_visible_without_restart(gateways: Path) -> None:
    resp = client.post(
        "/api/providers",
        json={"expected_version": _version(), "provider": _provider(), "default": "dashscope"},
    )
    assert resp.status_code == 201, resp.text
    raw = yaml.safe_load((gateways / "providers.yaml").read_text(encoding="utf-8"))
    ids = [item["id"] for item in raw["providers"]]
    assert ids == ["dashscope", "gemini", "vllm-local"]
    assert raw["default"] == "dashscope"
    listed = client.get("/api/providers").json()
    assert [item["id"] for item in listed["items"]] == ids


SECRET = "wbk_test-0123456789abcdef0123456789abcdef"


def test_secret_key_lands_in_env_not_in_yaml(gateways: Path, tmp_path: Path) -> None:
    resp = client.post(
        "/api/providers",
        json={
            "expected_version": _version(),
            "provider": _provider(api_key_ref=SECRET, api_key_source="secret"),
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["key_env"] == "DEVOPS_AGENT_KEY_VLLM_LOCAL"

    raw = yaml.safe_load((gateways / "providers.yaml").read_text(encoding="utf-8"))
    saved = next(item for item in raw["providers"] if item["id"] == "vllm-local")
    assert saved["api_key"] == "env:DEVOPS_AGENT_KEY_VLLM_LOCAL"
    assert SECRET not in (gateways / "providers.yaml").read_text(encoding="utf-8")

    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert f"DEVOPS_AGENT_KEY_VLLM_LOCAL={SECRET}" in env_text

    assert "# 手写注释" in env_text
    assert "DEVOPS_AGENT_MODEL=qwen" in env_text

    assert os.environ["DEVOPS_AGENT_KEY_VLLM_LOCAL"] == SECRET


def test_resaving_same_gateway_reuses_one_env_name(gateways: Path, tmp_path: Path) -> None:
    for key in (SECRET, SECRET + "-rotated"):
        resp = client.patch(
            "/api/providers/gemini",
            json={
                "expected_version": _version(),
                "provider": _provider(
                    id="gemini", kind="gemini_chat", api_key_ref=key, api_key_source="secret"
                ),
            },
        )
        assert resp.status_code in (200, 201), resp.text
    lines = [
        line
        for line in (tmp_path / ".env").read_text(encoding="utf-8").splitlines()
        if line.startswith("DEVOPS_AGENT_KEY_GEMINI=")
    ]
    assert lines == [f"DEVOPS_AGENT_KEY_GEMINI={SECRET}-rotated"]


def test_env_source_is_referenced_verbatim(gateways: Path) -> None:
    resp = client.post(
        "/api/providers",
        json={
            "expected_version": _version(),
            "provider": _provider(api_key_ref="VLLM_API_KEY", api_key_source="env"),
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["key_env"] == ""
    raw = yaml.safe_load((gateways / "providers.yaml").read_text(encoding="utf-8"))
    saved = next(item for item in raw["providers"] if item["id"] == "vllm-local")
    assert saved["api_key"] == "env:VLLM_API_KEY"


def test_env_source_rejects_a_pasted_key(gateways: Path) -> None:
    path = gateways / "providers.yaml"
    before = path.read_bytes()
    resp = client.post(
        "/api/providers",
        json={
            "expected_version": _version(),
            "provider": _provider(api_key_ref=SECRET, api_key_source="env"),
        },
    )
    assert resp.status_code == 400
    assert "直接填密钥" in resp.json()["detail"]["reason"]
    assert path.read_bytes() == before


def test_probe_never_writes_anything(gateways: Path, tmp_path: Path) -> None:
    before_yaml = (gateways / "providers.yaml").read_bytes()
    before_env = (tmp_path / ".env").read_bytes()

    def fake(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "qwen3.8-flash"}, {"id": "qwen3.8-max"}]})

    set_transport(lambda: httpx.MockTransport(fake))
    resp = client.post(
        "/api/providers/probe",
        json={
            "kind": "openai_chat",
            "base_url": "https://api.rxng.top/v1",
            "api_key_ref": SECRET,
            "api_key_source": "secret",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == "ok"
    assert body["total"] == 2
    assert body["sample"] == ["qwen3.8-flash", "qwen3.8-max"]
    assert (gateways / "providers.yaml").read_bytes() == before_yaml
    assert (tmp_path / ".env").read_bytes() == before_env
    assert "DEVOPS_AGENT_KEY_PROBE" not in os.environ


def test_probe_reports_unauthorized(gateways: Path) -> None:
    set_transport(lambda: httpx.MockTransport(lambda _r: httpx.Response(401)))
    resp = client.post(
        "/api/providers/probe",
        json={
            "kind": "openai_chat",
            "base_url": "https://api.rxng.top/v1",
            "api_key_ref": "sk-wrong-key-000000",
            "api_key_source": "secret",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["code"] == "unauthorized"
    assert resp.json()["http_status"] == 401


def test_probe_rejects_unusable_address(gateways: Path) -> None:
    resp = client.post(
        "/api/providers/probe",
        json={"kind": "openai_chat", "base_url": "http://gw.example.com/v1", "api_key_ref": "none"},
    )
    assert resp.status_code == 400
    assert "base_url" in str(resp.json()["detail"])


def test_stale_version_conflicts(gateways: Path) -> None:
    version = _version()
    first = client.post(
        "/api/providers",
        json={"expected_version": version, "provider": _provider(), "default": "dashscope"},
    )
    assert first.status_code == 201
    second = client.patch(
        "/api/providers/gemini",
        json={
            "expected_version": version,
            "provider": _provider(id="gemini", kind="gemini_chat", api_key_ref="none"),
        },
    )
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert detail["code"] == "providers_version_conflict"
    assert detail["version"] != version


def test_patch_keeps_id_and_requires_version(gateways: Path) -> None:
    resp = client.patch(
        "/api/providers/gemini",
        json={
            "expected_version": _version(),
            "provider": _provider(id="renamed", kind="gemini_chat", api_key_ref="none"),
        },
    )
    assert resp.status_code == 200, resp.text
    ids = [item["id"] for item in client.get("/api/providers").json()["items"]]
    assert "gemini" in ids and "renamed" not in ids

    missing = client.patch("/api/providers/gemini", json={"provider": _provider()})
    assert missing.status_code == 400
    assert missing.json()["detail"]["code"] == "version_required"


def test_delete_default_requires_reassign(gateways: Path) -> None:
    path = gateways / "providers.yaml"
    before = path.read_bytes()
    resp = client.delete(f"/api/providers/dashscope?expected_version={_version()}")
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "reassign_required"
    assert path.read_bytes() == before

    ok = client.delete(f"/api/providers/dashscope?expected_version={_version()}&reassign_to=gemini")
    assert ok.status_code == 200, ok.text
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert raw["default"] == "gemini"


def test_unknown_kind_is_rejected(gateways: Path) -> None:
    resp = client.post(
        "/api/providers",
        json={"expected_version": _version(), "provider": _provider(kind="not_a_kind")},
    )
    assert resp.status_code == 400
    assert "kind" in str(resp.json()["detail"])


def test_check_does_not_touch_file(gateways: Path) -> None:
    path = gateways / "providers.yaml"
    before = path.read_bytes()
    resp = client.post("/api/providers/gemini/check")
    assert resp.status_code == 200
    assert resp.json()["code"] == "ok"
    assert path.read_bytes() == before
