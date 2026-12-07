# syntax=docker/dockerfile:1.6
# 预配置黄金镜像（SPEC-0019）：把 gateway venv 与两个脚本烘焙进镜像，使运行时
# bootstrap（apt-get + uv + pip，分钟级）被整体跳过，OpenSandbox 启动只剩
# 「拉起 gateway + 轮询 /health」（秒级）。
#
# 路径必须与框架常量一致：
#   GATEWAY_HOME=/root/.agentscope           （agentscope.workspace._opensandbox._constants）
#   .venv / _mcp_gateway_app.py / _glob_helper.py（agentscope.workspace._utils）
# 改这些名字会让 fast-path 失效、退回分钟级 bootstrap。
#
# 构建上下文是仓库根目录：
#   docker build -f docker/sandbox.Dockerfile -t devops-agent-sandbox:<ver> .
# Node 只作为工具链来源：web/ 的 lint / typecheck / test / build 需要 node 24。
# 用多阶段复制而不是在最终镜像里跑 NodeSource 脚本，构建结果更稳定。
FROM node:24-bookworm-slim AS node

FROM python:3.11-slim

# 与运行时锁定的 agentscope 版本保持一致；升级时两处一起改。
ARG AGENTSCOPE_VERSION=2.0.12
# 可选镜像源：国内部署可用 --build-arg UV_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ARG UV_INDEX_URL=https://pypi.org/simple
ENV UV_INDEX_URL=$UV_INDEX_URL

ENV GATEWAY_HOME=/root/.agentscope \
    UV_LINK_MODE=copy \
    PATH=/root/.agentscope/.venv/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin

# 1) 系统依赖：uv 安装器需要 curl/ca-certificates，Grep 工具需要 ripgrep，
#    seed 与会话工作树需要 git（SPEC-0026 E-6：缺 git 时 seed 必失败，
#    `require_git=true` 会直接给出可行动的 503，而不是一个空仓库）。
#    gh 供 PRCreate 在沙箱内建 PR（SPEC-0030 PR 4）。
#    sqlite3/jq/make/fd 是仓库排障与 fixture 脚本的常用入口（SPEC-0021）。
#    libstdc++6 供下面从 Node 阶段复制过来的 node 二进制使用。
#    与框架 bootstrap 命令同构，只是提前到构建期完成。
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      curl ca-certificates ripgrep git gh sqlite3 jq make fd-find libstdc++6 \
 && rm -rf /var/lib/apt/lists/* \
 && ln -sf /usr/bin/fdfind /usr/local/bin/fd \
 && curl -LsSf https://astral.sh/uv/install.sh \
      | env UV_INSTALL_DIR=/usr/local/bin INSTALLER_NO_MODIFY_PATH=1 sh

# 2) Node 24 + npm/npx（前端门禁与 AGENTS 的 modern-web-guidance skill 需要 npx）。
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -sf ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -sf ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && node --version && npm --version

# 3) gateway venv：先装基础依赖，再 --no-deps 装 agentscope 本体。
WORKDIR $GATEWAY_HOME
RUN uv venv $GATEWAY_HOME/.venv
COPY docker/gateway-requirements.txt $GATEWAY_HOME/requirements.txt
RUN uv pip install -r $GATEWAY_HOME/requirements.txt \
 && uv pip install --no-deps "agentscope==${AGENTSCOPE_VERSION}"

# 4) 两个脚本从已安装的 agentscope 中导出（构建期一次性，不进运行时启动路径）。
COPY docker/export_gateway_assets.py /tmp/export_gateway_assets.py
RUN $GATEWAY_HOME/.venv/bin/python /tmp/export_gateway_assets.py --dest $GATEWAY_HOME \
 && rm -f /tmp/export_gateway_assets.py

# 5) 仓库开发工具链与运行期依赖。
#    沙箱里的 `python3` 就是 gateway venv，所以必须把 pip 和工具都装进同一个
#    venv：否则 `pip install pytest` 落到系统 Python，`python3 -m pytest` 仍报
#    No module named pytest（真实踩过）。项目本身不在这里安装，测试用
#    `PYTHONPATH=src`；运行期依赖先装好，避免沙箱内 pip install 被权限档拒绝。
RUN uv pip install --python $GATEWAY_HOME/.venv/bin/python pip \
 && uv pip install --python $GATEWAY_HOME/.venv/bin/python \
      "pytest>=8.0" "pytest-cov>=5.0" "ruff>=0.4" "mypy>=1.9" \
      "vulture>=2.11" "radon>=6.0" "import-linter>=2.0" "types-PyYAML>=6.0" \
      "pyyaml>=6.0" "python-dotenv>=1.0" "python-multipart>=0.0.9" \
      "cryptography>=42.0" "py-openjudge==0.2.5" "nh3>=0.2" "trafilatura>=1.8" \
 && python3 -m pip --version \
 && pytest --version \
 && ruff --version \
 && mypy --version \
 && lint-imports --help >/dev/null

# 6) 沙箱内工作目录（agentscope.workspace._opensandbox._constants.SANDBOX_WORKDIR）。
WORKDIR /workspace
