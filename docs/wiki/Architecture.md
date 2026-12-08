# 架构

## 0. 模块化单体 + 模块内六边形（ADR-0006）

后端按业务能力垂直切模块。每个模块自带 domain / application / adapters，HTTP
端点只出现在模块的 `adapters/http.py`；模块之间只走公共 API；`app/` 是唯一组合根。
**唯一事实源是 `config/architecture.yaml`**，由 `scripts/check_architecture.py` 与
`lint-imports` 在 CI 中强制（`migration.enforce_module_rules: true`、
`enforce_public_api: true`）。

`ring` 是依赖方向：ring 小的不能依赖 ring 大的。共 20 个包：

| Ring | 模块 | 允许依赖 | 一句话职责 |
|---|---|---|---|
| 0 | `contract` | — | 线协议、错误码、SSE 帧名、事件类型、工具名 |
| 0 | `records` | contract | 跨模块共享的持久化记录模型 |
| 1 | `ports` | contract, records | RunTracker / EventBus / Clock / CapabilityRunner 等端口 |
| 1 | `config` | contract | 配置声明（注册表）、环境变量 Broker、加载、体检 |
| 1 | `storage` | contract, records, config | 进程内唯一 SQLite 连接、建表与按域读写门面 |
| 2 | `permission` | contract, config | 档位、风险分级、确认规则、shell 词法、路径判定 |
| 2 | `capability` | contract, config, ports, storage, security | MCP / 技能 / 绑定 / 审计；执行走端口 |
| 2 | `tooling` | contract, config, permission, input, ports, capability | 工具名、schema、选择、`web_search`、能力合并 |
| 2 | `execution` | contract, config, ports, security | 沙箱与执行边界、子进程兼容层 |
| 2 | `security` | contract, config, ports, storage | 脱敏、密钥保险箱、工具边界中间件 |
| 2 | `input` | contract, config, ports, security | 7 阶段输入管线与附件 |
| 2 | `workspace` | contract, config, ports, storage, security | 工作区、git、沙箱 seed / sync / patch 回灌 |
| 2 | `memory` | contract, config, ports, storage, input | 短期 / 情节 / 长期记忆、预算、观察、健康 |
| 2 | `model` | contract, config, ports, storage | 模型参数解析、多网关注册表、能力卡与发现 |
| 3 | `workflow` | contract, config, storage | 任务 / 运行 / 阶段 / 产物 / 审批五类实体 |
| 3 | `conversation` | 内核 + 全部 ring 2 能力模块 + telemetry | 会话、run 编排、SSE、确认生命周期、压缩 |
| 3 | `telemetry` | contract, records, ports, config, storage | 运行记录、span、健康分、成本、只读 API |
| 3 | `evaluation` | 内核 + conversation / memory / tooling / model / input / permission | 评测子应用（题库、裁判、报告、记忆评测） |
| 4 | `devtools` | contract, permission, tooling, model, conversation, evaluation | 提示词静态 lint 等开发工具 |
| 5 | `app` | `*` | 组合根、启动、路由挂载、显式依赖容器 |

约束（CI 硬校验）：

- 依赖方向构成 DAG（`module_cycles: 0`）；`src/devops_agent/*.py` 只允许 `__init__.py`
  （`root_modules: 0`）。
- 跨模块只能 import 对方 `__init__.__all__` 中的符号，禁止深导入（`deep_imports: 0`）。
- 一个表只有一个可写模块（`table_write_exceptions` 必须写原因，修掉即删）。
- HTTP 路由只出现在模块的 `adapters/http.py`（`apirouters_outside_adapters: 0`）。
- 子包级扇出单列：`conversation/application` 8、`conversation/runtime` 10、
  `conversation/http` 12 —— 模块级 `max_module_deps` 会把 adapters 的合法组合算到
  conversation 头上。

> `settings` **不是模块**。模型参数的 KV 账本表 `settings` 归属 `model.settings`，
> 运行期配置覆盖在 `config/store/`。

## 1. 实际分层

