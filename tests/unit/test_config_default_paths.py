"""默认运行期路径：配置库与配置目录必须落在仓库根，而不是 `src/` 下。

这两种路径是「部署默认值」，本地开发与 CI 都会用环境变量盖掉，所以谁都没测过它们 ——
直到 `config_store/` 重构成 `config/store/`，实现里的 `parents[3]` 静默偏了一位，
默认配置库变成 `src/workspace/config.db`：

- 读：库里那份 `allowed_local_roots` 再也读不到（界面「本地目录」卡片因此被禁用）；
- 写：新值落进一个被 `workspace/` 通配忽略、也不会被任何代码读回的目录。

两条都不会报错，所以断言必须钉住「默认路径在哪」，而不是只测覆盖路径能读能写。
"""

from __future__ import annotations

import pytest

from devops_agent.config import files
from devops_agent.config.store import schema
from devops_agent.storage.repository import db as record_db


@pytest.fixture(autouse=True)
def _no_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """本文件测的就是「没有任何覆盖时」的默认值。"""
    monkeypatch.delenv(schema.CONFIG_DB_ENV, raising=False)
    monkeypatch.delenv(files.CONFIG_DIR_ENV, raising=False)


def test_default_config_db_is_under_the_repository_workspace_dir() -> None:
    path = schema.db_path()
    # 仓库根是 workspace 目录的父目录；用标记文件判定，不引用实现里的求根函数
    assert (path.parent.parent / "pyproject.toml").is_file()
    assert path.name == "config.db"
    assert path.parent.name == "workspace"


def test_default_config_db_shares_the_runtime_directory_with_the_record_db() -> None:
    # 配置库与观测库刻意分开两个文件，但必须同目录：都是运行态产物
    assert schema.db_path().parent == record_db.default_db_path().parent


def test_default_config_dir_is_the_repository_config_dir() -> None:
    directory = files.config_dir()
    assert (directory / "workspaces.yaml").is_file()
    assert directory.parent == schema.db_path().parent.parent
