"""长期记忆清理：默认只读、显式 apply 才写库（历史噪音迁移）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from devops_agent.memory.candidate import cleanup_text
from devops_agent.memory.cleanup import apply_cleanup, main, plan_cleanup
from devops_agent.memory.store import MemoryStore
from devops_agent.storage import repository as repo

CLEAN = "结论：发布窗口是每周四 20:00。"
MIXED = (
    "你在什么工作区？\n"
    "我先看一下工作区的实际内容。\n"
    '{"command": "cd /d E:\\code && dir"}\n'
    "工作区是 E:\\code\\webpanel。"
)
MIXED_AFTER = "你在什么工作区？\n工作区是 E:\\code\\webpanel。"


def _seed(db: Path) -> dict[str, int]:
    texts = {
        "clean": CLEAN,
        "mixed": MIXED,
        "json": '{"command": "cd /d E:\\code && dir"}',
        "progress": "我先看一下工作区的实际内容。",
    }
    ids: dict[str, int] = {}
    with repo.connect(db) as conn:
        repo.init_db(conn)
        for name, text in texts.items():
            result = repo.save_long_term(
                conn,
                scope="session",
                scope_id="session:s1",
                kind="fact",
                text=text,
                ttl_days=90,
                max_entries=200,
                norm_text=f"seed-{name}",
            )
            ids[name] = int(result["id"])
    return ids


def _rows(db: Path) -> list[dict[str, Any]]:
    with repo.connect(db) as conn:
        repo.init_db(conn)
        return repo.list_all_long_term(conn)


def test_cleanup_text_drops_progress_and_json() -> None:
    assert cleanup_text(MIXED) == MIXED_AFTER
    assert cleanup_text('{"command": "cd /d E:\\code"}') == ""
    assert cleanup_text("我先看一下工作区的实际内容。") == ""


def test_plan_and_apply(tmp_path: Path) -> None:
    db = tmp_path / "obs.db"
    ids = _seed(db)
    store = MemoryStore(db)
    plan = plan_cleanup(store)
    actions = {item["id"]: item["action"] for item in plan}
    assert actions[ids["json"]] == "delete"
    assert actions[ids["progress"]] == "delete"
    assert actions[ids["mixed"]] == "rewrite"
    assert actions[ids["clean"]] == "keep"

    # 计划阶段不改库
    assert len(_rows(db)) == 4

    result = apply_cleanup(store, plan)
    assert result == {"deleted": 2, "rewritten": 1}

    rows = {row["id"]: row for row in _rows(db)}
    assert set(rows) == {ids["clean"], ids["mixed"]}
    assert rows[ids["mixed"]]["text"] == MIXED_AFTER
    assert rows[ids["clean"]]["text"] == CLEAN
    # 再跑一次是幂等的
    assert {item["action"] for item in plan_cleanup(store)} == {"keep"}


def test_cli_defaults_to_dry_run_and_apply_writes(tmp_path: Path, capsys: Any) -> None:
    db = tmp_path / "obs.db"
    _seed(db)

    assert main(["--db", str(db)]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["mode"] == "dry-run"
    assert (preview["delete"], preview["rewrite"], preview["keep"]) == (2, 1, 1)
    assert len(_rows(db)) == 4

    assert main(["--db", str(db), "--apply"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["mode"] == "apply"
    assert applied["deleted"] == 2 and applied["rewritten"] == 1
    assert len(_rows(db)) == 2
