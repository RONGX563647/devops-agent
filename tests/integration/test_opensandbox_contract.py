"""真 OpenSandbox 契约测试（SPEC-0026 §14 / §16 O-1）。

本机替身沙箱能覆盖分块、ff-only、空仓重播这些行为，但覆盖不到「远端真的把
代码放进 `/workspace/repo`」这一条 —— 那需要真服务。

需要显式配置才运行：

    export DEVOPS_AGENT_SANDBOX_OSB_DOMAIN=opensandbox.example.com
    export DEVOPS_AGENT_SANDBOX_OSB_API_KEY=...
    export DEVOPS_AGENT_SANDBOX_OSB_IMAGE=registry.example.com/devops-agent-sandbox@sha256:...
    PYTHONPATH=src python -m pytest tests/integration/test_opensandbox_contract.py

没配置就整份跳过：**NOT RUN** 不是 PASS，也不算失败。
"""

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
    """按部署配置连上真沙箱。"""
    from opensandbox import Sandbox
    from opensandbox.config.connection import ConnectionConfig

    config = ConnectionConfig(
        api_key=_api_key(),
        domain=_domain(),
        protocol="https",
    )
    return await Sandbox.connect(sandbox_id=workspace_id, connection_config=config)


def test_real_sandbox_has_git_and_repo(tmp_path: Path) -> None:
    """真沙箱里必须有 git，且 seed 之后 `/workspace/repo` 有真实历史。"""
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
        # 沙箱内的仓库要有宿主那条提交，才说明 bundle 真的被 clone 进去了。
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
    """`OpenSandboxWorkspace.sandbox_id` 是真实实例 id。"""
    return str(getattr(workspace, "sandbox_id", "") or "")