```
app/                create_app() + ApplicationContainer（显式依赖容器，ADR-0009）
 ├─ routes.py       ROUTES = _BUSINESS_ROUTES + _GATEWAY_ROUTES，只做 include_router
 ├─ container.py    AppState / AppContainer.resolve(类型) —— 装配不散落在各模块
 └─ lifecycle.py    startup 探测沙箱、告警缺依赖、装子进程兼容层

conversation/http/  端点 + 请求体 + 依赖取用（stream / confirm / sessions / health /
                    context / model_config / payloads / request_context）
conversation/application/  编排（orchestrate / lease / ports / sse / input_prep）
conversation/runtime/      框架适配（assembly / scope_runtime / chat_model / ...）

能力模块（ring 2）：permission / capability / tooling / execution / security /
                    input / workspace / memory / model / workflow
旁路与子应用（ring 3）：telemetry / evaluation
```

三条硬约束：

1. **`conversation/application` 不 import 框架，也不 import FastAPI 与
   `runtime/` / `http/` 适配器**（`.importlinter` 三条 forbid 契约）。它只认
   `conversation/ports.py` 的 `AgentRuntime` 协议与普通 dict 事件。
2. **编排与执行分离**：`orchestrate` 决定「下一步做什么」，`execution/manager.py`
   与 `execution/boundary.py` 决定「在哪执行」。
3. **框架隔离覆盖面**：当前 27 个文件 import `agentscope`（`framework_files: 27`、
   `framework_import_sites: 55`，见 `config/arch-baseline.json` 棘轮），分布在
   conversation/runtime、execution、memory、permission/compile|decide、
   security/middleware、tooling、model/catalog/kinds。AGENTS.md §3.1 已不再维护
   固定的「装配模块白名单」，改为按契约隔离（`devtools.prompt_lint` / `input` /
   `telemetry` / `workspace` / `permission.model` / `model.settings` /
   `conversation.application` 不得依赖框架）。

> `conversation/runtime/events.py` 刻意不 import 框架：它先试
> `model_dump(mode="json")`，拿不到就走 duck typing，所以单测可以用假事件对象。

## 2. 一次请求的完整链路（`POST /run/stream`）

端点函数是 `conversation/http/stream.py::run_stream`，docstring 里已写明三步。

| 步骤 | 代码位置 | 说明 |
|---|---|---|
| 1. 解析请求 | `conversation/http/payloads.RunRequest` | `session_id` / `user_input` / `attachments` / `permission` / `web_search` / `workspace_id` / `agent_id` / `workflow_run_id` |
| 2. 就绪探针 | `request_context.sandbox_ready` | 执行面初始化未完成 → 503 `sandbox_initializing`；初始化失败带上失败码 |
| 3. 档位校验 | `request_context.profile_or_403` | 未开放档 → 403 `permission_not_available`，不静默降级 |
| 4. 工作区解析 | `request_context.resolve_workspace` | 会话绑定 / 请求指定 / 默认 |
| 5. 执行面 | `request_context.execution_for` | 按工作区与沙箱模式取执行目标，失败映射为失败码 |
| 6. 取租约 | `application/lease.open_lease` → `claim_entry` | 命中复用；档位或联网开关变了就重建（从 `session_states` 快照） |
| 7. 并发互斥 | `claim_entry`（同步） | 同会话第二次请求 → 409 `session_busy`，在返回响应前判 |
| 8. 首帧心跳 | `orchestrate._guarded` | 先发 `PING_FRAME`，再进 `body()` |
| 9. 结清遗留挂起 | `orchestrate.settle_abandoned` | 上一轮停在 ASKING 时按**拒绝**结清，最多 `settle_rounds` 轮 |
| 10. 输入管线 | `orchestrate.prepare_payload` → `input.prepare()` | 7 阶段；帧推前端并进 recorder；只有 `prepared.text` 进模型 |
| 11. 运行事件流 | `application/ports.RuntimePort` → `runtime/scope_runtime` | 框架事件 → `event_to_dict()` → dict → SSE 帧 |
| 12. 收尾 | `orchestrate.finish_or_park` | 决策在纯函数 `decide_ending`：有挂起 → `event: parked`；否则 `finish_frame` → `event: done` |
| 13. finally | `application/lease.SessionLease.close` | 兜底终态 `FAILED` + 快照落库 + 放锁 + `flush_pending` |

`_guarded` 捕获一切异常后先 `recorder.finish(FAILED)` 再发 `error_frame`，任何路径
都会进入 `finally` 放锁 —— 否则会话会永久 busy。

