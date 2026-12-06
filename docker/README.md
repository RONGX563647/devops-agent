# 预配置沙箱镜像（SPEC-0019）

`mode=opensandbox` 的启动耗时几乎全部来自 in-sandbox bootstrap：`apt-get` 安装
`curl`/`ripgrep`、安装 `uv`、建 venv、`pip install` 基础依赖与 `agentscope`。
`SandboxedWorkspaceBase` 只在 `_mcp_gateway_app.py` **不存在**时执行这段
（框架注释：*"Docker's image already has it → fast-path"*）。因此把 venv 与脚本
烘焙进镜像，就能把分钟级冷启动压到秒级。

## 构建

构建上下文是仓库根目录（Dockerfile 里引用 `docker/...`）：

```bash
docker build -f docker/sandbox.Dockerfile \
  --build-arg AGENTSCOPE_VERSION=2.0.12 \
  --build-arg UV_INDEX_URL=https://pypi.org/simple \
  -t devops-agent-sandbox:2.0.12 .
```

`AGENTSCOPE_VERSION` 必须与**宿主实际安装**的版本一致（pyproject 只写范围），否则
镜像里的 gateway 脚本与宿主驱动进程可能说不同的协议版本。`UV_INDEX_URL` 是可选的
构建期镜像源；国内部署可传 `https://mirrors.aliyun.com/pypi/simple`。

`docker/export_gateway_assets.py` 用 `importlib.metadata` 按发行版文件清单读取两个
脚本，**不 import `agentscope.workspace`**。这一点是硬约束：镜像用
`uv pip install --no-deps` 安装 agentscope，如果导出脚本 import 了 workspace 包，
就会连带要求 `aiofiles` / `tree_sitter` 等运行期未必需要的依赖，构建直接失败。

## 镜像里必须有 git（SPEC-0026 §6.1 / E-6）

一工作区一沙箱之后，代码靠 **git** 进沙箱：宿主 `git bundle create --all` → 分块推到
`/tmp/seed.bundle` → 沙箱内 `git clone` / `git fetch --ff-only` 到 `/workspace/repo`，
会话工作树用 `git worktree add`。所以镜像里缺 git 时，seed 会在第一步就失败：

```
sandbox_seed_failed: 沙箱内没有 git：请用带 git 的黄金镜像（见 docker/sandbox.Dockerfile）
```

Dockerfile 已在 `apt-get install` 里加了 `git`（与 `curl ca-certificates ripgrep` 同一行）。
**旧镜像必须重建**，否则线上会稳定复现上面这条 503。

改完 Dockerfile 后的重建与滚动步骤：

```bash
# 先取宿主实际安装的版本：pyproject 只写了范围，不能 grep 出精确版本。
AGENTSCOPE_VERSION=$(python -c 'import agentscope; print(agentscope.__version__)')
docker build -f docker/sandbox.Dockerfile \
  --build-arg AGENTSCOPE_VERSION="$AGENTSCOPE_VERSION" \
  --build-arg UV_INDEX_URL="${UV_INDEX_URL:-https://pypi.org/simple}" \
  -t registry.example.com/devops-agent-sandbox:<新tag> .
docker push registry.example.com/devops-agent-sandbox:<新tag>
# 换镜像 = 换沙箱：绑定行会 epoch+1 并清空 seed 指纹，下一次对话自动重播代码
export DEVOPS_AGENT_SANDBOX_OSB_IMAGE=registry.example.com/devops-agent-sandbox@sha256:...
```

验证（沙箱内应能看到 git 版本，且 `/workspace` 是工作目录）：

```bash
docker run --rm devops-agent-sandbox:<新tag> sh -c 'git --version && pwd'
```

换镜像后旧沙箱不会被自动销毁：它们留在平台上按 `timeout_seconds` 回收，`/health.sandbox`
的 `orphan_risk` 为 true 就说明还有 `deleting` 未确认的实例（见 SPEC-0026 §7.4）。

## 验证 fast-path 前提

```bash
docker run --rm devops-agent-sandbox:2.0.12 sh -c '
  test -f /root/.agentscope/_mcp_gateway_app.py &&
  test -f /root/.agentscope/_glob_helper.py &&
  test -x /root/.agentscope/.venv/bin/python &&
  rg --version &&
  pwd'
```

最后一行应输出 `/workspace`。

## 开发工具链（沙箱内可跑门禁）

镜像现在把仓库的开发工具链装进 **gateway venv**，而不是系统 Python：

