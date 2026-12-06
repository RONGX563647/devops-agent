"""预配置沙箱资产：导出脚本能复刻框架脚本，Dockerfile 路径与常量一致。"""

from __future__ import annotations

import importlib.resources as resources
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXPORT = ROOT / "docker" / "export_gateway_assets.py"
DOCKERFILE = ROOT / "docker" / "sandbox.Dockerfile"
REQUIREMENTS = ROOT / "docker" / "gateway-requirements.txt"


def test_export_script_writes_framework_scripts(tmp_path: Path) -> None:
    """构建期导出必须逐字节复刻已安装 agentscope 携带的脚本。"""
    result = subprocess.run(
        [sys.executable, str(EXPORT), "--dest", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    expected = {
        "_mcp_gateway_app.py": (
            "agentscope.workspace._mcp_gateway",
            "_mcp_gateway_app.py",
        ),
        "_glob_helper.py": ("agentscope.tool._builtin._scripts", "_glob_helper.py"),
    }
    for name, (package, filename) in expected.items():
        source = resources.files(package).joinpath(filename).read_bytes()
        assert (tmp_path / name).read_bytes() == source


def test_dockerfile_matches_framework_paths() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    # GATEWAY_HOME 与 agentscope.workspace._opensandbox._constants 一致。
    assert "/root/.agentscope" in text
    # 两个脚本名与 agentscope.workspace._utils.DEFAULT_GATEWAY_* 一致。
    assert "_mcp_gateway_app.py" in text
    assert "_glob_helper.py" in text or "export_gateway_assets.py" in text
    assert "AGENTSCOPE_VERSION" in text


def test_gateway_requirements_matches_framework_base() -> None:
    """清单必须逐项等于已安装框架的 _GATEWAY_BASE_REQUIREMENTS。

    硬编码断言会在框架升级后失效（2.0.12 把 mcp<2 换成 mcp>=2、新增 httpx2），
    而镜像用 `--no-deps` 安装 agentscope，缺一项就是构建期 ModuleNotFoundError。
    """
    from agentscope.workspace import _utils

    pins = {
        line.strip()
        for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert pins == set(_utils._GATEWAY_BASE_REQUIREMENTS)


def test_dockerfile_ships_repo_dev_toolchain() -> None:
    """沙箱内必须能跑仓库门禁，且 pip 与 python3 指向同一个 venv。"""
    text = DOCKERFILE.read_text(encoding="utf-8")
    for needle in (
        "uv pip install --python $GATEWAY_HOME/.venv/bin/python pip",
        "python3 -m pip --version",
        '"pytest>=8.0"',
        '"ruff>=0.4"',
        '"mypy>=1.9"',
        '"vulture>=2.11"',
        '"radon>=6.0"',
        '"import-linter>=2.0"',
        '"py-openjudge==0.2.5"',
        "node:24",
        "npm-cli.js",
        "sqlite3",
        "jq",
        "make",
        "fd-find",
    ):
        assert needle in text
    # 沙箱不装 Docker：opensandbox 路径零 Docker 依赖，沙箱内也没有 daemon。
    assert "docker.io" not in text
    assert "docker-ce" not in text
