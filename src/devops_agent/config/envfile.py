"""本地 `.env` 的受控写入：界面上粘贴的密钥落在这里，不落 `providers.yaml`。

为什么需要这一层：`config/providers.yaml` 要进 git（能 code review、能在没有数据库
的环境独立工作），密钥写进去就等于泄露；但要求用户先去部署环境 `export` 一个变量
再回来填名字，等于把这功能锁给运维。折中是**界面收密钥、写本地 `.env`、yaml 里
只留 `env:NAME`** —— `.env` 已被 `.gitignore` 排除，且启动时由 `load_env()` 读回。

三条实现约束：

1. **只改目标行**：这个文件是人手写的，重排会擦掉用户的注释与分组；
2. **临时文件 + `os.replace`**：中途失败不动原文件，读者永远看到完整版本；
3. **写完立即写进 `os.environ`**：否则本进程内的模型发现与探活读不到新值，
   用户得重启才知道成不成。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from devops_agent.config.env import ENV_FILE

#: `NAME=value`，允许 `export ` 前缀（有些人会用 shell 语法写这个文件）。
ASSIGN = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")

#: 与 shell 惯例一致，否则 `os.environ.get` 取不到。
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

#: 需要加引号的值：空白、`#`、引号、反斜杠都会破坏 dotenv 的解析。
NEEDS_QUOTE = re.compile(r"""[\s#'"\\]""")


class EnvWriteError(RuntimeError):
    """`.env` 不可写（只读部署 / 权限不足）。调用方据此给 503 与可执行建议。"""


def path() -> Path:
    """当前生效的 `.env` 路径。`DEVOPS_AGENT_ENV_FILE` 优先（测试与多实例用）。"""
    override = os.environ.get("DEVOPS_AGENT_ENV_FILE")
    if override:
        return Path(override).expanduser().resolve()
    return Path(ENV_FILE)


def _render(name: str, value: str) -> str:
    """一行 `NAME=value`；有特殊字符时加双引号并转义（dotenv 认这种写法）。"""
    if NEEDS_QUOTE.search(value):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'{name}="{escaped}"'
    return f"{name}={value}"


def _lines(target: Path) -> list[str]:
    try:
        return target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
    except OSError as exc:
        raise EnvWriteError(f"读取 {target} 失败：{exc}") from exc


def read_var(name: str) -> str | None:
    """从文件里读一个值（不读 `os.environ`）。手改 `.env` 后不必重启就能探活。"""
    if not ENV_NAME.match(name):
        return None
    for line in _lines(path()):
        match = ASSIGN.match(line)
        if match and match.group(1) == name:
            raw = line.split("=", 1)[1].strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                raw = raw[1:-1]
            return raw.replace('\\"', '"').replace("\\\\", "\\")
    return None


def set_var(name: str, value: str) -> bool:
    """写入或覆盖一个变量；返回「是否覆盖了已有行」。

    同时更新 `os.environ`：模型发现与探活都在本进程内，不重启就该看到新值。
    """
    if not ENV_NAME.match(name):
        raise EnvWriteError(f"{name!r} 不是合法的环境变量名")
    target = path()
    lines = _lines(target)
    replaced = False
    out: list[str] = []
    for line in lines:
        match = ASSIGN.match(line)
        if match and match.group(1) == name:
            out.append(_render(name, value))
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(_render(name, value))
    temp = target.with_name(target.name + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text("\n".join(out) + "\n", encoding="utf-8")
        if os.name != "nt":  # 密钥文件不该给同组用户读
            os.chmod(temp, 0o600)
        os.replace(temp, target)
    except OSError as exc:
        raise EnvWriteError(f"无法写入 {target}：{exc}") from exc
    os.environ[name] = value
    return replaced


__all__ = ["ENV_NAME", "EnvWriteError", "path", "read_var", "set_var"]
