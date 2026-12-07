from __future__ import annotations

import os
from pathlib import Path
from typing import Any, cast

import yaml

CONFIG_DIR_ENV = "DEVOPS_AGENT_CONFIG_DIR"


def repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    return Path.cwd()


def config_dir() -> Path:
    override = os.environ.get(CONFIG_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return repo_root() / "config"


def read_yaml(name: str) -> dict[str, Any]:
    path = config_dir() / name
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} 顶层必须是映射")
    return cast(dict[str, Any], raw)


__all__ = ["CONFIG_DIR_ENV", "config_dir", "read_yaml", "repo_root"]
