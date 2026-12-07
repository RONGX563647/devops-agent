from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from devops_agent.config.files import read_yaml  # noqa: E402
from devops_agent.config.registry import DOMAIN_META, ConfigClass  # noqa: E402
from devops_agent.config.store.registry import defaults_of, spec_of  # noqa: E402
from devops_agent.config.store.structure import flatten  # noqa: E402

ALLOWED_CLASSES = (ConfigClass.RUNTIME,)

EXEMPT_DOMAINS = frozenset({"model"})


def duplicates() -> list[str]:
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
