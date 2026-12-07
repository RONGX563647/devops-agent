from __future__ import annotations

import contextlib
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

from devops_agent.config import config_dir
from devops_agent.model.settings.bounds import EDITABLE

logger = logging.getLogger(__name__)

LOCAL_NAME = "model.local.yaml"
LOCK_NAME = ".model.local.lock"

LOCK_TIMEOUT_S = 2.0

STALE_LOCK_S = 30.0

_HEADER = """\
# 由界面「保存为全局默认」自动生成，不要手工调格式（内容可以改）。
# 优先级：会话覆盖 > 本文件 > config/model.yaml > 环境变量 > 框架默认
# 本文件不入库（.gitignore）：它是运行时产物，也是可读的备份点。
"""


_cache: tuple[str, int, int, dict[str, Any]] | None = None


def local_path() -> Path:
    return config_dir() / LOCAL_NAME


def _coerce(field: str, value: Any) -> Any:
    if field == "max_iters" and isinstance(value, dict):
        return value.get("default")
    return value


def _read_section(path: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        logger.warning("%s 读取失败，按无覆盖处理", path, exc_info=True)
        return {}
    if not isinstance(raw, dict):
        return {}
    section = raw.get("model", raw)
    return section if isinstance(section, dict) else {}


def _clean(section: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for key, value in section.items():
        if key not in EDITABLE or value is None:
            continue
        coerced = _coerce(key, value)
        if coerced is not None:
            values[key] = coerced
    return values


def load() -> dict[str, Any]:
    global _cache
    path = local_path()
    try:
        stat = path.stat()
    except OSError:
        _cache = None
        return {}
    signature = (str(path), stat.st_mtime_ns, stat.st_size)
    if _cache is not None and _cache[:3] == signature:
        return dict(_cache[3])
    values = _clean(_read_section(path))
    _cache = (*signature, values)
    return dict(values)


def save(values: dict[str, Any]) -> Path:
    global _cache
    path = local_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = {key: value for key, value in values.items() if key in EDITABLE and value is not None}
    body = yaml.safe_dump({"model": clean}, allow_unicode=True, sort_keys=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(_HEADER + body, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
        _cache = None
    return path


def _acquire(path: Path) -> int:
    deadline = time.monotonic() + LOCK_TIMEOUT_S
    while True:
        try:
            return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > STALE_LOCK_S:
                    path.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"等待配置写锁超时：{path}") from None
            time.sleep(0.05)


@contextlib.contextmanager
def guard() -> Iterator[None]:
    path = local_path().with_name(LOCK_NAME)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = _acquire(path)
    try:
        yield
    finally:
        os.close(fd)
        path.unlink(missing_ok=True)


def load_setting(key: str) -> tuple[dict[str, Any], int] | None:
    from devops_agent.storage import repository as repo

    with repo.connect() as conn:
        repo.init_db(conn)
        return repo.load_setting(conn, key)