- `python3`、`pip`、`pytest`、`ruff`、`mypy`、`vulture`、`radon`、`lint-imports`
  指向同一个解释器。`uv venv` 默认不带 pip，构建时显式 `uv pip install pip`；
  否则沙箱里 `pip install pytest` 会落到系统 3.11，`python3 -m pytest` 仍找不到。
- 运行期依赖（`pyyaml` / `python-dotenv` / `python-multipart` / `cryptography` /
  `py-openjudge` / `nh3` / `trafilatura`）预装，沙箱内的 `pip install` 即使被
  权限档拒绝也不影响跑测试。
- Node 24 + npm/npx 从多阶段镜像复制，供 `web/` 的 lint / typecheck / test / build
  与 `npx -y modern-web-guidance` 使用。
- `sqlite3` / `jq` / `make` / `fd` 一并安装；`fd-find` 的二进制名是 `fdfind`，
  镜像里已建 `fd` 软链。

项目本身不装进 venv，测试从仓库根用 `PYTHONPATH=src`：

```bash
cd /workspace/repo && PYTHONPATH=src python3 -m pytest -q
PYTHONPATH=src python3 -m ruff check .
PYTHONPATH=src python3 -m mypy src
```

验证：

```bash
docker run --rm devops-agent-sandbox:<tag> sh -c '
  python3 -m pip --version &&
  pytest --version &&
  ruff --version &&
  mypy --version &&
  node --version && npm --version &&
  sqlite3 --version && jq --version && make --version && fd --version'
```

镜像里**故意不装 Docker**：opensandbox 路径零 Docker 依赖，沙箱内也没有可用的
daemon。容器化 CI 只能在宿主/CI 上复现，不能在沙箱里起容器。

## 推送与固定

生产环境建议用 digest 固定，避免 `latest` 漂移：

```bash
docker tag devops-agent-sandbox:2.0.12 registry.example.com/devops-agent-sandbox:2.0.12
docker push registry.example.com/devops-agent-sandbox:2.0.12
# docker/sandbox.Dockerfile 构建后可用 `docker inspect --format '{{index .RepoDigests 0}}'` 取 digest
```

把 digest 写进配置（`sandbox.opensandbox.image`）或用环境变量覆盖：

```bash
export DEVOPS_AGENT_SANDBOX_MODE=opensandbox
export DEVOPS_AGENT_SANDBOX_REQUIRED=true
export DEVOPS_AGENT_SANDBOX_OSB_DOMAIN=opensandbox.example.com
export DEVOPS_AGENT_SANDBOX_OSB_IMAGE=registry.example.com/devops-agent-sandbox@sha256:...
# 凭据只走环境变量：不落 config.db、不进 /health
export DEVOPS_AGENT_SANDBOX_OSB_API_KEY=...
```

`DEVOPS_AGENT_SANDBOX_OSB_API_KEY` 由 `executor/boundary.py` 读取并传给
`OpenSandboxWorkspace(api_key=...)`；它不会出现在 `sandbox.opensandbox.env`
（那是沙箱内被测命令可见的环境变量）。

## 安全边界（如实说明）

- `network_policy` / `resource` 由 OpenSandbox 构造参数透传，实际生效取决于平台。
- **非 root、cap-drop、seccomp、只读 rootfs 不在本仓库实现**，取决于平台模板与
  镜像策略；若生产需要，请在平台侧模板中配置，或在此 Dockerfile 追加
  `USER` / 只读挂载等约束后再验证工具链可用。
- 仓库不接触 `docker.sock`：opensandbox 路径零 Docker 依赖，镜像构建是唯一的
  Docker 使用点，且只发生在部署机，不在进程运行时。
- **seed 会把宿主代码送进远端沙箱**：`.gitignore` 只挡未跟踪文件，**已提交**的 `.env`
  会被 bundle 原样送过去且事后不可清理。因此 seed 前会按 `workspace.seed_exclude`
  过一遍 `git ls-files`，命中即 400 `sandbox_seed_contains_secret` 并列出 `paths`。
  默认排除：`.env`、`.env.*`、`*.pem`、`*.key`、`*.p12`、`secrets/**`、`**/credentials*`。
- 沙箱里是**副本**不是镜像：回灌产出的是 `<reason>-<sid>-<ts>.patch` 放在
  `workspace/artifacts/<ws>/`，**不自动 apply**（宿主可能被人改过，静默失败的 apply 更糟）。
