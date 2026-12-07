from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from devops_agent.workspace import sandbox, sandbox_seed
from tests.unit.sandbox_kit import make_repo


def _domain() -> str:
    return os.environ.get("DEVOPS_AGENT_SANDBOX_OSB_DOMAIN", "").strip()


def _api_key() -> str:
    return os.environ.get("DEVOPS_AGENT_SANDBOX_OSB_API_KEY", "").strip()


def _image() -> str:
    return os.environ.get("DEVOPS_AGENT_SANDBOX_OSB_IMAGE", "").strip()


pytestmark = pytest.mark.skipif(
    not (_domain() and _api_key() and _image()),
    reason="未配置真 OpenSandbox（domain / api key / image），跳过契约测试",
)


async def _connect(workspace_id: str) -> object:
    from opensandbox import Sandbox
    from opensandbox.config.connection import ConnectionConfig

    config = ConnectionConfig(
        api_key=_api_key(),
        domain=_domain(),
        protocol="https",
    )
    return await Sandbox.connect(sandbox_id=workspace_id, connection_config=config)


def test_real_sandbox_has_git_and_repo(tmp_path: Path) -> None:
    host = make_repo(tmp_path / "host")
    (host / "README.md").write_text("seed v1\n", encoding="utf-8")

    from agentscope.workspace import OpenSandboxWorkspace

    workspace = OpenSandboxWorkspace(
        workspace_id="contract-test",
        image=_image(),
        api_key=_api_key(),
        domain=_domain(),
        protocol="https",
    )
    asyncio.run(workspace.initialize())
    try:
        backend = workspace.get_backend()
        assert backend is not None
        asyncio.run(sandbox_seed.require_git(backend))
        digest, history, advanced = asyncio.run(
            sandbox_seed.seed_git(
                backend,
                host,
                repo_path=sandbox.REPO_PATH,
                patterns=[],
                max_bytes=64 << 20,
                timeout=300,
            )
        )
        assert history is True
        assert advanced is True
        assert digest

        from opensandbox import Sandbox

        async def _head() -> str:
            from opensandbox.config.connection import ConnectionConfig

            handle = await Sandbox.connect(
                sandbox_id=workspace_id_of(workspace),
                connection_config=ConnectionConfig(
                    api_key=_api_key(), domain=_domain(), protocol="https"
                ),
            )
            result = await handle.commands.execute(
                "/bin/sh", "-c", f"git -C {sandbox.REPO_PATH} log --oneline | head -1"
            )
            return str(result.stdout or "")

        assert asyncio.run(_head()).strip()
    finally:
        asyncio.run(workspace.close())


def workspace_id_of(workspace: object) -> str:
    return str(getattr(workspace, "sandbox_id", "") or "")