输入阶段失败不阻断对话：`application/input_prep.prepare_input` 捕获异常后返回
`None`，`prepare_payload` 保持原始输入。

## 3. 模块职责（按实际包）

### conversation/http/

| 文件 | 唯一职责 |
|---|---|
| `stream.py` | `POST /run/stream`：解析 → 校验（档位 / `agent_id` / 沙箱就绪）→ 租约 → 交给编排 |
| `confirm.py` | `GET /run/{run_id}/pending`、`POST /run/{run_id}/confirm` |
| `sessions.py` | `GET /api/permissions`、`POST /api/session/{id}/permission`（运行中切档） |
| `context.py` | `GET /api/context`：系统提示词原文、按档装配的工具 schema、前缀指纹 |
| `model_config.py` | `/api/model-config*` 与 `/api/session/{id}/model-config` |
| `health.py` | `GET /ready`（能否接对话）、`GET /health`（runtime / session / model / sandbox / config / memory / capability / tools） |
| `request_context.py` | 依赖取用：`profile_or_403` / `registry_of` / `settings_of` / `execution_for` / `sandbox_ready` / `with_end_sync` |
| `payloads.py` | 请求体模型 |

路由模块的走样判据：**出现 `if` 分支或 `try`，就说明有逻辑放错了层**。

### conversation/application/

| 文件 | 职责 | 关键符号 |
|---|---|---|
| `orchestrate.py` | 一轮编排 | `run_turn` / `resume_turn` / `_guarded` / `settle_abandoned` / `prepare_payload` / `finish_or_park` / `finish_frame` / `park` / `decide_ending` / `RunLimits` / `Ending` |
| `lease.py` | 会话租约 | `open_lease` / `claim_entry` / `hold` / `SessionLease.close` |
| `ports.py` | 运行时能力面 | `RuntimePort`（`resumable` / `pending` / `resume` / `snapshot` / `params_record` / `web_search`） |
| `sse.py` | 保活 | `frames()`：队列 + 心跳泵，异常透传给下游重抛 |
| `input_prep.py` | 输入准备（失败即退化） | `prepare_input` / `load_attachments` / `redact_for_record` |

`RunLimits` 的五个字段全部来自配置 `GatewayStreamPolicy`：`ask_limit=3`、
`park_ttl_seconds=600`、`settle_rounds=2`、`heartbeat_seconds=15.0`、
`on_counter_unavailable="reject"`。

### conversation/runtime/

| 文件 | 职责 | 关键事实 |
|---|---|---|
| `assembly.py` | Agent 装配 | `build_agent` / `build_agentscope_runtime` / `session_runtime_factory`；`PROFILE_KEY = "permission_profile"`；`_apply_definition` 按 `agent_key` 收窄工具集与提示词，`_driver_for` 决定单 Agent / 编队 |
| `chat_model.py` | 模型与上下文配置 | `build_chat_model` / `build_context_config` / `wire_sha`；模型实例按签名缓存 |
| `scope_runtime.py` | 框架运行时适配 | `apply_profile()` 逐字段写回引擎上下文并重建 toolkit；`participants_of` 让确认桥覆盖编队内每个 Agent |
| `bootstrap.py` | 运行时选择与自述 | `select_runtime` / `describe_runtime` / `describe_sandbox` / `warn_*` |
| `confirm_bridge.py` | 确认协议桥 | 多参与者：按 `reply_id` 分组返回 `UserConfirmResultEvent`，`interrupt_events()` 逐参与者中止 |
| `prompt.py` | 系统提示词 | `build_system_prompt` / `prompt_fingerprint` / `prompt_bytes_sha` |
| `profile_note.py` | 档位说明 + 联网说明 | 追加在消息末尾保前缀缓存；`set_profile()` / `set_web_search()` |
| `workspace_note.py` | 工作区说明 | 会话绑定工作区时下发路径与状态 |
| `compression.py` | 压缩中间件 | 钩子无事件通道，由运行时 `drain()` 补帧 |
| `snapshot_codec.py` | 快照编解码 | 会话状态落 `session_states` |
| `events.py` | 事件转译 | `event_to_dict`；`SPAN_EVENT_TYPES` 决定哪些落 span |
| `supervisor.py` | `TeamPipeline` / `GoalPipeline` 装配 | `PipelineSpec` / `build_pipeline` / `pipeline_root` / `participants_of`；由 `assembly._driver_for` 调用，`pipeline=None` 时是单 Agent |

