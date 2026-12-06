"""界面上的「密钥」输入归一：三种来源 + 「明文可以填，但只落本地 `.env`」。

界面上只有一个输入框，但用户手里的东西有两种：一把密钥原文，或者一个早就配在
部署环境里的变量名。靠猜是猜不准的（`wbk_xxx` 既不像变量名也不是已知前缀），
所以表单会显式带上 `api_key_source`：

- `secret`：值是一把密钥 → 写本地 `.env`（gitignore），yaml 只留 `env:NAME`；
- `env`：值是一个变量名 → 原样引用，部署环境负责提供值；
- `none`：显式声明不需要认证（本机 Ollama 之类），与「忘了填」区分开；
- `auto`：老接口/CLI 的写法，按形状判断（`env:` 前缀或合法变量名 → 变量名）。

变量名由网关 id 派生（`DEVOPS_AGENT_KEY_<ID>`）：稳定、可解释、重存同一个网关
不会堆出一串新变量。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from devops_agent.config import env_dynamic
from devops_agent.config import read_var as read_env_var
from devops_agent.config import set_var as write_env_var

#: 与 shell 惯例一致；`envfile` 用同一套规则，改一边就得改另一边。
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

#: 密钥长度下限：比这更短的多半是打错了，或者其实想填变量名。
MIN_SECRET = 8
MAX_SECRET = 512

#: 派生变量名时的非法字符（中划线、点、空格都归成下划线）。
SLUG = re.compile(r"[^A-Za-z0-9]+")

#: 变量名总长上限（含前缀），与 `ENV_NAME` 的 64 对齐。
NAME_LIMIT = 64
PREFIX = "DEVOPS_AGENT_KEY_"

SOURCES = ("secret", "env", "none", "auto")


class KeyInputError(ValueError):
    """输入看不懂。文案直接进响应体，前端原样显示。"""


@dataclass(frozen=True, slots=True)
class KeyInput:
    """归一后的「密钥来源 + 值」；`none` 时 `value` 为空串。"""

    source: str
    value: str = ""

    @property
    def is_none(self) -> bool:
        return self.source == "none"

    @property
    def is_env(self) -> bool:
        return self.source == "env"


def env_name_for(provider_id: str) -> str:
    """网关 id → 变量名：`workbuddy` → `DEVOPS_AGENT_KEY_WORKBUDDY`。"""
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
    """来源已由表单指明：不做形状猜测，只按来源校验。"""
    if source == "none":
        return KeyInput("none")
    if source == "env":
        return KeyInput("env", _env_name(value))
    return KeyInput("secret", _secret(value))


def _guess(value: str) -> KeyInput:
    """老接口/CLI 没带来源时按形状猜：`env:` 前缀或合法变量名 → 变量名。"""
    if not value or value.lower() == "none":
        return KeyInput("none")
    if value.startswith("env:") or ENV_NAME.match(value):
        return KeyInput("env", _env_name(value))
    return KeyInput("secret", _secret(value))


def classify(text: str, *, source: str = "auto") -> KeyInput:
    """把输入框内容归一成 `KeyInput`；`auto` 时按形状判断。"""
    if source not in SOURCES:
        raise KeyInputError(f"未知的密钥来源 {source!r}；可选：{', '.join(SOURCES)}")
    value = (text or "").strip()
    if source == "auto":
        return _guess(value)
    return _explicit(source, value)


def to_ref(key: KeyInput, *, provider_id: str) -> tuple[str, str]:
    """落到 `providers.yaml` 的 `api_key` 值，以及本次写进 `.env` 的变量名。

    只有「直接填密钥」才写盘；`env` / `none` 不动 `.env`（变量名是用户的，不是
    我们造的）。写盘失败抛 `config.EnvWriteError`，由上层翻成 503。
    """
    if key.is_none:
        return "none", ""
    if key.is_env:
        return f"env:{key.value}", ""
    name = env_name_for(provider_id)
    write_env_var(name, key.value)
    return f"env:{name}", name


def preview(key: KeyInput, *, provider_id: str) -> str:
    """探活用：只给出「能解析出 key」的 `api_key` 值，不写 `.env`。

    变量名已经在环境或 `.env` 里时直接取到原文塞进临时 spec —— 探活的目的是
    「这把 key 通不通」，不该因为值还在文件里没进 `os.environ` 就报「缺 key」。
    """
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
