from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from devops_agent.config.registry import DOMAIN_META  # noqa: E402


def _model_registry_duplicates() -> list[str]:
    from devops_agent.config.store.registry import MODELS

    declared = {meta.key for meta in DOMAIN_META if meta.model_cls is not None}
    problems: list[str] = []
    for key in sorted(set(MODELS) - declared):
        problems.append(f"config/store/registry.py:MODELS 有注册表里不存在的域 {key!r}")
    for key in sorted(declared - set(MODELS)):
        problems.append(f"config/store/registry.py:MODELS 缺少注册表声明的域 {key!r}")
    return problems


def _editable_duplicates() -> list[str]:
    from devops_agent.model.settings.bounds import BOUNDS, EDITABLE

    if EDITABLE == tuple(BOUNDS):
        return []
    only_editable = sorted(set(EDITABLE) - set(BOUNDS))
    only_bounds = sorted(set(BOUNDS) - set(EDITABLE))
    detail = []
    if only_editable:
        detail.append(f"只在 EDITABLE：{only_editable}")
    if only_bounds:
        detail.append(f"只在 BOUNDS：{only_bounds}")
    return [f"model/settings/bounds.py:EDITABLE 与 BOUNDS 不一致（{'；'.join(detail)}）"]


def _orphan_env_choices() -> list[str]:
    from devops_agent.config.environment import ENV_SPECS

    registry = Path(SRC / "devops_agent" / "config" / "store" / "registry.py")
    text = registry.read_text(encoding="utf-8")
    problems: list[str] = []
    if "ENV_BACKENDS" in text:
        problems.append(
            "config/store/registry.py:ENV_BACKENDS 是孤儿常量："
            "取值白名单应声明在 environment.ENV_SPECS 的 choices 里"
        )

    for spec in ENV_SPECS:
        if spec.choices and spec.kind == "bool":
            problems.append(f"environment.ENV_SPECS:{spec.name} 的 choices 与 bool 类型冲突")
    return problems


def _key_space_mismatch() -> list[str]:
    from devops_agent.config.registry import REGISTRY, specs_for_domain
    from devops_agent.config.store.registry import defaults_of, spec_of
    from devops_agent.config.store.structure import flatten

    problems: list[str] = []
    domains = sorted({spec.domain for spec in REGISTRY.values()} - {"build", "secret", "bootstrap"})
    for domain in domains:
        try:
            spec = spec_of(domain)
        except Exception as exc:  # noqa: BLE001 - 域没登记要在报告里说清
            problems.append(f"{domain}: 注册表声明了域但存储层没有（{exc}）")
            continue
        store_keys = set(flatten(defaults_of(spec)))
        registry_keys = {item.key[len(domain) + 1 :] for item in specs_for_domain(domain)}
        missing = sorted(store_keys - registry_keys)
        extra = sorted(registry_keys - store_keys)
        if missing or extra:
            detail = []
            if missing:
                detail.append(f"存储层有而注册表缺：{missing}")
            if extra:
                detail.append(f"注册表多出：{extra}")
            problems.append(f"{domain}: 叶子集合与存储层不一致（{'；'.join(detail)}）")
    return problems


def main() -> int:
    problems = (
        _model_registry_duplicates()
        + _editable_duplicates()
        + _orphan_env_choices()
        + _key_space_mismatch()
    )
    if problems:
        print("配置元信息存在第二份副本：")
        for item in problems:
            print(f"  - {item}")
        return 1
    print(
        "config metadata gate: ok"
        "（域模型 / 可编辑字段 / env 取值各只有一份出处；注册表叶子 == 存储层键空间）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
