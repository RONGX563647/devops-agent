from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from devops_agent.capability import CapabilityError, CapabilityService
from devops_agent.capability.skills import load_skill_dir, load_skill_zip, parse_skill_md
from devops_agent.config import CapabilityPolicy

_SKILL = """---
name: code-review
description: 代码评审清单
required_tools: [read, bash]
---
# 代码评审
"""


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_parse_skill_md_fields() -> None:
    name, description, required = parse_skill_md(_SKILL)
    assert name == "code-review"
    assert description == "代码评审清单"
    assert required == ["read", "bash"]


def test_zip_slip_is_rejected() -> None:
    with pytest.raises(CapabilityError) as excinfo:
        load_skill_zip(_zip({"SKILL.md": _SKILL, "../evil.sh": "x"}), max_bytes=1_000_000)
    assert excinfo.value.code == "capability_skill_invalid"


def test_missing_skill_md_is_rejected() -> None:
    with pytest.raises(CapabilityError) as excinfo:
        load_skill_zip(_zip({"README.md": "x"}), max_bytes=1_000_000)
    assert excinfo.value.code == "capability_skill_invalid"


def test_script_marker_and_manifest() -> None:
    payload = load_skill_zip(
        _zip({"SKILL.md": _SKILL, "scripts/run.sh": "echo hi"}),
        max_bytes=1_000_000,
    )
    assert payload.has_scripts is True
    assert {item["path"] for item in payload.manifest} == {"SKILL.md", "scripts/run.sh"}


def test_load_skill_dir_requires_skill_md(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("x", encoding="utf-8")
    with pytest.raises(CapabilityError):
        load_skill_dir(tmp_path, max_bytes=1_000_000)


def test_import_skill_stores_files_and_is_disabled(tmp_path: Path) -> None:
    service = CapabilityService(
        CapabilityPolicy(allow_local_exec=True, seed_builtins=False),
        db_path=tmp_path / "obs.db",
        actor="test",
    )
    payload = load_skill_zip(_zip({"SKILL.md": _SKILL}), max_bytes=1_000_000)
    import asyncio

    detail = asyncio.run(service.import_skill(payload))
    assert detail["kind"] == "skill"
    assert detail["enabled"] is False
    assert detail["health"] == "ready"
    stored = tmp_path / "capabilities" / "skills" / "code-review" / "SKILL.md"
    assert stored.is_file()


def test_sandbox_skill_without_sandbox_is_rejected(tmp_path: Path) -> None:
    import asyncio

    service = CapabilityService(CapabilityPolicy(seed_builtins=False), db_path=tmp_path / "obs.db")
    payload = load_skill_zip(_zip({"SKILL.md": _SKILL}), max_bytes=1_000_000)
    with pytest.raises(CapabilityError) as excinfo:
        asyncio.run(service.import_skill(payload, placement="opensandbox"))
    assert excinfo.value.code == "capability_placement_unavailable"


def test_import_skill_missing_required_tool_is_unhealthy(tmp_path: Path) -> None:
    service = CapabilityService(
        CapabilityPolicy(allow_local_exec=True, seed_builtins=False),
        db_path=tmp_path / "obs.db",
    )
    skill = _SKILL.replace("[read, bash]", "[read, NoSuchTool]")
    payload = load_skill_zip(_zip({"SKILL.md": skill}), max_bytes=1_000_000)
    import asyncio

    detail = asyncio.run(service.import_skill(payload))
    assert detail["health"] == "unhealthy"
    assert "NoSuchTool" in detail["last_error"]


def test_describe_returns_files_and_skill_doc(tmp_path: Path) -> None:
    service = CapabilityService(
        CapabilityPolicy(allow_local_exec=True, seed_builtins=False),
        db_path=tmp_path / "obs.db",
    )
    payload = load_skill_zip(
        _zip({"SKILL.md": _SKILL, "scripts/run.sh": "echo hi"}),
        max_bytes=1_000_000,
    )
    import asyncio

    created = asyncio.run(service.import_skill(payload))
    block = service.describe(created["id"])["detail"]

    assert block["readable"] is True
    assert block["content"].startswith("---")
    assert block["has_scripts"] is True
    assert block["required_tools"] == ["read", "bash"]
    assert {row["path"] for row in block["files"]} == {"SKILL.md", "scripts/run.sh"}

    assert all(isinstance(row["size"], int) and row["size"] > 0 for row in block["files"])

    assert service.describe(created["id"])["spec"]["local_path"] == block["local_path"]


def test_describe_truncates_long_skill_doc(tmp_path: Path) -> None:
    service = CapabilityService(
        CapabilityPolicy(allow_local_exec=True, seed_builtins=False),
        db_path=tmp_path / "obs.db",
    )
    payload = load_skill_zip(
        _zip({"SKILL.md": _SKILL + "x" * (30 * 1024)}),
        max_bytes=1_000_000,
    )
    import asyncio

    created = asyncio.run(service.import_skill(payload))
    block = service.describe(created["id"])["detail"]

    assert block["content_truncated"] is True
    assert len(block["content"].encode()) <= 24 * 1024


def test_read_entry_rejects_path_escape(tmp_path: Path) -> None:
    from devops_agent.capability.detail import _read_entry

    root = tmp_path / "skill"
    root.mkdir()
    (tmp_path / "secret.md").write_text("secret", encoding="utf-8")

    assert _read_entry(root, "../secret.md") == ("", False, False)
    assert _read_entry(None, "SKILL.md") == ("", False, False)
