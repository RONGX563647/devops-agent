from __future__ import annotations

import re
from dataclasses import dataclass

from devops_agent.config import env_dynamic
from devops_agent.config import read_var as read_env_var
from devops_agent.config import set_var as write_env_var

ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


MIN_SECRET = 8
MAX_SECRET = 512


SLUG = re.compile(r"[^A-Za-z0-9]+")


NAME_LIMIT = 64
PREFIX = "DEVOPS_AGENT_KEY_"

SOURCES = ("secret", "env", "none", "auto")


class KeyInputError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class KeyInput:
    source: str
    value: str = ""

    @property
    def is_none(self) -> bool:
        return self.source == "none"

    @property
    def is_env(self) -> bool:
        return self.source == "env"


def env_name_for(provider_id: str) -> str:
    slug = SLUG.sub("_", provider_id or "provider").strip("_").upper() or "PROVIDER"
    room = NAME_LIMIT - len(PREFIX)
    return (PREFIX + slug[:room]).rstrip("_")


def _env_name(text: str) -> str:
    name = text[4:] if text.startswith("env:") else text
    if not name:
        raise KeyInputError("env: 后面缺少变量名")
    if not ENV_NAME.match(name):
        raise KeyInputError(
            f"{name!r} 不像环境变量名（字母、数字、下划线，且不以数字开头）"
            "；要保存密钥请把来源改成「直接填密钥」"
        )
    return name


def _secret(text: str) -> str:
    if len(text) < MIN_SECRET:
        raise KeyInputError(
            f"密钥太短（至少 {MIN_SECRET} 个字符）；如果你填的是变量名，把来源改成「环境变量名」"
        )
    if len(text) > MAX_SECRET:
        raise KeyInputError(f"密钥太长（超过 {MAX_SECRET} 个字符）")
    if re.search(r"\s", text):
        raise KeyInputError("密钥里不能有空格或换行：粘贴时可能多带了字符")
    return text


def _explicit(source: str, value: str) -> KeyInput:
    if source == "none":
        return KeyInput("none")
    if source == "env":
        return KeyInput("env", _env_name(value))
    return KeyInput("secret", _secret(value))


def _guess(value: str) -> KeyInput:
    if not value or value.lower() == "none":
        return KeyInput("none")
    if value.startswith("env:") or ENV_NAME.match(value):
        return KeyInput("env", _env_name(value))
    return KeyInput("secret", _secret(value))


def classify(text: str, *, source: str = "auto") -> KeyInput:
    if source not in SOURCES:
        raise KeyInputError(f"未知的密钥来源 {source!r}；可选：{', '.join(SOURCES)}")
    value = (text or "").strip()
    if source == "auto":
        return _guess(value)
    return _explicit(source, value)


def to_ref(key: KeyInput, *, provider_id: str) -> tuple[str, str]:
    if key.is_none:
        return "none", ""
    if key.is_env:
        return f"env:{key.value}", ""
    name = env_name_for(provider_id)
    write_env_var(name, key.value)
    return f"env:{name}", name


def preview(key: KeyInput, *, provider_id: str) -> str:
    if key.is_none:
        return "none"
    if not key.is_env:
        return key.value
    resolved = env_dynamic(key.value) or read_env_var(key.value)
    return resolved or f"env:{key.value}"


__all__ = [
    "KeyInput",
    "KeyInputError",
    "classify",
    "env_name_for",
    "preview",
    "to_ref",
]
