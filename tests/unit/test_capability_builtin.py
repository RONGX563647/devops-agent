from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from devops_agent.capability import CapabilityError, CapabilityService
from devops_agent.config import CapabilityPolicy


def _service(tmp_path: Path, **policy: object) -> CapabilityService:
    defaults: dict[str, object] = {"seed_builtins": True}
    defaults.update(policy)
    return CapabilityService(
        CapabilityPolicy(**defaults),
        db_path=tmp_path / "obs.db",
    )


def test_builtin_manager_seeded_and_effective(tmp_path: Path) -> None:

    service = _service(tmp_path)
    items = service.list_capabilities()["items"]
    manager = next(item for item in items if item["name"] == "capability-manager")
    assert manager["enabled"] is True
    assert manager["builtin"] is True
    assert manager["health"] == "ready"

    effective = service.effective()
    assert [skill.name for skill in effective.skills] == ["capability-manager"]
    assert effective.skill_paths[0].endswith("capability-manager")


def test_builtin_disable_survives_restart(tmp_path: Path) -> None:

    service = _service(tmp_path)
    item = next(
        entry
        for entry in service.list_capabilities()["items"]
        if entry["name"] == "capability-manager"
    )

    async def scenario() -> None:
        await service.disable(item["id"])

    asyncio.run(scenario())
    assert _service(tmp_path).effective().skills == ()


def test_builtin_cannot_be_deleted(tmp_path: Path) -> None:

    service = _service(tmp_path)
    item = next(
        entry
        for entry in service.list_capabilities()["items"]
        if entry["name"] == "capability-manager"
    )
    with pytest.raises(CapabilityError) as excinfo:
        service.delete(item["id"])
    assert excinfo.value.code == "capability_invalid"


def test_seed_can_be_disabled_for_isolated_tests(tmp_path: Path) -> None:

    service = _service(tmp_path, seed_builtins=False)
    assert service.list_capabilities()["items"] == []
