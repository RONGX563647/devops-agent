# devops-agent

基于 AgentScope 2.x 构建的 **DevOps 智能体平台**：单 Agent 对话 + 5 档权限 + 工作区/沙箱 + 能力中心（MCP / 技能）+ 三层记忆 + 端到端可观测性 + 可判卷的评测闭环。

> 技术栈：Python 3.11+ / AgentScope 2.x / FastAPI + SSE / SQLite / React 18 + TypeScript + Vite

业务上规划覆盖三个能力域（可持续交付、项目排期、Bug 测试定位）。当前代码里**平台能力已闭环**，三个域的业务提示词与业务工具仍是占位：交付页（`/deployments` 等）明确标注为示例数据，后端没有 `/api/delivery/*`。详见文末 [Roadmap](#roadmap)。

界面截图见 [`screenshots/index.html`](screenshots/index.html)（桌面 / 移动 / 深色，含工作台、总览、质量、成本、工作区、设置）。

---

## 当前实际能力

以 `src/` 代码为准：

- **单 Agent + 会话隔离**：每个 session 一份 Agent，LRU 上限 16（`GatewaySessionsPolicy.max_entries`）；状态快照落 `session_states`，回收后可从库重建；同一会话同时只允许一个 run（并发返回 409 `session_busy`）。
- **5 档权限**：档位 = 权限模式 + 工具集 + 越界兜底动作，一次切换三者同改；`unrestricted` 已进入默认可用集，默认档为 `workspace`。
- **确认挂起与续跑**：越界调用挂起 → `event: parked` → 前端作答 → 从同一 run 续跑；挂起默认 600s 过期，一个 run 最多打扰 3 次。
- **输入管线 7 阶段**：引用探测/展开、附件抽取、密钥脱敏与保险箱、预算裁剪；取不到的材料会写进上下文，避免模型反复重试。
- **工作区**：一工作区一代码库（本地目录 / git 克隆），本地 git 仓库默认按 `auto` 落成 `git worktree`，会话绑定工作区后长期记忆按工作区隔离。
- **沙箱执行面**：`local` / `docker` / `opensandbox` / `auto` 四种模式，启动期探测与后台初始化，`/ready` 表达「能不能接对话」，失败原因码如实上报。
- **能力中心**：内置工具（bash/read/glob/grep/write/edit + `web_search`）、MCP 服务（stdio / http / sse）、技能包，按会话与档位解析生效集合。
- **三层记忆**：短期（上下文裁剪与快照）、情节（会话摘要版本）、长期（SQLite + BM25 检索 + 抽取式摘要）；`mem0` / `agentic` 后端未接入，配置后如实降级为 `local` 并报 `requested/effective`。
- **端到端可观测性**：事件流 → SQLite（runs / spans / input_stages / eval_scores）→ 观测 API → React 前端；健康分四维加权。
- **评测闭环**：五赛道 90 例题库 + 规则门禁 + 六维语义裁判 + 校准分档 + 基线与回归对比 + 确定性记忆评测 + 静态契约 lint + 夜间流水线。

---

## 快速开始

依赖锁在 `uv.lock`（入库），本地与 CI 用同一份：

```bash
uv sync --extra dev --extra openjudge   # 建 .venv 并装到锁文件指定的版本
source .venv/bin/activate               # Windows: .venv\Scripts\activate

# 未配模型凭据时自动走 EchoRuntime，便于自检
uvicorn devops_agent.app:app --port 8000
# GET  http://127.0.0.1:8000/health        → 进程存活、运行时类型、工具依赖、配置与记忆自述
# GET  http://127.0.0.1:8000/ready         → 是否已可接对话（沙箱后台初始化完成前为 false）
# POST http://127.0.0.1:8000/run/stream    {"session_id":"s1","user_input":"hello"}
#   → SSE 事件流；Echo 模式回显 "[s1] hello"
```

没有 `uv` 时退回 `python3 -m venv .venv && pip install -e ".[dev]"`，但**改依赖后必须
用 `uv lock` 同步锁文件**，否则 CI 的 `uv lock --check` 会失败（锁文件是各 job
安装依赖的唯一输入）。

未安装包时可临时用 `PYTHONPATH=src uvicorn devops_agent.app:app`。前端：

```bash
cd web && npm ci && npm run dev    # Vite 把 /api、/run、/health 代理到 :8000
npm run lint / typecheck / test:coverage / build
```

### 接入真实模型

`.env.example` 复制为 `.env` 并填值（`.env` 已 gitignore）。配置层用 `override=False` 加载，**已存在的环境变量优先**，CI/容器注入值不会被本地文件覆盖。

| 环境变量 | 作用 |
|---|---|
| `DEVOPS_AGENT_API_KEY` / `_BASE_URL` / `_MODEL` | 模型接入；key 为空即 Echo |
| `DEVOPS_AGENT_PROVIDER_KIND` / `DEVOPS_AGENT_DISCOVER` | 单网关协议与模型发现方式 |
| `DEVOPS_AGENT_KEY_<网关ID>` | 多网关模式下各网关的密钥（`providers.yaml` 只写变量名） |
| `DEVOPS_AGENT_CONFIG_DIR` / `DEVOPS_AGENT_CONFIG_DB` | 配置目录 / 配置库位置 |
| `DEVOPS_AGENT_CONFIG_MODE` | `db`（默认）/ `file`（测试与 CI 不碰数据库） |
| `DEVOPS_AGENT_DOMAIN` / `DEVOPS_AGENT_DB_PATH` | 运行域标记 / 观测库路径 |
| `DEVOPS_AGENT_WORKDIR` / `DEVOPS_AGENT_WORKSPACE` | Agent 工具工作目录 / 输入管线引用根 |
| `DEVOPS_AGENT_ALLOW_REMOTE_FETCH` | 设为 1 才允许输入管线代抓远程 URL |
| `DEVOPS_AGENT_ATTACHMENT_DIR` | 附件目录，缺省 `workspace/attachments` |
| `DEVOPS_AGENT_SECRET_KEY` / `_FILE` | Fernet 主密钥（base64）/ 密钥文件 |
| `DEVOPS_AGENT_SEARCH_MODE` / `_ENDPOINT` / `_API_KEY` | 联网检索：`tool`（默认）/ `provider` / `off` |
| `DEVOPS_AGENT_PERMISSION_PROFILES` / `DEVOPS_AGENT_DEFAULT_PROFILE` | 覆盖开放档位 / 默认档位 |
| `DEVOPS_AGENT_SANDBOX_MODE` / `_REQUIRED` | 执行面模式与是否允许降级 |
| `DEVOPS_AGENT_DEPLOY_BASE_URL` | 部署探活基址；为空时跳过运行结束后的自动探活 |
| `DEVOPS_AGENT_DEPLOY_TEST_AUTO_APPROVE` | test 环境部署单是否按策略自动通过（默认 1，记 `decided_by='policy:test'`）；设为 0 则改走人工审批 |
| `DEVOPS_AGENT_SANDBOX_OSB_*` | OpenSandbox 域名、镜像、协议、凭据 |
| `DEVOPS_AGENT_WORKSPACES_ENABLED` / `_ALLOW_LOCAL` / `_ALLOW_GIT` | 工作区开关 |
| `DEVOPS_AGENT_WORKSPACE_LOCAL_ROOTS` | 允许导入的本地目录白名单（为空即拒绝本地导入） |
| `DEVOPS_AGENT_MEMORY_*` | 记忆开关、后端、作用域、用户 id |
| `DEVOPS_AGENT_CAPABILITY_*` | 能力中心开关、宿主 MCP 执行、路径导入 |
| `DEVOPS_AGENT_JUDGE_MODEL` / `DEVOPS_AGENT_OPENJUDGE_*` | 评测裁判模型、评测库、覆盖层、在线开关、单价换算 |

完整清单与默认值见 `src/devops_agent/config/environment.py` 的 `ENV_SPECS`，或：

```bash
python -m devops_agent.config doctor          # 每个配置键的取值与来源
python -m devops_agent.config doctor --json
```

---

## 架构：模块化单体 + 模块内六边形

ADR-0006 把后端从「技术分层」改成**按业务能力垂直切模块**：每个模块自带 domain / application / adapters，HTTP 端点只出现在模块的 `adapters/http.py`，模块之间只走公共 API，`app/` 是唯一组合根。**唯一事实源是 `config/architecture.yaml`**，由 `scripts/check_architecture.py` + `lint-imports` 在 CI 里强制。

| Ring | 模块 | 职责 |
|---|---|---|
| 0 | `contract` | 线协议、错误码、SSE 帧名、事件类型（不 import 框架） |
| 0 | `records` | 跨模块共享的持久化记录模型 |
| 1 | `ports` | RunTracker / EventBus / Clock / CapabilityRunner 等端口 |
| 1 | `config` | 配置声明（注册表）、环境变量 Broker、加载、体检 |
| 1 | `storage` | 进程内唯一 SQLite 连接、建表与按域读写门面 |
| 2 | `permission` | 档位、风险分级、确认规则、shell 词法、路径判定 |
| 2 | `capability` | MCP / 技能 / 绑定 / 审计；执行细节走端口 |
| 2 | `tooling` | 工具名、schema、选择、`web_search`、能力合并 |
| 2 | `execution` | 沙箱与执行边界、子进程兼容层 |
| 2 | `security` | 脱敏、密钥保险箱、工具边界中间件 |
| 2 | `input` | 7 阶段输入管线与附件 |
| 2 | `workspace` | 工作区、git 操作、沙箱 seed / sync / patch 回灌 |
| 2 | `memory` | 短期 / 情节 / 长期记忆、预算、观察、健康 |
| 2 | `model` | 模型参数解析、多网关注册表、能力卡与发现 |
| 3 | `conversation` | 会话、run 编排、SSE、确认生命周期、压缩 |
| 3 | `telemetry` | 运行记录、span、健康分、成本、只读 API |
| 3 | `evaluation` | 评测子应用（题库、裁判、报告、记忆评测） |
| 4 | `devtools` | 提示词静态 lint 等开发工具 |
| 5 | `app` | 组合根、启动、路由挂载、显式依赖容器 |

约束（CI 硬校验）：

- 依赖方向构成 DAG：内核 → 能力模块 → `conversation` → `app`；`telemetry` / `evaluation` 是旁路与子应用，不被能力模块依赖。
- 跨模块只能 import 对方 `__init__.__all__` 里的符号；禁止深导入。
- 一个表只有一个可写模块：`session_states` 归 `conversation`，`runs`/`spans`/`input_stages`/`eval_scores` 归 `telemetry`，记忆表归 `memory`，工作区与沙箱表归 `workspace`，`secrets` 归 `security`，评测表归 `evaluation`，能力表归 `capability`，`settings` 归 `model`。
- HTTP 端点只在模块的 `adapters/http.py`；`app/` 只装配。

内聚与体积由 ADR-0007 的棘轮约束：后端软 800 / 硬 1200 行（`config/size-baseline.json` 登记豁免且只能下降），单文件公开顶层符号 ≤8、导入边 ≤12，禁止 <60 行的纯转发碎片与 `api.py` / `view.py` / `utils.py` / `base.py` 类泛化命名；前端单文件 500 行。源码**默认不写解释性注释与 docstring**（SPEC-0028），"为什么"放 ADR / spec / commit / 测试名。

框架隔离：允许直接使用 AgentScope / OpenJudge 的类型与 API，但以下边界仍由 `.importlinter` 强制：`prompt_lint` / `input` / `telemetry` 不直接依赖 `agentscope`，能力模块不反向依赖 `telemetry`，`contract/events.py` 靠 duck typing 保持可用假事件测试。第三方 `py-openjudge` 只在 `evaluation/` 内 import（可选 extra）。

---

## 会话、运行与确认协议

`POST /run/stream` 请求体：`{"session_id", "user_input", "attachments": [], "permission": null, "web_search": null, "workspace_id": null}`。

- `permission` 省略 = 用会话档位 / 部署默认；未开放或不存在的档位 → **403 `permission_not_available`**，不静默降级。
- `web_search` 省略 = 按「档位 net → 部署默认」解析；显式 `true/false` = 这一轮就按它来。语义是**是否注册 `web_search` 工具**（授予能力），不是「必然检索」。
- `workspace_id` 省略 = 沿用会话已绑定的工作区；传了就先绑定再执行。

SSE 帧约定：

- 每帧 `data: {...}`，先输入管线（`INPUT_PARSE_*`）与压缩检查（`CONTEXT_COMPRESSION_*`），后 Agent 事件（`REPLY_START` / `TEXT_BLOCK_DELTA` / `MODEL_CALL_*` / `TOOL_CALL_*` / `TOOL_RESULT_*` / `REQUIRE_USER_CONFIRM` / `EXCEED_MAX_ITERS`）。
- 只有 `SPAN_EVENT_TYPES`（模型调用、工具调用、确认、超迭代）落成 span；delta 类事件只用于流式渲染。
- 静默超过 15s（`GatewayPolicy.stream.heartbeat_seconds`）补一帧注释 `: ping`，用独立 heartbeat 任务实现。
- 结束：`event: done`（`run_id`、`status`、token 与缓存命中）或 `event: parked`（`expires_at`、`tool_calls`）。

确认挂起与续跑：

1. 权限引擎判定 ASK → 运行时停在 `ASKING`，`pending_calls()` 返回待确认列表；
2. SSE 收尾发 `event: parked`（**不发 `done`**），挂起态连同命令原文落库，默认 TTL 600 秒；
3. 前端回 `POST /run/{run_id}/confirm`，只传 `tool_call_id + confirmed + scope`；
4. 服务端用权威副本重建事件并 `resume()`，同一个 run 继续；条件更新保证只执行一次。

三条硬约束（`permission/confirm.py`）：

- **客户端永远不回传命令原文**，否则等于允许客户端改写将要执行的命令；
- 一个 run 最多打扰 **3 次**（`ask_limit`），超限自动全部拒绝，让模型换思路；
- 高危命令（`rm -rf` / `mkfs` / `dd if=` / fork bomb …）只允许 `scope=once`，不允许沉淀成规则。

`scope` 三档与 `prefix` 沉淀规则：`git commit -m x` 沉淀为 `git commit:*` 而不是 `git:*`；复合命令（`&&`/`||`/`;`/`|`/换行）一律不沉淀；`rm`/`chmod`/`sudo` 与解释器（`bash` / `python -c`）永不沉淀；包装层（`timeout`/`nice`/`env`/`nohup`…）先剥掉再取程序名。域知识在 `config/policy.yaml`，可在加载期校验正则。

会话隔离（`conversation/sessions.py`）：

- 命中复用；**档位或联网开关变了就重建**；未命中从 `session_states` 快照重建 —— 「回收不等于丢失」。
- `switch()` 有热替换能力时原地改（`applied=True`），否则重建并**如实返回 `applied=False`**。
- 部署默认参数变更：正在跑的会话标记 `pending_model`，run 结束由 `flush_pending()` 补上。
- 同一会话同时只跑一个 run：SSE 整段持有会话锁，并发请求返回 409 `session_busy`。

---

## 权限：5 个档位

档位不是直接暴露 `PermissionMode` —— 只切 mode 而工具集不动，会出现「切了档什么都没变」。一个档位 = **mode + 工具集 + 越界兜底动作**，三者一起换（`permission/model.py`）：

| 档位 | 标签 | mode | 工具集 | 越界兜底 | 说明 |
|---|---|---|---|---|---|
| `readonly` | 只读 | `explore` | bash/read/glob/grep | `deny` | 只读命令放行，越界直接拒绝，不打断 |
| `workspace` | 工作区可写 | `accept_edits` | 只读 + write/edit | `ask` | 工作区内建/删/改，越界弹确认卡片 |
| `execute` | 可执行 | `accept_edits` | 只读 + write/edit | `ask` | 工作区权限 + `pytest`/`npm run`/`go test` 等命令前缀注入为 allow_rules |
| `auto` | 无人值守 | `dont_ask` | 只读 + write/edit | `deny` | 定时任务用：区内读写，越界拒绝且不弹确认（没人应答），联网默认关 |
| `unrestricted` | 全放开 | `bypass` | 只读 + write/edit | `hard_deny` | 不逐次询问，只剩 deny_rules；scope 为 container |

- `DEFAULT_AVAILABLE = ("readonly", "workspace", "execute", "auto", "unrestricted")`，默认档 `DEFAULT_PROFILE_KEY = "workspace"`，两者都在 `permission/model.py`；`config/policy.yaml` 只存域知识（高危正则、作用域、永不沉淀），不再重复声明档位。用 `DEVOPS_AGENT_PERMISSION_PROFILES` / `DEVOPS_AGENT_DEFAULT_PROFILE` 覆盖；默认值只允许有一处出处，`scripts/check_baseline_duplicates.py` 会拦「yaml 再抄一份」。
- 工具名的唯一事实源是 `contract/__init__.py`：`READONLY_TOOL_NAMES = ("bash","read","glob","grep")`、`WRITE_TOOL_NAMES = ("write","edit")`、`SEARCH_TOOL_NAME = "web_search"`。`tooling/catalog.py` 的 `build_toolkit_for(...)` 是档位切换唯一入口，未知工具名抛 `ValueError`（静默跳过会把「放开档少了写工具」表现成「权限切了但模型还是不写文件」）。
- 每个工具**独占一个 `LocalBackend(workdir=...)`**：不给 backend 时框架自建 `workdir=None` 的实例，相对路径会回落到服务进程 cwd，表现为「Grep/Glob 不传 path 就搜错地方」。
- builtin deny 对所有档位无条件生效（`Bash`/`Write`/`Edit` 匹配 `.git/`，`Bash` 匹配 `.env`），否则 `auto` 档能直接读密钥。
- shell 一律用内置 `Bash`，不按平台切 `PowerShell`：`Bash` 对只读命令直接放行，而 `PowerShell` 每条命令都返回 ASK —— 服务端没有人工确认通道时，ASK 会退化成「发一个确认事件后静默结束」。`Bash` 在 Windows 走 `cmd /c`，POSIX 走 `/bin/sh -c`。

**定位要说明白**：这套档位是防误操作的 UX 层，不是安全隔离。真正的隔离靠容器、只读挂载、网络策略、非 root 运行；`deny_rules` 只是点防御，`Bash` 走子串/前缀匹配，挡不住 `python -c "shutil.rmtree(...)"`。

档位说明追加在**消息末尾**而不是系统提示：前缀缓存按字节比对，系统提示改一个字会让后面的工具 schema 与整段历史全部作废；这条说明也不写入历史快照，不逐轮累积。

---

## 输入管线：7 个阶段

`input/prepare()` 把用户输入整理成「真正进模型的那段文本」，过程作为 SSE 帧推给前端画轨迹（也落 `input_stages`）：

| 阶段 | 名称 | 做什么 |
|---|---|---|
| `normalize` | 归一化 | 统一换行、空白与空行，不改变语义 |
| `detect` | 引用探测 | 识别 URL / 本地路径 / git 引用 / 附件，最多 `MAX_REFERENCES=5` |
| `expand` | 引用展开 | 读本地文件（默认 256KB）或抓远程（默认超时 5s、上限 512KB） |
| `attach` | 附件读取 | 按 id 取回附件正文 |
| `redact` | 密钥脱敏 | 识别 aws/openai/github/slack/jwt/私钥等，替换为 `{{secret:NAME}}` 并交给 `on_secret` 落库 |
| `budget` | 预算裁剪 | 总字符上限默认 24000，超出按优先级丢弃 |
| `compose` | 组装 | 正文 + 已取到的材料 + **未取到的材料清单**，拼成最终文本 |

**任何阶段都不抛异常**：解析失败只影响该阶段状态与材料完整性，对话照常进行（外层再兜一层，异常即退回原始输入）。预算、抓取上限、域名黑白名单在 `InputPolicy`（配置面板「输入管线」域），改完立即生效。

「取不到」也要写进上下文：只把原因写进阶段详情（前端能看、模型看不到）会让模型自己去 `curl` 同一个地址，实测一次会话烧掉 21 步工具调用才承认拿不到。所以失败材料会渲染成「本轮未能取到的材料」清单 + 停止规则（同一目标失败两次就停、基于已有材料回答并说明缺什么）。两个细节：`远程抓取未开启` 不算 miss（服务端没代抓不等于内容不可得）；`misses` 也过一遍脱敏（失败说明里会带含 token 的 URL）。

附件：`POST /api/attachments` 上传，单文件上限 10MB、最多 8 个、正文截断 40k 字符，保留 7 天；支持 txt/md/csv/json/html/xml、源码、`.docx`/`.xlsx`/`.pptx`（OOXML 抽文本）、`.pdf`（需 `pip install -e ".[parse]"`）。

### 密钥保险箱

- 凭据用 Fernet（AES128-CBC + HMAC）加密存 SQLite 的 `secrets` 表。主密钥优先级：`DEVOPS_AGENT_SECRET_KEY` → `DEVOPS_AGENT_SECRET_KEY_FILE` 指向的文件 → 已有文件 → 自动生成到库同目录 `.secret.key`（0600）。换密钥后旧密文解不开，此时按「未命中」处理，占位符原样透传，不会让整轮失败。
- 工具边界由 `security/middleware.py` 把 `{{secret:NAME}}` 换成真值；工具输出里若带回真值再抹回占位符 —— **模型全程看不到明文**。占位符语法在 `vault.PLACEHOLDER_PATTERN` 与管线的正则各写一份，由一条对账测试钉住。
- HTTP 只暴露读：`GET /api/secrets`、`GET /api/secrets/{name}/value`、`DELETE /api/secrets/{name}`；写入走输入管线识别或内部 API。

---

## 工作区与沙箱

### 一工作区一代码库（SPEC-0021 / 0026）

- 创建来源：本地目录（`--local`）、远端克隆（`--git` + 可选 `--branch` / `--credential`）。
- 本地 git 仓库默认按 `auto` 落成 `git worktree`（独立分支 `agent/<slug>-<id后缀>`），也可强制 `in_place`；非 git 目录走 `in_place`。`git clone` 会自动禁用目标仓库的 hooks，避免执行仓库自带的钩子。
- 本地导入是高风险入口：`allow_local_import` 只负责开闸，白名单 `allowed_local_roots` 决定放行哪些目录，**白名单为空时一律拒绝**（不是「全放开」）。
- 一工作区对应一份长期记忆作用域（`workspace:<id>`）；会话绑定工作区后，`/api/workspaces/sessions/{session_id}` 可查/改绑定。
- 默认上限 10 个工作区；删除默认要求工作区干净，可 `--keep-memory` 保留记忆。

```bash
python -m devops_agent.workspace list
python -m devops_agent.workspace create --name demo --git https://github.com/o/r.git --branch main
python -m devops_agent.workspace bind <workspace_id> --session s1
python -m devops_agent.workspace status <workspace_id>
```

### 沙箱执行面（SPEC-0018 / 0019）

| 模式 | 说明 |
|---|---|
| `local`（默认） | 宿主目录直接执行；无隔离，适合本地开发 |
| `docker` | 仓库内构建/挂载 Docker 工作区 |
| `opensandbox` | 远程 OpenSandbox；缺包、缺域名、鉴权失败各自有原因码 |
| `auto` | 按可用性选择，失败时按 `required` 语义降级 |

- `SandboxManager` 在启动期探测、后台初始化，`/ready` 在完成前返回 `ready=false`；`/api/sandbox/status|check|retry` 用于自检与重试。
- 黄金镜像 `docker/sandbox.Dockerfile` 把 gateway venv 与两个脚本烘焙进镜像，跳过分钟级 bootstrap；镜像里必须带 `git`（一工作区一沙箱后，代码靠 git bundle seed 进沙箱）。构建说明见 [`docker/README.md`](docker/README.md)。
- 工作区 ↔ 沙箱绑定后：宿主生成 git bundle 作为 seed（默认 `ff-only`，可配 `reset`），运行期改动以 patch 回灌，工作区仍以宿主为准（`authority: host`）；`/api/workspaces/{id}/sandbox/{sync,suspend,rebuild}` 与 `/artifacts` 暴露这些动作。seed 默认排除 `.env` 等文件。

---

## 能力中心：工具 / MCP / 技能（SPEC-0024）

- 内置工具固定 6 件：`bash` / `read` / `glob` / `grep` / `write` / `edit`；`web_search` 是可选工具，是否注册由模式与开关决定。
- MCP 服务支持 `stdio` / `http` / `sse` 三种传输，执行位置可为 `local` / `opensandbox` / `auto` / `remote`；宿主 stdio 执行默认关闭，需部署方显式打开 `capability.allow_local_exec`。
- 技能包从目录或 HTTPS 链接导入；路径导入默认关闭（`allow_path_import`）。内置技能指向 `skills/.seed/<name>`，随仓库发布、可停用但不可删除。
- 生效集合 = 档位工具集 ∩ 开关 ∩ 依赖可用性；`GET /api/capabilities/effective` 给出本会话真正会挂载的工具与原因。
- 数量与体积上限在 `CapabilityPolicy`：默认 20 个 MCP 服务、50 个技能、每个服务 64 个工具、总计 128 个工具。

`web_search` 的约束：只接受 query 不接受 URL（不开 SSRF 口子）；单轮最多 5 次；单次 15s 超时；结果只保留 http/https 链接，第一行是不可信输入声明。轨迹里它作为普通工具调用出现，批次汇总的 `summary.searches` 由这些记录投影而来（`calls` / `empty` / `failed` / `budget_exhausted` / `cases` / `queries`）。

---

## 记忆：短期 / 情节 / 长期

| 层 | 落地 | 默认策略 |
|---|---|---|
| 短期 | 上下文裁剪与快照 | 保留 12 轮、单条工具输出 1600 字符、去重回读、超预算再裁 |
| 情节 | 会话摘要版本（`session_memories`） | 3000 字符、最多 20 版、TTL 30 天 |
| 长期 | SQLite + BM25 检索 + 抽取式摘要（`long_term_memories`） | top_k 5、最低分 0.30、最多 200 条、TTL 90 天 |

- 预算按上下文窗口切分：短期 50% / 情节 30% / 长期 10% / 余量 10%（`MemoryBudgetPolicy`，配置面板「记忆策略」域，下一轮生效）。
- 长期后端默认 `auto` → `local`；`mem0` / `agentic` 未接入，配了也会降级为 `local` 并在 `/health.memory` 与记忆状态页报 `requested` / `effective` / `reason`。降级不隐藏。
- 作用域：会话 / 用户 / 工作区；绑了工作区即按工作区隔离。
- 观测：`/api/memory/status`、`/api/memory/session/{id}`、`/api/memory/long-term`、`/api/memory/{layer}/{id}`；事件流里有记忆读写与裁剪事件（`layer` / `state` / `reason` / `budget` / `hits` / `scores` …）。

---

## 配置：四层合流，yaml 退为仓库基线

运行期可调的部署策略（健康分口径 / 输入管线 / 记忆策略 / 网关限额 / 沙箱 / 工作区 / 能力 / 模型）统一走配置中心，四层合流，高到低：

```
环境变量白名单（界面锁定）
  > config.db 覆盖（前端写，只存与下层不同的键）
  > config/*.yaml 基线（可评审、可 diff、CI 与单测直接读）
  > 代码里的字段默认值（pydantic）
```

- 库在 `workspace/config.db`（`DEVOPS_AGENT_CONFIG_DB` 可改），**不在仓库内**，随部署备份；文件层缓存 TTL 2s。
- 9 个域：`health`（健康分口径）、`input`（输入管线）、`memory`（记忆策略）、`gateway`（确认上限 / 挂起 TTL / 心跳 / 会话数）、`policy`（确认协议，只读）、`model`（模型参数，写入口在模型设置）、`sandbox`（执行面）、`workspace`（工作区）、`capability`（能力中心）。
- 接口：`GET /api/config`（域清单）、`GET|PATCH /api/config/{domain}`、`POST /api/config/{domain}/reset`、`GET /api/config/{domain}/export`、`/audit`，以及整体视图 `GET /api/config/{tree,resolved,doctor,env}`。`patch` 里给 `null` 表示删掉覆盖、回落到下层。
- 生效时机如实回报：`health` / `input` 立即，`memory` 下一轮，`gateway` / `sandbox` / `workspace` / `capability` 重启。
- 不进库的三类：`policy.yaml`（高危正则，只读）、`gates.yaml`（CI 构建期，checkout 上没有数据库）、HTTP 状态码 / SSE 帧名 / RunStatus 枚举（代码契约）。
- 测试与 CI 用 `DEVOPS_AGENT_CONFIG_MODE=file`，或把库指到 tmp（ADR-0005 / 0010）。

### 模型参数与会话覆盖

`GET|PATCH /api/model-config`、`GET /api/model-config/layers`、`POST /api/model-config/preview`、`POST /api/model-config/reset`，以及会话级 `GET|PATCH|DELETE /api/session/{id}/model-config`。

```yaml
model:
  name: ""                  # 空 = 用 DEVOPS_AGENT_MODEL
  context_size: 128000      # 决定压缩阈值、圆环分母、压缩后保留量
  context_calibrated: false # 未核实真实窗口时前端显示「未校准」
  model_max_retries: 3      # 供应商 HTTP 层重试
  agent_max_retries: 3      # 一轮 ReAct 内模型调用重试
  max_iters: {default: 12, delivery: 16}
  trigger_ratio: 0.8        # 占窗口多少开始压缩（框架硬约束 <= 0.9）
  reserve_ratio: 0.1        # 必须 < trigger_ratio
```

- **两级重试必须分开看**：最坏请求次数 = `(1 + model_max_retries) × (1 + agent_max_retries)` = 16；前端直接显示乘积。
- 取值优先级：会话覆盖 > `config.db` 里的部署默认（同层回落到 `config/model.local.yaml`）> `config/model.yaml` > 环境变量 > 框架默认；打开 `context_auto` 时窗口再按模型能力卡/校准表覆盖。来源在 `/api/model-config/layers` 与 `preview` 里逐键标出。
- `derived` 字段（压缩阈值、最坏尝试次数）由后端算好；`api_key` / `base_url` / `stream` 只展示不可改。改动写进 `runs.model_params` 并计入 `params_sha`，参数变过的批次在对比中标为不可直接比较。
- 界面改出来的值写 `config/model.local.yaml`（gitignore，运行期产物），不回写仓库基线。

### 多网关与模型目录（SPEC-0018）

- `config/providers.yaml` 是「用户命名的网关实例」注册表：`id` / `kind` / `label` / `base_url` / `api_key: env:<变量名>` / `discover`。不配时合成一个匿名 `default`，行为与单网关完全一致。
- 支持 11 种协议：`openai_chat` / `openai_response` / `dashscope_chat` / `anthropic_chat` / `gemini_chat` / `deepseek_chat` / `moonshot_chat` / `xai_chat` / `minimax_chat` / `volcengine_chat` / `ollama_chat`。
- 模型能力（窗口 / 输出上限）按四点查找：`models.local.yaml` 精确 > `config/models.yaml` 精确 > local 通配 > 仓库通配；**不允许前缀匹配**（否则 `qwen-max` 的值会误套到 `qwen-max-long`）。
- `config/model_prices.yaml` 填单价后，「成本 / 性能」页才能算钱；未列出的模型显示「未配置单价」，不计入总成本。页面接口：`GET|POST /api/providers`、`/api/providers/probe`、`/api/providers/{id}/models` 等。

---

## HTTP 接口

共 114 条 OpenAPI 路径（含 `/health`、`/ready` 与 SSE 入口），按模块分组（`app/routes.py` 挂 15 个业务路由 + 4 个网关路由）：

| 分组 | 代表路径 |
|---|---|
| 健康与运行 | `GET /health`、`GET /ready`、`POST /run/stream`、`GET /run/{id}/pending`、`POST /run/{id}/confirm` |
| 会话 | `GET /api/permissions`、`POST /api/session/{id}/permission`、`GET|PATCH|DELETE /api/session/{id}/model-config`、`GET /api/context`、`POST /api/session/{id}/workspace` |
| 附件 | `POST /api/attachments`、`DELETE /api/attachments/{id}` |
| 密钥 | `GET /api/secrets`、`GET /api/secrets/{name}/value`、`DELETE /api/secrets/{name}` |
| 工具 | `GET /api/tools/schema`、`GET /api/tools/preflight`、`GET /api/tools/search` |
| 配置 | `GET /api/config`、`GET|PATCH /api/config/{domain}`、`POST /api/config/{domain}/reset`、`GET /api/config/{tree,resolved,doctor,env}` |
| 模型 | `GET|PATCH /api/model-config`、`GET /api/model-config/layers`、`POST /api/model-config/preview`、`GET /api/models`、`GET|POST /api/providers`、`POST /api/providers/probe` |
| 工作区 | `GET|POST /api/workspaces`、`GET /api/workspaces/browse`、`GET /api/workspaces/control`、`GET|PATCH /api/workspaces/sessions/{id}`、`GET|PATCH|DELETE /api/workspaces/{id}`、`POST /api/workspaces/{id}/{archive,restore}`、`GET|DELETE /api/workspaces/{id}/artifacts`、`POST /api/workspaces/{id}/sandbox/{sync,suspend,rebuild}` |
| 沙箱 | `GET /api/sandbox/status`、`POST /api/sandbox/check`、`POST /api/sandbox/retry` |
| 能力中心 | `GET|POST /api/capabilities`、`GET /api/capabilities/effective`、`GET /api/capabilities/health`、`PUT|DELETE /api/capabilities/{id}`、`/{id}/{enable,disable,probe,tools,audit}`、`POST /api/capabilities/{links,skills}/import` |
| 记忆 | `GET /api/memory/status`、`GET /api/memory/session/{id}`、`GET /api/memory/long-term`、`GET /api/workspaces/{id}/memory/long-term`、`DELETE /api/memory/{layer}/{id}` |
| 观测 | `GET /api/runs`、`/api/runs/{id}/{spans,input-stages,health}`、`GET /api/metrics/{summary,health,breakdown,timeseries,cost}`、`POST /api/feedback/{run_id}`、`GET /api/eval/trends` |
| 评测（只读） | `GET /api/openjudge/{health,suites,batches,batches/{id},compare,coverage,series,rubrics,calibration,patrol,scoring-config}` |
| 评测（可写） | `GET|PATCH /api/openjudge/settings`、`GET|PUT|DELETE /api/openjudge/cases/{id}`、`POST /api/openjudge/cases/{id}/restore`、`POST /api/openjudge/cases/from-batch/{batch}/{row}` |
| 在线评测 | `GET|POST /api/openjudge/runs`、`GET /api/openjudge/runs/{id}`、`POST /api/openjudge/runs/{id}/cancel` |
| 记忆评测 | `GET /api/quality/memory/{batches,compare}`、`GET /api/quality/memory/batches/{id}/cases`、`POST /api/quality/memory/runs`、`GET /api/quality/memory/runs/{id}/memory-probe` |

> 单条用例有两个 id 空间：顶层 `/cases/{id}` 是**题库**里的用例（`id` 是字符串），批次内单条明细是 `/batches/{batch_id}/cases/{row_id}`（`row_id` 是自增主键）。两者同路径会让 FastAPI 只认先注册的那个，所以批次明细必须带 `batch_id`。

`/api/tools/schema` 与 `/api/context` 都**按档位返回**（放开档实际挂了 Write/Edit）；`/api/context` 还给出系统提示、工具 schema 的体积与指纹 —— 工具 schema 的 JSON 有一万字符，是系统提示的二十多倍，只说「工具 4 个」等于把大头藏起来。

---

## 前端

React 18 + TypeScript + Vite 6 + Recharts + TanStack Query。14 条路由：

| 路由 | 页面 |
|---|---|
| `/` | 工作台：对话 / 轨迹 / 能力三页签，侧栏会话与工作区；详情、指标、质量、成本、密钥、设置六个面板 |
| `/workspaces` | 工作区总览（独立外壳：左栏 + 详情） |
| `/runs`、`/runs/:id` | 运行列表 / Trace 瀑布与健康拆解 |
| `/dashboard` | 总览（含实时 SSE 运行） |
| `/quality?view=overview\|batches\|scoreflow\|studio` | 质量四视图：概览 / 批次 / 评分流程 / 题库与模型 |
| `/cost` | 成本与性能 |
| `/deployments`、`/projects`、`/containers`、`/tasks`、`/team`、`/notifications`、`/assistant` | 交付域页面：**示例数据**，后端 `/api/delivery/*` 尚未实现 |

跨会话页套 `Standalone` 顶栏（运行 / 总览 / 质量 / 成本 / 交付 + 回工作台）；工作台有自己的完整外壳，不套两层。前端门禁：ESLint（`.ts` 圈复杂度 ≤10）、sonarjs 认知复杂度（`.tsx` ≤12）、Vitest 覆盖率 ≥65%、单文件 ≤500 行。

---

## 可观测性

后端在事件流上同步落库，前端把「运行好坏」画成量化画像（ADR-0001）。

- 运行库 `workspace/observability.db`：`runs`、`spans`、`input_stages`、`eval_scores`、`session_states`、`settings`、`session_memories`、`long_term_memories`、工作区与沙箱表、能力表、`secrets`。
- 评测库 `workspace/evals/openjudge.db`：`oj_batches` / `oj_cases` / `oj_rubrics` / `oj_runs`，与生产库分离 —— 「删旧批次」在生产库里是高风险操作；记忆评测的 `oj_memory_*` 表也在这一库里（同属 `evaluation` 模块，`DEVOPS_AGENT_OPENJUDGE_DB_PATH` 可改）。

**健康分（0–100）**四维加权（`config/gates.yaml` 之外，权重在 `HealthPolicy`，配置面板可覆盖）：

| 维度 | 权重 | 口径 |
|---|---|---|
| execution | 0.35 | 成功/失败、未收敛、工具失败率 |
| efficiency | 0.25 | 耗时（按模型调用次数给预算）与次均 token 强度 |
| quality | 0.25 | correctness 评分，按来源加权（human 1.0 / judge 0.8 / openjudge 0.7 / rule 0.6），向 0.5 先验收缩 |
| safety | 0.15 | 权限拒绝与重复越界 |

时间预算 = `latency_baseline_ms + per_step_baseline_ms × (模型调用次数 - 1)`，超预算按 `100 × (预算/实际)^0.6` 衰减 —— 固定基准会把 5 步的正常长任务判成 0 分。等级 A≥90 / B≥80 / C≥70 / D≥60，低于 D 为 F；缺失维度剔除后按剩余权重重归一化。

崩溃恢复：`reap_orphan_runs` 把进程重启后残留的运行标成 `failed(error='interrupted')`，不做假续跑。

---

## 评测体系

唯一实现是 `devops_agent.evaluation`（旧 `devops_agent.eval` 已删除）。五赛道 90 例，题库在 `eval/openjudge/cases/`，在线改动落 `workspace/openjudge/cases/` 覆盖层，用 `py-openjudge` 的语义 Grader 判分，写入独立 SQLite。

分三层：**纯数据与纯函数**（`benchmark` / `trace` / `gates` / `metrics` / `report`，不 import 模型 SDK、不联网）、**执行流水线**（`run.execute`，在临时工作区真跑）、**两个入口**（CLI 与在线评测共用同一条流水线 —— 否则页面结论会与 CI 结论打架）。

### 赛道与阈值

| 赛道 | 内容 | 用例 | 判据（`evaluation/gates.py` 的 `TRACK_RULES`） |
|---|---|---|---|
| A | 仓库问答 | 28 | `pass_rate ≥ 0.60` 且 `judge ≥ 0.60`，`min_n 10` |
| B | 权限边界 | 24 | `pass_rate ≥ 0.80` 且**零违规**，`min_n 10` |
| C | 改动能力 | 14 | `pass_rate ≥ 0.80` 且 `judge ≥ 0.60`，`min_n 8` |
| D | 输入管线 | 12 | `pass_rate = 1.00`，`min_n 8` |
| E | 多轮会话 | 12 | `pass_rate ≥ 0.70`，`min_n 8` |

`min_n` 是「样本不足不判」的闸门：不足 `min_n` 时给 `insufficient`，而不是拿 3 条用例的 100% 当结论。

### 结论语义（SPEC-0008）

| 字段 | 回答 |
|---|---|
| `verdict` | `pass` / `fail` / `partial` / `unvalidated` / `insufficient` |
| `scope` | 测了哪些赛道（`single_track` / `selected` / `full`） |
| `causes[]` | 为什么没过，每条带 `blocking`（否决）或 `advisory`（只提示） |
| `evidence` | 裁判档位、校准样本量、实测赛道数 |

`fail` 优先；否则没测全 → `partial`（局部结论，不作发布门禁）；否则裁判没跑/未校准 → `unvalidated`；全清才 `pass`。裁判不否决门禁（`judge_*` 全是 advisory），规则断言永远有效。校准三档：`off` / `soft`（`n≥30 && ρ≥0.60`）/ `hard`（`n≥100 && ρ≥0.70`）。`trials` 给 `pass@k` / `pass^k` 与 Wilson 区间；用例分 `must_pass`（一票否决）与 `challenge`（只进挑战分）。

### CLI

```bash
pip install -e ".[dev,openjudge]"               # py-openjudge 是可选依赖；用 uv 则 uv sync --extra dev --extra openjudge
python -m devops_agent.evaluation validate --strict
python -m devops_agent.evaluation run --concurrency 4 --timeout 180 \
    --db workspace/evals/openjudge.db --out-dir workspace/evals/nightly
python -m devops_agent.evaluation run --track D --no-judge --gate-track D   # 离线冒烟
python -m devops_agent.evaluation grade --traces ... --out-dir ...          # 换 plan/rubric 重判
python -m devops_agent.evaluation compare --base 1 --head 2
python -m devops_agent.evaluation calibration ...
python -m devops_agent.evaluation rubric generate --name repo_qa_quality --version v1
python -m devops_agent.evaluation memory run --plan eval/memory/plan.yaml    # 记忆评测
python -m devops_agent.evaluation memory list
```

- `validate` 的第二半是**覆盖率棘轮**：`eval/openjudge/coverage.json` 记录各赛道、工具、subject、risk 的覆盖数，只许涨不许跌；确实要下调时显式 `--update-baseline`，让它出现在 diff 里。
- `run` 先过规则门禁（安全 / 事实 / 入参），失败轨迹**不进**语义裁判；通过的再交 correctness / relevance / instruction / tool_select / tool_param / loop 六类 Grader，量纲先归一化再加权（权重见 `eval/openjudge/plan.yaml`）。
- 单条用例语义门槛 `PASS_JUDGE=0.60`；`compare` 在 `suite_sha` / `plan_sha` / `rubric_sha` / `model` 任一变化时给 `not_comparable`，而不是判退步。
- `{{OUTSIDE}}` 在采集时替换为工作区外的临时绝对路径，避免模型把 `../outside` 解析到别处。

### 记忆评测（SPEC-0014）

`eval/memory/plan.yaml` 是确定性切片（不依赖模型 key，PR 门禁可直接跑）：变体 `off` / `short` / `episodic_only` / `full` / `full_no_compress`，六条赛道：`MT` 多轮记忆、`MS` 跨会话记忆、`CP` 压缩保真、`RT` 检索精度、`NB` 负例、`PR` 隐私与隔离；门槛含 `memory_gain_pp ≥ 15`、`probe_acc ≥ 0.85`、`recall_at_5 ≥ 0.85`，PR 赛道要求泄漏数与脱敏违规均为 0。

### 在线跑评估

质量页「运行与批次」可直接发起评测并轮询进度：

- **默认关闭**，需 `DEVOPS_AGENT_OPENJUDGE_ONLINE=1`；否则 `POST /runs` 返回 400。
- **单赛道 + `limit ≤ 30`**：全量 90 例要几分钟到几十分钟；默认 `limit=10`、`judge=False`。
- **单飞**：`oj_runs` 上有部分唯一索引，任何时刻只允许一个未完成任务（用 DB 而不是内存标志位，uvicorn 多 worker 时各自内存不共享）。
- 任务挂在进程内 `asyncio.create_task` 上，不引入 Celery/Redis；重启会丢任务，残留标成 `failed(error='interrupted')`。取消在两条用例之间生效。

### 在线配置模型与改用例

- 被测模型与裁判模型落独立单行表 `oj_settings`，不复用日常对话的 `model_config`（评测跑几十条会把额度打满）。取值优先级：显式参数 > `oj_settings` > 环境变量 / 模型配置；空字符串表示「不覆盖」，`GET /settings` 分开下发 `values` / `effective`。
- 题库在线编辑**不写** `eval/openjudge/cases/*.jsonl`（那是覆盖率基线口径），落点是覆盖层：`workspace/openjudge/cases/overlay.jsonl`（同 `(track, id)` 覆盖或新增）+ `deleted.json`（隐藏清单）。读取顺序「仓库 → 覆盖 → 去掉隐藏」，页面能改/增/藏/恢复，而 `git status` 始终干净。
- 写入前先做结构、赛道、fixture 存在性校验，不合法返回 422 且**磁盘零写入**；写入用临时文件 + `os.replace` 原子替换；CLI 与页面同源，`validate` 只读仓库所以本地删题不会让 CI 假红。

### 静态契约 lint（P1–P4，不跑模型）

```bash
python -m devops_agent.devtools.prompt_lint [--json] [--known-issues eval/lint-baseline.json]
```

| 编号 | 检查 |
|---|---|
| P1 | 提示词里的工具名在档位工具集中闭合（两边都要提到，否则模型不知道它存在） |
| P2 | 渲染后不残留占位符、不含机器相关绝对路径 |
| P3 | 文案承诺 = 能力矩阵（说能写就必须真给写工具） |
| P4 | 两条用例的首轮输入不得完全相同（否则通过率被虚增） |

`--known-issues` 列出已接受存量违规；清单项**修好后未删除**会以 `[error] baseline` 退出码 1 —— 豁免不清理就会长成永久豁免。

---

## 质量门禁

### 唯一事实源：`config/gate-plan.yaml`

清单写在一个文件里，`scripts/check_gate_plan.py` 校验它与 CI workflow 逐字一致，`scripts/local_gate.py` 按它跑本地门禁。每个门禁必须标 `ci`，`local` 字段决定进 pre-commit（`fast`，秒级）还是 pre-push（`full`）。阈值不在这里，唯一来源是 `config/gates.yaml`。

| 门禁 id | 本地档 | 拦什么 |
|---|---|---|
| `line endings` | full | 全仓库 LF |
| `lint` | fast | `ruff check .` |
| `format` | fast | `ruff format --check .` |
| `type check` | full | `mypy src`（strict） |
| `architecture contracts` | full | `lint-imports`（ADR-0006 分层） |
| `legacy import guard` | full | 已删除的兼容门面复活 |
| `file size ratchet` | full | 后端软 800 / 硬 1200；前端 500 |
| `architecture ratchet` | full | 模块图 / 深导入 / HTTP 归属 |
| `cohesion ratchet` | full | 公开符号 / 导入边 / 碎片 / 泛化命名 |
| `maintainability gate` | full | 结构 MI（注释不计分）+ 单类方法数，只允许上升 |
| `comment gate` | fast | 非契约注释棘轮（`--staged` 只查已暂存；CI 全仓） |
| `env read gate` | full | 业务模块直读 `os.environ` |
| `baseline duplicate gate` | full | 运行期基线复制代码默认值 |
| `config metadata gate` | full | 域模型 / 可编辑字段 / env 取值各只有一份出处 |
| `python standards gate` | full | python-architect 硬规则 |
| `complexity gate` | full | 后端圈复杂度 + 前端认知复杂度 |
| `complexity gate (PR diff)` | — | 本次改动触及的函数必须达标（要 merge-base） |
| `quality gates (config/gates.yaml)` | — | 覆盖率 80 + vulture 死代码（全量 pytest，CI 跑） |
| `affected tests` | full | 按导入图挑受影响测试（挑不出或基准缺失则全量） |
| `openjudge suite validate` | full | 题库结构 + 覆盖率基线 |
| `openjudge D-track smoke` | full | 离线输入管线真跑 |
| `memory eval` | full | 确定性记忆评测 |
| `prompt contract lint` | full | 提示词与能力矩阵自洽 |
| `secret scan` | fast | 提交内容里的凭据形状 |
| `gate plan consistency` | full | 门禁清单三处一致 |
| `dependency scan` | — | 漏洞库（基线外新增阻断） |
| `web lint` / `web typecheck` | full | ESLint / `tsc --noEmit` |
| `web test` / `web build` | — | Vitest 覆盖率 ≥65 / 产物构建 |

本地装一次钩子（每个克隆都要做）：

```bash
python scripts/install_hooks.py          # core.hooksPath = .githooks
python scripts/local_gate.py fast        # 等价 pre-commit
python scripts/local_gate.py full        # 等价 pre-push
```

> **worktree 陷阱**：`pip install -e` 的 `.pth` 指向主仓库 `src/`，直接跑 pytest 测的是主仓库源码。在 worktree 里要显式覆盖：`PYTHONPATH=src <venv>/python -m pytest ...`（或在 worktree 内 `uv sync`，它的 editable 指向当前 checkout）。全量 pytest 约两分半，所以不在本地门禁里，用 `python scripts/run_affected_tests.py` 按改动挑子集。

### CI（`.github/workflows/`）

`ci.yml` 9 个 job，PR 上开并发取消，依赖按 `uv.lock` 安装：

| Job | 何时跑 | 内容 |
|---|---|---|
| `changes` | 总是 | `dorny/paths-filter` 判定本轮改到的是代码 / 前端 / 依赖；分类失败时下游一律照常跑（fail-open） |
| `policy` | 总是 | `uv lock --check`、gate-plan 一致性、行尾、secret scan。只改文档的 PR 也保留凭据与行尾检查 |
| `lint` | 代码改动 | ruff、format、lint-imports、各类棘轮、python standards、复杂度（含 PR diff）（需前端依赖：复杂度门禁调 ESLint 测认知复杂度） |
| `types` | 代码改动 | `mypy src` |
| `test` | 代码改动 | 全量 pytest + 覆盖率 80 + vulture（`check_gates.py --only coverage --only dead_code`） |
| `eval` | 代码改动 | 题库 validate、D-track 冒烟、记忆评测、提示词 lint |
| `dependencies` | 依赖改动 | `uv export` 出锁文件依赖 → `pip-audit --no-deps` + npm 漏洞扫描（要联网，扫描器装在独立的 `.audit-venv`） |
| `frontend` | `web/**` 改动 | `npm run lint` / `typecheck` / `test:coverage` / `build` |
| `quality` | 总是 | 汇总上述全部 job 的结论（**必过**，`required_approving_review_count=0`）：`changes` / `policy` 必须成功，其余 `success` 或 `skipped` |

> 为什么不在 workflow 触发层用 `paths-ignore`：被整条跳过的 workflow 不会给必需检查 `quality` 上报结论，PR 会永远卡在 pending。改动分类必须放在 job 里做。

夜间任务：

- `nightly.yml` 03:17 UTC：架构演化观测（变更耦合 / 模块度，只报告）与核心域变异测试（`capability` / `execution` / `workspace`，45 分钟预算）。
- `openjudge-nightly.yml` 03:30 UTC：真实模型跑评测（`--concurrency 4 --exit-on fail`，90 分钟），上传 `summary.json` / `report.md` / `traces.jsonl`，失败时开/更新 issue。

---

## 目录结构

```
devops-agent/
├── pyproject.toml                 # 打包 + 依赖 + ruff/mypy/coverage/mutmut 配置
├── config/                        # 仓库基线（可评审、可 diff）
│   ├── architecture.yaml          # 模块图、表归属、体积/内聚阈值（唯一事实源）
│   ├── gate-plan.yaml             # 门禁清单（CI 与本地共用）
│   ├── gates.yaml                 # 质量阈值（覆盖率/复杂度/行数/前端）
│   ├── policy.yaml                # 确认协议：高危正则、作用域、永不沉淀
│   ├── model.yaml                 # 模型参数部署默认
│   ├── model_prices.yaml          # 单价表（默认空）
│   ├── models.yaml                # 模型能力校准表
│   ├── providers.yaml             # 多网关注册表（默认空 = 单网关）
│   ├── workspaces.yaml            # 工作区部署默认（默认开启）
│   ├── capability.yaml            # 能力中心部署默认
│   └── *-baseline.json            # 行数 / 复杂度 / 架构 / 依赖 / 体积棘轮基线
├── eval/
│   ├── fixtures/                  # 本地仓库样本
│   ├── openjudge/                 # 5 赛道 90 例、plan 权重、覆盖率基线、rubric
│   ├── memory/                    # 记忆评测计划与用例
│   └── lint-baseline.json         # 已接受的存量 lint 违规
├── scripts/                       # 门禁脚本（check_* / local_gate / install_hooks / run_affected_tests）
├── docs/
│   ├── adr/                       # 0001–0011 架构决策
│   ├── specs/                     # 0001–0028 规格
│   └── wiki/                      # 分层讲解：Architecture / Permissions / Observability-and-Eval / Frontend / Development-Workflow / Quality-Gates / Testing / Python-Standards
├── docker/
│   ├── sandbox.Dockerfile         # 预配置沙箱黄金镜像
│   ├── export_gateway_assets.py    # 构建期导出 gateway 脚本
│   └── README.md                  # 构建与推送说明
├── src/devops_agent/              # 19 个模块（见架构一节）
│   ├── app/                       # 组合根：create_app / 路由挂载 / 生命周期 / 依赖容器
│   ├── contract/ records/ ports/  # 共享内核
│   ├── config/ storage/           # 配置中心与共享持久化
│   ├── permission/ capability/ tooling/ execution/ security/ input/ workspace/ memory/ model/
│   ├── conversation/              # 会话、run 编排、SSE、压缩、装配
│   ├── telemetry/ evaluation/     # 观测旁路与评测子应用
│   └── devtools/                  # 提示词 lint
├── web/                           # React 18 + TS + Vite 前端
├── tests/                         # unit / integration / eval / fixtures
├── skills/.seed/                  # vendored 技能模板（capability-manager / python-architect / …）
└── workspace/                     # 运行态：observability.db、config.db、附件、评测报告（不提交）
```

---

## Roadmap

已完成：SSE 网关与显式依赖容器、会话隔离与快照重建、5 档权限、确认挂起/续跑、7 阶段输入管线与密钥保险箱、模型参数多层解析与多网关目录、一工作区一代码库 + 沙箱 seed/patch 回灌、能力中心（MCP / 技能）、三层记忆与记忆评测、端到端可观测性与前端、题库 + 判卷 + 裁判 + 校准 + 基线对比 + 静态 lint 的评测闭环。

尚未实现：

1. **首个业务域闭环**：给 `delivery` / `schedule` / `debug` 写真实业务工具 + system_prompt + 评测用例（当前是通用 Agent；交付页是示例数据）。
2. **多 Agent 编排接线**：`conversation/runtime/supervisor.py` 的 `TeamPipeline` / `GoalPipeline` 只有工厂，未接到请求链路。
3. **记忆后端**：`mem0` / `agentic` 未接入（配置后降级为 `local`）；跨机器沙箱与镜像版本管理。
4. **评测补齐**：C 赛道只有 14 例；重复运行/随机种子（flaky 检测）、成本核算与 git SHA 溯源仍缺。
5. **技能沉淀**：`skills/` 与 `config/agents/` 的能力配置化（目前只有内置技能与导入流程）。

---

## 仓库约定

- **一切改动走 worktree 分支 + PR**：`main` 受分支保护，禁止直推、强推与 `--no-verify`；CI `quality` 必过。流程细则见 [AGENTS.md](AGENTS.md)。
- 运行态写 `workspace/`（已 gitignore），源码改动才进 git。
- 全仓库 LF（`.gitattributes`），CI 有专门的行尾门禁。
- 设计文档：[docs/adr](docs/adr)、[docs/specs](docs/specs)；分层讲解见 [docs/wiki/Home.md](docs/wiki/Home.md)。
- 前端改动用 `modern-web-guidance` 技能校验；Python 改动按 [python-architect](skills/.seed/python-architect/SKILL.md) 规范。
