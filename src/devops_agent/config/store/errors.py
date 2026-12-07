from __future__ import annotations

from typing import Any


class UnknownDomain(KeyError):
    pass


class InvalidConfig(ValueError):
    pass


class ConfigConflict(Exception):
    def __init__(self, version: int, payload: dict[str, Any]) -> None:
        super().__init__(f"配置版本冲突：当前 v{version}")
        self.version = version
        self.payload = payload


class ConfigUnavailable(RuntimeError):
    pass


__all__ = ["ConfigConflict", "ConfigUnavailable", "InvalidConfig", "UnknownDomain"]