`conversation/sessions.py` 里的 `SessionRegistry`（`max_entries=16`）提供
`acquire/peek/switch/apply_model_params/broadcast_model_defaults/flush_pending/save/drop`；
`SessionEntry` 持有 `lock` / `model_overrides` / `workspace_id` / `execution_host` /
`pending_model` / `agent_key`。`agent_key` 参与 `_reusable` 判定：同一会话换 Agent 会重建
运行时（工具集、提示词、`max_iters` 都来自 `config/agents/*.yaml`）。

### Agent 身份与编队（`config/agents.py` + `runtime/supervisor.py`）

`config/agents/*.yaml` 定义六类 Agent（`dev` / `ops` / `test` / `review` / `product` /
`orchestrator`），字段 `key` / `name` / `description` / `system_prompt` / `tools` /
`max_iters`。`config/agents.py` 是唯一加载器：

- `DEFAULT_AGENT_KEY = "dev"`；没配 `agents/` 目录时只有内置的 `dev`，不报错。
- `load_agent(key)` 未知 key 抛 `UnknownAgent` → `POST /run/stream` 返回 400
  `agent_not_found`（`http/stream.py::_agent_or_4xx`）。
- `effective_tools(definition, profile.tools)` 取**档位工具集与 Agent 工具集的交集**：
  Agent 声明了 `tools` 就收窄，`tools: []` 表示不给工具（`orchestrator` 只分派）。
- `definition_prompt(definition, base)` 把角色提示词拼在系统提示词前面。
- `max_iters` 非空时覆盖 `ModelPlan` 的最大迭代数。

编队放在 `supervisor.py`：`PipelineSpec(kind="single"|"team"|"goal")` +
`build_pipeline` 返回 `Agent` / `TeamPipeline` / `GoalPipeline`。
`build_agentscope_runtime(pipeline=...)` 只在测试与调用方显式传入时生效；HTTP 入口
（`session_runtime_factory`）目前不传 `pipeline`，`workflow_runs` 的 `pipeline` 列只是
排队记录，执行器尚未提供。多参与者确认已经落地：`ConfirmBridge` 收
`participants_of(driver)`，`resume` 把决策按 `reply_id` 分组，`interrupt()` 逐参与者发
`UserInterruptEvent`。

### 为什么 `_state_for` 用 `profile.key` 而不是 `mode`

`workspace` 与 `execute` 的 `mode` 都是 `accept_edits`。只比 `mode` 会得出
「没换档」的结论 → `execute` 档的 `command_allowlist` 从不装配，旧档攒下的
`allow_rules` 还留着。所以快照里记的是 `permission_profile` 这个档位 key。

`Agent` 构造时 `PermissionEngine(self.state.permission_context)` 持有的是**对象引用**，
因此会话中切档必须逐字段写回（`apply_profile`），不能整体替换对象 —— 换对象后引擎
仍按旧上下文判定，界面却显示新档。

### tooling/

`contract/__init__.py` 是工具名的唯一事实源：

```python
READONLY_TOOL_NAMES = ("bash", "read", "glob", "grep")
WRITE_TOOL_NAMES = ("write", "edit")
GITOPS_TOOL_NAMES = ("git_push", "gh_pr_create")
SEARCH_TOOL_NAME = "web_search"
```

`tooling/catalog.py::build_toolkit_for(names, workdir, middlewares, *, scope, extra,
backend_factory, tool_cwd, skills, decision_sink)` 是档位切换唯一入口，未知工具名抛
`ValueError`。默认每个工具用一个 `_WorkdirBackend(cwd)`；容器模式传
`backend_factory` / `tool_cwd` 走执行面。敏感路径守卫 `SensitivePathGuard` 由
`build_guard` 挂在中间件最前面。

shell 统一用 `Bash`：`Bash` 会按命令判定只读（`ls`/`cat`/`git status` 直接放行），
`PowerShell` 每条命令都返回 ASK；服务端没有确认通道时 ASK 会退化成静默结束。
`Bash` 在 Windows 走 `cmd /c`，POSIX 走 `/bin/sh -c`。

