"""配置元信息不得有第二份副本 —— 「谁提供什么」只能声明一次。

为什么要有这条门禁：SPEC-0027 把配置收敛成一张注册表之后，仍有三处「同一件事
写两遍」的历史残留：

- `config/store/registry.py` 里的 `MODELS`（名字 → 模型类）与注册表的
  `model_cls` 各一份；
- `model/settings/bounds.py` 的 `EDITABLE` 与 `BOUNDS` 两个同键元组；
- `ENV_BACKENDS` 这种「在某处声明、别处抄走」的孤儿常量。

它们不会立刻出错，但**新增配置键时漏改一处**，就会出现「面板列了但不校验」
或「能改但界面没有」这类难查的不一致。本脚本把它们变成 CI 可执行的事实。

只检查**当前仓库真实存在**的重复，不做泛化的静态分析：门禁必须能在本地
几秒内跑完，且失败信息直接指向要改的那一行。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    # 显式把本次 checkout 的 src 放到最前：editable install 的 .pth 可能指向别的副本
    sys.path.insert(0, str(SRC))

from devops_agent.config.registry import DOMAIN_META  # noqa: E402


def _model_registry_duplicates() -> list[str]:
    """`MODELS` 的键必须与注册表的域 key 一一对应（不再按类名索引）。"""
    from devops_agent.config.store.registry import MODELS

    declared = {meta.key for meta in DOMAIN_META if meta.model_cls is not None}
    problems: list[str] = []
    for key in sorted(set(MODELS) - declared):
        problems.append(f"config/store/registry.py:MODELS 有注册表里不存在的域 {key!r}")
    for key in sorted(declared - set(MODELS)):
        problems.append(f"config/store/registry.py:MODELS 缺少注册表声明的域 {key!r}")
    return problems


def _editable_duplicates() -> list[str]:
    """`EDITABLE` 必须由 `BOUNDS` 派生，不能是手抄的第二份清单。"""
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
    """环境变量的取值白名单只能在 `environment.ENV_SPECS` 里声明。"""
    from devops_agent.config.environment import ENV_SPECS

    registry = Path(SRC / "devops_agent" / "config" / "store" / "registry.py")
    text = registry.read_text(encoding="utf-8")
    problems: list[str] = []
    if "ENV_BACKENDS" in text:
        problems.append(
            "config/store/registry.py:ENV_BACKENDS 是孤儿常量："
            "取值白名单应声明在 environment.ENV_SPECS 的 choices 里"
        )
    # 每个声明了 choices 的变量，其取值必须真的被约束到
    for spec in ENV_SPECS:
        if spec.choices and spec.kind == "bool":
            problems.append(f"environment.ENV_SPECS:{spec.name} 的 choices 与 bool 类型冲突")
    return problems


def _key_space_mismatch() -> list[str]:
    """注册表的叶子集合必须等于存储层接受的键集合。

    这是「哪个键能改」唯一的答案来源。两者一旦不一致，就会出现：配置总览
    （`/api/config/tree`）列出一个根本写不进去的键，或者用户改了 `max_iters`
    却发现库里存的是 `max_iters.default`。
    """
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
