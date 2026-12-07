"""配置体检 —— 把注册表、实际生效值、来源与存储位置汇成一张表。

为什么需要它：`/api/config` 只覆盖 config.db 的 9 个域；模型文件、环境变量、
构建期契约、密钥都在别处。排障时最常问的一句话是“这个值到底哪来的”，而旧实现
要么打开三个接口，要么全文搜索 `os.environ`。

`doctor()` 不改变任何行为：只读、不迁移、不写库。它输出每个声明键的
`class / value / source / storage / hot / writable / secret`，并把以下异常单列：

- 环境变量非法（类型不对 / 不在枚举内）；
- 覆盖写入时的默认值与当前代码默认不同（`drifted`）；
- 密钥键永远只回 `******`。
"""

from __future__ import annotations

from typing import Any

from devops_agent.config import store as config_store
from devops_agent.config.environment import ENV_SPECS, invalid_values, snapshot
from devops_agent.config.registry import (
    BY_DOMAIN_KEYS,
    DOMAIN_META,
    REGISTRY,
    ConfigClass,
    ConfigSpec,
)
from devops_agent.config.store.structure import flatten

_MASK = "******"


def _storage(source: str, spec: ConfigSpec) -> str:
    if spec.cls is ConfigClass.BUILD:
        return "repo"
    if spec.cls in (ConfigClass.SECRET, ConfigClass.BOOTSTRAP):
        return "env"
    return {
        "env": "env",
        "db": "config.db",
        "yaml": "yaml",
        "default": "code-default",
        "file": "yaml",
    }.get(source, "code-default")


def _runtime_rows(domain: str) -> list[dict[str, Any]]:
    snapshot_obj = config_store.resolved(domain)
    values = flatten(snapshot_obj.values)
    rows: list[dict[str, Any]] = []
    for spec in BY_DOMAIN_KEYS.get(domain, ()):
        leaf = spec.key[len(domain) + 1 :]
        source = snapshot_obj.sources.get(leaf, "default")
        value = values.get(leaf)
        rows.append(
            {
                "key": spec.key,
                "class": spec.cls.value,
                "domain": domain,
                "value": _MASK if spec.secret else value,
                "source": source,
                "storage": _storage(source, spec),
                "hot": spec.hot,
                "owner": spec.owner,
                "writable": bool(spec.writable_via),
                "env": spec.env,
                "secret": spec.secret,
                "drifted": leaf in snapshot_obj.drifted,
            }
        )
    return rows


def _static_rows(cls: ConfigClass) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for spec in REGISTRY.values():
        if spec.cls is not cls:
            continue
        rows.append(
            {
                "key": spec.key,
                "class": spec.cls.value,
                "domain": spec.domain,
                "value": _MASK if spec.secret else spec.default,
                "source": "build" if cls is ConfigClass.BUILD else "env",
                "storage": "repo" if cls is ConfigClass.BUILD else "env",
                "hot": spec.hot,
                "owner": spec.owner,
                "writable": False,
                "env": spec.env,
                "secret": spec.secret,
                "drifted": False,
            }
        )
    return rows


def rows() -> list[dict[str, Any]]:
    """全部声明键的一行式快照（值已脱敏）。"""
    out: list[dict[str, Any]] = []
    for meta in _runtime_domains():
        out.extend(_runtime_rows(meta))
    out.extend(_static_rows(ConfigClass.BUILD))
    out.extend(_static_rows(ConfigClass.SECRET))
    out.extend(_static_rows(ConfigClass.BOOTSTRAP))
    return sorted(out, key=lambda row: (row["class"], row["key"]))


def _runtime_domains() -> list[str]:
    return [meta.key for meta in DOMAIN_META]


def doctor() -> dict[str, Any]:
    """体检结果：统计、异常清单与逐键明细。"""
    table = rows()
    by_class: dict[str, int] = {}
    for row in table:
        by_class[str(row["class"])] = by_class.get(str(row["class"]), 0) + 1
    warnings: list[dict[str, Any]] = []
    for item in invalid_values():
        warnings.append({"kind": "invalid_env", **item})
    for row in table:
        if row["drifted"]:
            warnings.append(
                {
                    "kind": "default_drifted",
                    "key": row["key"],
                    "note": "代码默认已升级，但 config.db 里的旧覆盖仍生效",
                }
            )
    return {
        "domains": _runtime_domains(),
        "by_class": by_class,
        "warnings": warnings,
        "env": snapshot(include_values=False),
        "rows": table,
    }


def resolved_key(key: str) -> dict[str, Any]:
    """单键解析：值、来源、存储、生效时机、是否密钥。"""
    spec = REGISTRY.get(key)
    if spec is None:
        raise KeyError(f"未知配置键：{key}")
    domain, _, _leaf = key.partition(".")
    if spec.cls in (ConfigClass.RUNTIME, ConfigClass.REVIEWED):
        snapshot_obj = config_store.resolved(domain)
        values = flatten(snapshot_obj.values)
        leaf = key[len(domain) + 1 :]
        source = snapshot_obj.sources.get(leaf, "default")
        value = values.get(leaf)
    else:
        source = "build" if spec.cls is ConfigClass.BUILD else "env"
        value = spec.default
    return {
        "key": key,
        "class": spec.cls.value,
        "domain": spec.domain,
        "value": _MASK if spec.secret else value,
        "source": source,
        "storage": _storage(source, spec),
        "hot": spec.hot,
        "owner": spec.owner,
        "writable": bool(spec.writable_via),
        "env": spec.env,
        "secret": spec.secret,
    }


def env_rows() -> list[dict[str, object]]:
    """环境变量清单（值脱敏）；`/health.config.env` 与 CLI 共用。"""
    return snapshot(include_values=False)


def invalid_env_rows() -> list[dict[str, str]]:
    """类型非法 / 不在枚举内的环境变量；探针据此提醒「容器里留了个错字」。"""
    return invalid_values()


def env_spec_count() -> int:
    return len(ENV_SPECS)


__all__ = [
    "doctor",
    "env_rows",
    "env_spec_count",
    "invalid_env_rows",
    "resolved_key",
    "rows",
]
