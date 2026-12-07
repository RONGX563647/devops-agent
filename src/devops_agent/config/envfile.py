from __future__ import annotations

import os
import re
from pathlib import Path

from devops_agent.config.env import ENV_FILE

ASSIGN = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


NEEDS_QUOTE = re.compile(r"""[\s#'"\\]""")


class EnvWriteError(RuntimeError):
    pass


def path() -> Path:
    override = os.environ.get("DEVOPS_AGENT_ENV_FILE")
    if override:
        return Path(override).expanduser().resolve()
    return Path(ENV_FILE)


def _render(name: str, value: str) -> str:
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
        if os.name != "nt":
            os.chmod(temp, 0o600)
        os.replace(temp, target)
    except OSError as exc:
        raise EnvWriteError(f"无法写入 {target}：{exc}") from exc
    os.environ[name] = value
    return replaced


__all__ = ["ENV_NAME", "EnvWriteError", "path", "read_var", "set_var"]
