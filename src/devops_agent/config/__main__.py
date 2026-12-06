"""配置命令行：`doctor` 与 `export`（只读，不迁移、不写库）。

用法：

    python -m devops_agent.config doctor [--json]
    python -m devops_agent.config export <domain>

`doctor` 的职责是回答“这个值哪来的”；`export` 把某域的覆盖项导成可评审 yaml。
两者都不修改任何存储——迁移与写入仍只走 API / 明确的命令。
"""

from __future__ import annotations

import argparse
import json
import sys

from devops_agent.config import store as config_store
from devops_agent.config.doctor import doctor


def _cmd_doctor(as_json: bool) -> int:
    report = doctor()
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(f"配置键：{len(report['rows'])}  分类：{report['by_class']}")
    for item in report["warnings"]:
        print(f"  ! {item['kind']}: {item.get('key') or item.get('name')}")
    print(f"{'KEY':48} {'CLASS':10} {'VALUE':18} {'SOURCE':8} STORAGE")
    for row in report["rows"]:
        value = str(row["value"])
        if len(value) > 18:
            value = value[:16] + "…"
        print(f"{row['key']:48} {row['class']:10} {value:18} {row['source']:8} {row['storage']}")
    return 0


def _cmd_export(domain: str) -> int:
    try:
        print(config_store.export_yaml(domain))
    except Exception as exc:  # noqa: BLE001 - CLI 直接把可读原因交给使用者
        print(f"导出失败：{exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m devops_agent.config")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor_parser = sub.add_parser("doctor", help="打印全量配置键与来源")
    doctor_parser.add_argument("--json", action="store_true", help="输出 JSON")
    export_parser = sub.add_parser("export", help="导出某域的覆盖项 yaml")
    export_parser.add_argument("domain", help="配置域名，例如 model / sandbox")
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return _cmd_doctor(bool(args.json))
    return _cmd_export(str(args.domain))


if __name__ == "__main__":  # pragma: no cover - 进程入口
    raise SystemExit(main())
