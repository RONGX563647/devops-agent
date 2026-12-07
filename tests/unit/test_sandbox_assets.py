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

    assert "/root/.agentscope" in text

    assert "_mcp_gateway_app.py" in text
    assert "_glob_helper.py" in text or "export_gateway_assets.py" in text
    assert "AGENTSCOPE_VERSION" in text


def test_gateway_requirements_matches_framework_base() -> None:
    from agentscope.workspace import _utils

    pins = {
        line.strip()
        for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert pins == set(_utils._GATEWAY_BASE_REQUIREMENTS)


def test_dockerfile_ships_repo_dev_toolchain() -> None:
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
        "ripgrep git gh",
    ):
        assert needle in text

    assert "docker.io" not in text
    assert "docker-ce" not in text
