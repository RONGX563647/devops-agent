"""模型部署默认：config.db 是真相，model.local.yaml 降级为可手改基线。

旧实现把文件当真相、DB 当账本，两套写路径各自失效一半。SPEC-0027 后：

- 界面写入 → config.db 的 `model` 域（与其它运行期域共用事务 / 审计 / 版本）；
- `model.local.yaml` 仍参与合流，但在数据库**之下**，手改依然生效；
- 旧版 `settings['model_config']` 第一次读取时一次性迁移进 config.db。
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from devops_agent import config as cfg
from devops_agent.app import app
from devops_agent.config import store as config_store
from devops_agent.model import settings as ms
from devops_agent.storage import repository as repo

client = TestClient(app)


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """整目录隔离：config/ 与 config.db 都放 tmp，别污染仓库。"""
    target = tmp_path / "config"
    shutil.copytree(cfg.config_dir(), target)
    (target / "model.local.yaml").unlink(missing_ok=True)
    monkeypatch.setenv(cfg.CONFIG_DIR_ENV, str(target))
    monkeypatch.setenv(cfg.CONFIG_DB_ENV, str(tmp_path / "config.db"))
    monkeypatch.setenv(repo.DB_PATH_ENV, str(tmp_path / "obs.db"))
    monkeypatch.delenv(ms.MODEL_ENV, raising=False)
    cfg.clear_cache()
    ms.invalidate()
    app.state.sessions = None
    app.state.sessions_base = None
    try:
        yield target
    finally:
        cfg.clear_cache()
        ms.invalidate()
        app.state.sessions = None
        app.state.sessions_base = None


def test_patch_writes_config_db_not_the_file(config_dir: Path) -> None:
    body = client.patch("/api/model-config", json={"patch": {"temperature": 0.3}}).json()
    assert body["effective"]["temperature"] == 0.3
    assert body["sources"]["temperature"] == "stored"
    assert body["file_path"].endswith("model.local.yaml")
    assert config_store.raw_overrides("model") == {"temperature": 0.3}
    # 文件是基线，不再由写路径改写：避免第二套真相
    assert not (config_dir / "model.local.yaml").exists()


def test_file_is_a_baseline_below_database(config_dir: Path) -> None:
    """手改文件仍生效；一旦数据库有覆盖，数据库优先。"""
    (config_dir / "model.local.yaml").write_text(
        "model:\n  temperature: 0.2\n", encoding="utf-8", newline="\n"
    )
    ms.invalidate()
    assert client.get("/api/model-config").json()["effective"]["temperature"] == 0.2

    client.patch("/api/model-config", json={"patch": {"temperature": 0.4}})
    body = client.get("/api/model-config").json()
    assert body["effective"]["temperature"] == 0.4
    assert body["sources"]["temperature"] == "stored"


def test_legacy_settings_are_migrated_on_first_read(config_dir: Path) -> None:
    """老部署只有 settings 表：第一次读配置就把值迁进 config.db，幂等。"""
    with repo.connect() as conn:
        repo.init_db(conn)
        repo.save_setting(
            conn,
            ms.SETTING_KEY,
            {"max_iters": 120},
            expected_version=None,
            updated_at="2026-11-26T00:00:00+00:00",
        )
    ms.invalidate()
    body = client.get("/api/model-config").json()
    assert body["effective"]["max_iters"] == 120
    assert config_store.raw_overrides("model").get("max_iters.default") == 120


def test_reset_removes_database_overrides(config_dir: Path) -> None:
    client.patch("/api/model-config", json={"patch": {"temperature": 0.3, "max_iters": 30}})
    body = client.post("/api/model-config/reset", json={"keys": ["temperature"]}).json()
    assert body["effective"]["temperature"] is None
    assert body["effective"]["max_iters"] == 30
    assert "temperature" not in config_store.raw_overrides("model")

    body = client.post("/api/model-config/reset", json={"all": True}).json()
    assert body["effective"]["max_iters"] == 12
    assert config_store.raw_overrides("model") == {}


def test_layers_expose_every_source(config_dir: Path) -> None:
    client.patch("/api/model-config", json={"patch": {"temperature": 0.3}})
    client.patch("/api/session/s9/model-config", json={"overrides": {"top_p": 0.5}})
    ms.invalidate()
    body = client.get("/api/model-config/layers", params={"session": "s9"}).json()

    assert body["file_path"].endswith("model.local.yaml")
    layers = {item["id"]: item for item in body["layers"]}
    assert layers["session"]["values"] == {"top_p": 0.5}
    assert layers["stored"]["values"] == {"temperature": 0.3}
    assert layers["file"]["writable"] is True
    assert layers["base"]["writable"] is False
    assert body["effective"]["top_p"] == 0.5
    assert body["effective"]["temperature"] == 0.3
    assert body["sources"]["top_p"] == "session"


def test_unwritable_target_reports_failure(
    config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """写 config.db 失败必须 503，不能返回 200 让人以为存上了。"""

    def boom(*_args: object, **_kwargs: object) -> None:
        raise cfg.ConfigUnavailable("config.db is read-only")

    monkeypatch.setattr("devops_agent.conversation.http.model_config.replace_managed", boom)
    resp = client.patch("/api/model-config", json={"patch": {"temperature": 0.3}})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["code"] == "model_config_not_persisted"
    assert "config.db" in detail["reason"]
