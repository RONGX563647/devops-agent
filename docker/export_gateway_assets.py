#!/usr/bin/env python3
"""构建期导出 gateway 脚本：从已安装的 agentscope 读取两个脚本字节并写盘。

运行时零胶水：镜像里预置好 `_mcp_gateway_app.py` 与 `_glob_helper.py` 后，
`SandboxedWorkspaceBase` 的 bootstrap（apt-get + uv + pip，分钟级）会被整体
跳过（SPEC-0019 §7.1）。本脚本只在 `docker build` 阶段执行一次，不进入运行时
镜像的启动路径。

注意：这里**不能**用 `importlib.resources.files("agentscope.workspace...")`。
它为了拿一个文件会 import 整个 `agentscope.workspace` 包，连带把 skill /
aiofiles / tree_sitter 等运行时不一定需要的依赖拖进来。镜像用 `uv pip install
--no-deps` 安装 agentscope，构建就会因为缺这些依赖而失败。改用
`importlib.metadata` 按发行版文件清单定位，不执行任何 agentscope 代码。
"""

from __future__ import annotations

import argparse
from importlib.metadata import distribution
from pathlib import Path

# 目标文件名 → (资源包, 包内文件名)。名字必须与框架常量一致：
# `agentscope.workspace._utils.DEFAULT_GATEWAY_SCRIPT` / `DEFAULT_GLOB_HELPER_SCRIPT`。
_ASSETS: dict[str, tuple[str, str]] = {
    "_mcp_gateway_app.py": ("agentscope.workspace._mcp_gateway", "_mcp_gateway_app.py"),
    "_glob_helper.py": ("agentscope.tool._builtin._scripts", "_glob_helper.py"),
}


def _asset_bytes(package: str, filename: str) -> bytes:
    """按发行版文件清单读资源，不 import 包（避免触发未安装的运行时依赖）。"""
    parts = package.split(".")
    dist = distribution(parts[0])
    suffix = "/".join((*parts, filename))
    for item in dist.files or ():
        if item.as_posix().endswith(suffix):
            return dist.locate_file(item).read_bytes()
    raise FileNotFoundError(f"{package}/{filename} not found in {dist.metadata['Name']}")


def export(dest: Path) -> list[Path]:
    """把两个脚本写到 `dest`，返回写出的路径列表。"""
    dest.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, (package, filename) in _ASSETS.items():
        target = dest / name
        target.write_bytes(_asset_bytes(package, filename))
        written.append(target)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", required=True, help="gateway home（如 /root/.agentscope）")
    args = parser.parse_args()
    for path in export(Path(args.dest)):
        print(f"exported {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