`Grep` 依赖外部 `rg`，缺失时表现为 `exit 127`；`tooling/preflight.py` 用
`shutil.which` 在启动时探测（`rg` / `git` / `gh`），经 `/health` 与
`/api/tools/preflight` 暴露，缺失的工具从清单里剔除并在档位说明里标「不可用」。
`git_push` / `gh_pr_create` 在 `tooling/gitops.py`，同样做参数校验；本地执行走
`asyncio.to_thread`，容器内走 `backend.exec_shell`，两条路径都不阻塞事件循环。

### input/

`pipeline/prepare.py::prepare()` 串起 7 阶段：
`normalize → detect → expand → attach → redact → budget → compose`。

| 常量 | 值 | 出处 |
|---|---|---|
| `MAX_TOTAL_CHARS` | 24 000 | `pipeline/budget.py` |
| `MIN_MATERIAL_CHARS` | 200 | `pipeline/budget.py` |
| `MAX_REFERENCES` | 5 | `pipeline/detect.py` |
| `MAX_FILE_BYTES` | 256 KiB | `pipeline/fetch.py` |
| `FETCH_TIMEOUT_SECONDS` | 5.0 | `pipeline/fetch.py` |
| `FETCH_MAX_BYTES` | 512 KiB | `pipeline/fetch.py` |
| `CHARS_PER_TOKEN` | 4 | `pipeline/model.py` |

`compose` 不只拼材料，还拼「**本轮未能取到的材料**」清单（`render.py::_render_misses`）。
引用抓取失败若只写进阶段详情（前端可见、模型不可见），模型不知道自己缺了什么，
会自己 `curl` 同一地址、换 shell 重试。清单带停止规则：同一目标失败两次就停、
基于已有材料回答并说明缺什么；清单本身也过脱敏。

`attachments.py`：`MAX_UPLOAD_BYTES = 10MB`、`MAX_ATTACH_CHARS = 40_000`、
`MAX_ATTACHMENTS = 8`、`RETENTION_DAYS = 7`。

### 联网检索（工具化）

`DEVOPS_AGENT_SEARCH_MODE` 的三种取值由 `tooling/web_search.py` 统一解读
（`search_mode()` / `build_backend()`）：模型请求体、工具注册、提示词三处都读它，
分散读环境变量会出现「请求里没检索、提示词却说已联网」。

| 模式 | 请求体 | 工具 |
|---|---|---|
| `tool`（默认） | 不带任何检索字段 | 注册 `web_search` |
| `provider` | `enable_search`（+ `forced_search`） | 不注册 |
| `off` | 不带 | 不注册 |

`web_search` 工具实例由运行时持有（`_search_tool`），因为预算要按 run `reset()`；
`build_toolkit_for(..., extra=)` 是给「已构造好的实例」留的口子，保证预算对象与
toolkit 里的是同一个。

### 轨迹里的检索

`web_search` 走正常 Toolkit 调用，所以自动进 Agent 的 `state.context` →
`evaluation/harness.py::_absorb_block` → `trace.tool_calls`。工具输出首行是
`backend=… hits=… elapsed=…`，因此 200 字符的摘要也保留了「这次检索发生了什么」。

`evaluation/metrics.py::search_stats` 从这些记录投影出 `summary.searches`
（`calls` / `empty` / `failed` / `budget_exhausted` / `cases` / `queries`），判分与
成本核算不必再翻每条 tool_call。它按首行契约做字符串判定，两侧改格式必须一起改。

`provider` 模式的联网说明由 `ProfileNoteMiddleware` 追加在消息末尾（`tool` 模式不
追加：工具描述已经说明何时调用，多一条尾部消息只会让前缀缓存每轮失效）。

### security/

`vault.py`（Fernet 加密列 `secrets` 表）、`capture.py`（识别凭据）、
`middleware.py`（工具边界解密）、`redaction.py`（脱敏）、`adapters/http.py`
（写/取/列/删）。占位符 `{{secret:NAME}}` 的语法在 `vault.PLACEHOLDER_PATTERN` 与
输入管线各写一份，由一条对账测试钉住。

### execution/ 与 workspace/

