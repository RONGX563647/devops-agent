"""长期记忆清理：把历史条目按当前写入规则再洗一遍。

为什么需要单独的清理入口：写入侧的 `final_prose`/`clean_assistant` 只影响新回合，
线上库里已经固化的工具 JSON、系统错误、过程话术不会自己消失；它们仍会被召回并
占用注入预算。这里提供**默认只读、显式 --apply 才写库**的迁移工具，避免启动时
自动改用户数据。

不输出条目正文：历史里可能残留凭据/路径，终端只需要 id、动作与字符数。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from devops_agent.memory.candidate import cleanup_text
from devops_agent.memory.store import MemoryStore
from devops_agent.memory.summarize import normalize


def plan_cleanup(store: MemoryStore) -> list[dict[str, Any]]:
    """为每条长期条目算出 keep / rewrite / delete；不写库。"""
    plan: list[dict[str, Any]] = []
    for row in store.list_all_long_term():
        before = str(row["text"])
        after = cleanup_text(before)
        if not after:
            action = "delete"
        elif after != before:
            action = "rewrite"
        else:
            action = "keep"
        plan.append(
            {
                "id": int(row["id"]),
                "scope": str(row["scope"]),
                "action": action,
                "before": before,
                "after": after,
            }
        )
    return plan


def apply_cleanup(store: MemoryStore, plan: list[dict[str, Any]]) -> dict[str, int]:
    """执行计划；删除噪音条目、重写正文与归一化键，返回实际改动数。"""
    deleted = 0
    rewritten = 0
    for item in plan:
        if item["action"] == "delete":
            deleted += 1 if store.delete_long_term(int(item["id"])) else 0
        elif item["action"] == "rewrite":
            rewritten += (
                1
                if store.update_long_term_text(
                    int(item["id"]),
                    text=str(item["after"]),
                    norm_text=normalize(str(item["after"])),
                )
                else 0
            )
    return {"deleted": deleted, "rewritten": rewritten}


def main(argv: list[str] | None = None) -> int:
    """CLI：默认 dry-run；加 `--apply` 才真正删除/重写。"""
    parser = argparse.ArgumentParser(
        prog="python -m devops_agent.memory.cleanup",
        description="把历史长期记忆里的工具 JSON / 过程话术清洗掉（默认只读预览）",
    )
    parser.add_argument("--db", help="observability.db 路径；省略用默认库")
    parser.add_argument("--apply", action="store_true", help="真正写库；默认只生成计划")
    args = parser.parse_args(argv)

    target = Path(args.db) if args.db else None
    store = MemoryStore(target)
    plan = plan_cleanup(store)
    counts = {"keep": 0, "rewrite": 0, "delete": 0}
    for item in plan:
        counts[item["action"]] += 1
    result: dict[str, Any] = {
        "mode": "apply" if args.apply else "dry-run",
        **counts,
        "items": [
            {
                "id": item["id"],
                "scope": item["scope"],
                "action": item["action"],
                "before_chars": len(item["before"]),
                "after_chars": len(item["after"]),
            }
            for item in plan
        ],
    }
    if args.apply:
        result.update(apply_cleanup(store, plan))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
