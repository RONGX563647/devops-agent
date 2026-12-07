"""配置基线不得复制代码默认值 —— 同一件事只留一份出处。

为什么要有这条门禁：ADR-0005 §2 规定「默认值只在代码里」，但 2026-11-27 只删掉了
health/input/memory/gateway 四份同值 yaml，`workspaces.yaml` 与 `capability.yaml`
里的同值项一直留着。它们现在是「第二份默认值」：代码改了默认值，yaml 没改，
于是同一个键有两个值，只看 yaml 的人会以为配置没生效。

`policy.yaml` 是例外：它是安全域知识（高危正则），必须可评审、可 diff。

门禁只报告**运行期**域的同值项（reviewed / build 类不在范围内）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    # 显式把本次 checkout 的 src 放到最前：editable install 的 .pth 可能指向别的副本
    sys.path.insert(0, str(SRC))

from devops_agent.config.files import read_yaml  # noqa: E402
from devops_agent.config.registry import DOMAIN_META, ConfigClass  # noqa: E402
from devops_agent.config.store.registry import defaults_of, spec_of  # noqa: E402
from devops_agent.config.store.structure import flatten  # noqa: E402

ALLOWED_CLASSES = (ConfigClass.RUNTIME,)

#: `model.yaml` 不参与这条门禁：它是**部署基线**，里面的 `null` 是「交给供应商
#: 默认」这一意图的显式声明（删掉它读者就看不出这项是没配的），而窗口、tokenizer
#: 族这些值本来就是部署者刻意选定的，不等于代码默认。其它运行期域没有这层含义。
EXEMPT_DOMAINS = frozenset({"model"})


def duplicates() -> list[str]:
    """返回「与代码默认相同」的基线条目说明。"""
    out: list[str] = []
    for meta in DOMAIN_META:
        if meta.cls not in ALLOWED_CLASSES or meta.model_cls is None:
            continue
        if meta.key in EXEMPT_DOMAINS:
            continue
        spec = spec_of(meta.key)
        raw = read_yaml(f"{spec.section}.yaml")
        segment = raw.get(spec.section)
        if not isinstance(segment, dict):
            continue
        defaults = defaults_of(spec)
        for key, value in flatten(segment).items():
            if defaults.get(key) == value:
                out.append(f"{meta.key}.{key}（config/{spec.section}.yaml 与代码默认相同）")
    return out


def main() -> int:
    found = duplicates()
    if found:
        print("以下基线项与代码默认值相同，属于第二份默认值：")
        for item in found:
            print(f"  - {item}")
        print("\n处理：删掉 yaml 里的这些项（需要保留时先改代码默认值），或改默认值让两者不同。")
        return 1
    print("baseline gate: ok（运行期基线不含与代码默认相同的项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
