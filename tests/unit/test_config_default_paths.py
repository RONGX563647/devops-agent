from __future__ import annotations

import pytest

from devops_agent.config import files
from devops_agent.config.store import schema
from devops_agent.storage.repository import db as record_db


@pytest.fixture(autouse=True)
def _no_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(schema.CONFIG_DB_ENV, raising=False)
    monkeypatch.delenv(files.CONFIG_DIR_ENV, raising=False)


def test_default_config_db_is_under_the_repository_workspace_dir() -> None:
    path = schema.db_path()

    assert (path.parent.parent / "pyproject.toml").is_file()
    assert path.name == "config.db"
    assert path.parent.name == "workspace"


def test_default_config_db_shares_the_runtime_directory_with_the_record_db() -> None:

    assert schema.db_path().parent == record_db.default_db_path().parent


def test_default_config_dir_is_the_repository_config_dir() -> None:
    directory = files.config_dir()
    assert (directory / "workspaces.yaml").is_file()
    assert directory.parent == schema.db_path().parent.parent