`execution/manager.py` 是执行面门面（`Mode = Literal["local","docker","opensandbox"]`），
实际职责拆在 5 个协作者：`resolver.py`（模式解析 + 负缓存 + 必选兜底）、`creation.py`
（工作区工厂与失败分类）、`pool.py`（按 host/bind_key 的实例缓存与回收）、`status.py`
（`/health` 状态组装）、`failures.py`（错误码与提示）。`execution/boundary.py` 只有工厂：
`build_local_workspace` / `build_docker_workspace` / `build_opensandbox_workspace`；
`execution/probes.py` 探测 docker CLI / opensandbox 包，`execution/target.py` 做
框架工作区类型识别，`execution/subprocess_compat.py` 补 Windows 事件循环的子进程
兼容层。三种模式都**已接线**，`/ready` 如实报告初始化与失败码。

`workspace/` 管工作区生命周期（导入 / 克隆 / worktree）、沙箱 seed / sync /
patch 回灌（`sandbox_runtime.py` 是其中最大的一块）、会话绑定与状态。

### memory/

`runtime.py::MemoryRuntime` 由 `conversation/runtime/assembly.py` 在
`policy.enabled` 时装配；短期裁剪 `short_term.py`、情节摘要 `summarize.py`、
长期检索 `long_term.py` + `bm25.py`、预算 `budget.py`、观察 `observer.py`。
`ledger.py` 只有 Mem0 工厂，**仅测试引用**。

### config/

配置**物理上**按信任边界分开（`config.db` 放运行期策略、`policy.yaml` 放安全域
知识、`gates.yaml` 放构建期契约、`.env` 放凭据），**契约统一**（ADR-0010）：

| 位置 | 唯一职责 |
|---|---|
| `config/registry.py` | 全量配置键的**唯一声明**：class / 默认值 / 来源 / hot / owner / 写入口 |
| `config/environment.py` | 环境变量的唯一读取入口（Broker）：统一解析、密钥脱敏 |
| `config/schema.py` | pydantic 模型与代码默认值（默认层的唯一出处） |
| `config/store/` | 四层合流、写入事务、审计（`schema.py` 建 `config_entries` / `config_domains` / `config_audit`） |
| `config/doctor.py` | 体检：逐键的值 / 来源 / 存储 / hot / owner |
| `config/__main__.py` | CLI：`doctor` / `export` |

两处容易踩的点：

- 合流顺序以 `config/store/layers.py` 为准：**默认 ← yaml ← config.db ← env**。
- `config/store/schema.py` 里有一处直读 `os.environ` 取 `DEVOPS_AGENT_CONFIG_MODE`，
  是 `scripts/check_env_reads.py` 的显式例外（配置库自身要先决定「用哪个库」）。

两条 CI 门禁守着契约：`scripts/check_env_reads.py`（业务模块不得直读
`os.environ`）与 `scripts/check_baseline_duplicates.py`（运行期基线不得复制代码
默认值）。查「这个值哪来的」用 `python -m devops_agent.config doctor` 或
`GET /api/config/tree`。

## 4. 已知的结构性问题

| 现象 | 位置 | 影响 |
|---|---|---|
| 单文件偏大 | `workspace/adapters/sandbox_runtime.py` 907、`storage/repository/workspaces.py` 645、`storage/repository/db.py` 604、`telemetry/adapters/http.py` 511 | 都在软线 800 以下或刚过软线；超过 1200 硬线才失败，且须在 `config/size-baseline.json` 登记。`execution/manager.py` 已由 SPEC-0029 Phase D2 从 732 行拆到 151 行（门面 + 5 个协作者） |
| 只装配未接线 | `memory/ledger.py`；`supervisor.py` 的编队能力（HTTP 入口不传 `pipeline`，`workflow_runs` 无执行器） | 架构图上有、运行链路上没有，容易误判能力 |
| 模块依赖超目标 | 实测 `max_module_deps: 13`（目标 8） | `config/arch-baseline.json` 棘轮只允许下降 |
| 碎片文件超目标 | 实测 28 个（目标 25） | 同上；`__main__.py` 不计入（SPEC-0028） |
| HTTP 路由总数 | 实测 20 个 `APIRouter` 实例 | 全部在 `adapters/http.py`，`apirouters_outside_adapters: 0` |
