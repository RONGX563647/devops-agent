# SPEC-0030：软件工厂化改造（需求 → 开发 → 评审 → 部署 → 运维）

- 状态：方案（待评审，未实施）
- 日期：2026-12-07
- 基线：`origin/main@89f1140`
- 关系：承接 SPEC-0024（能力中心）、SPEC-0026（工作区与沙箱绑定）、SPEC-0028（零解释性注释）、ADR-0006（模块化单体）、ADR-0007（内聚优先）；对应 README Roadmap 第 1、2、5 项。
- 范围：新增 `src/devops_agent/workflow/**`；改 `conversation/runtime/**`、`conversation/application/**`、`conversation/http/payloads.py`、`tooling/**`、`config/agents/**`、`config/architecture.yaml`、`storage/repository/**`、`app/**`；不改 `web/src/pages/delivery/**` 的数据源。
- 触发来源：把当前「通用 Agent + 交付域示例页」升级为可运行的五角色软件工厂；本 SPEC 只定义设计，不写业务代码。

---

## 0. 结论

底座已经具备执行、隔离、权限、能力、记忆、评测与可观测，缺的是**组织层**：

| 决策 | 内容 |
|---|---|
| D-1 | 用 AgentScope 2.0.12 内置 `TeamPipeline` 做五角色编排（leader 派单、成员独立上下文、只回传结论），用 `GoalPipeline` 做阶段内「执行-验证」循环。 |
| D-2 | 新增 `workflow` 模块与 `workflow_tasks / workflow_runs / workflow_stages / workflow_artifacts / workflow_approvals` 五张表；阶段产物落库并可机器校验。 |
| D-3 | Agent 身份从代码硬编码移到 `config/agents/*.yaml`；`RunRequest` 增加 `agent_id`；`ConfirmBridge` 从单 agent 改为按 `reply_id` 路由到参与者集合。 |
| D-4 | 长任务用 `asyncio.create_task` + 落库 + 轮询/重连，**不引入 Temporal**；断连语义从「中止」改为「脱离但继续跑」。 |
| D-5 | 第一版只支持单 worker；进程内会话锁与离屏任务的生命周期边界写进文档，不以横向扩展为假设。 |

一句话：**先把「谁在干活、干到哪一步、产物是什么」变成数据库事实，再把 Pipeline 接上去。**

---

## 1. 现状判定

### 1.1 已有什么

| 能力 | 事实 | 证据 |
|---|---|---|
| 沙箱执行面 | 本地 / Docker / OpenSandbox 三档执行目标，工具 cwd 与宿主 cwd 分离 | `src/devops_agent/execution/target.py`、`src/devops_agent/workspace/sandbox*.py` |
| Git worktree | 已能创建、删除、探测、取 diff、应用 patch；`worktree_add` 会关闭目标工作树的钩子 | `src/devops_agent/workspace/git.py:201-228` |
| 权限档位 | `readonly / workspace / execute / auto / unrestricted` 五档，工具集与 scope 同源 | `src/devops_agent/permission/model.py:35-90` |
| 能力中心 | MCP / Skill 的注册、启停、探测、会话级绑定、审计 | `src/devops_agent/capability/service.py`、`config/architecture.yaml:50` |
| 记忆 | 短 / 中 / 长三层，压缩与记忆评测计划 | `src/devops_agent/memory/**`、`eval/memory/plan.yaml` |
| 评测 | 题库、判卷、裁判、基线对比 | `src/devops_agent/evaluation/**` |
| 可观测 | `runs / spans` 落库，SSE 事件转帧，前端轨迹 | `src/devops_agent/storage/repository/db.py:69-122`、`conversation/runtime/events.py` |
| 确认挂起 | 工具级 HITL：挂起、过期、确认后续跑 | `conversation/runtime/confirm_bridge.py`、`conversation/application/orchestrate.py` |
| Pipeline 工厂 | `TeamPipeline` / `GoalPipeline` 有薄封装，但只被测试引用 | `conversation/runtime/supervisor.py`、`tests/unit/test_runtime.py:74-83` |

### 1.2 缺什么

| 缺口 | 事实 | 证据 |
|---|---|---|
| 无 Agent 实体 | `config/agents/` 只有 `.gitkeep`；装配时 `name="devops"` 写死 | `config/agents/.gitkeep`、`conversation/runtime/assembly.py:288` |
| 请求无 Agent 身份 | `RunRequest` 只有 `session_id / user_input / attachments / permission / web_search / workspace_id` | `conversation/http/payloads.py:6-16` |
| 无工作流实体 | SQLite 只有 `runs / spans / session_states / workspaces / capabilities` 等，没有任务、阶段、产物、审批 | `storage/repository/db.py:69-372`、`config/architecture.yaml:43-52` |
| run 绑 SSE 请求 | 端点返回 `StreamingResponse`，帧流直接包住 `run_turn` | `conversation/http/stream.py:42-96` |
| 断连即中止 | `SessionLease.close()` 在 `finally` 里 `finish(FAILED)` 并放锁 | `conversation/application/lease.py:25-36` |
| 无 push / PR 工具 | 工具工厂只有 `bash / read / glob / grep / write / edit` | `tooling/catalog.py:89-96` |
| TeamPipeline 未接线 | 生产代码没有引用，只有工厂与测试 | `conversation/runtime/supervisor.py`、`README.md:599` |
| 确认桥只支持单 agent | `ConfirmBridge` 持有单个 `agent`，`event()` 只填 `self._agent.state.reply_id` | `conversation/runtime/confirm_bridge.py:20-67` |
| 会话锁是进程内的 | `SessionEntry.lock: asyncio.Lock`；启动告警明确要求单 worker | `conversation/sessions.py:33-59`、`conversation/runtime/bootstrap.py:28-32` |
| 交付页是示例数据 | `/projects`、`/deployments` 等 8 个页面经 `demoStore` 读 `demoData.ts`；Notifications 用页面内状态；后端无 `/api/delivery/*` | `web/src/pages/delivery/useDeliveryContext.ts:3-17`、`web/src/pages/delivery/types.ts:1-5`、`web/src/App.tsx:44-52` |

结论：不是「缺一个页面」，而是缺**工作流实体 + Agent 身份 + 多参与者运行时**这三层事实。

---

## 2. 目标形态

### 2.1 五个角色

| 角色 | 配置 | 输入 | 产物 | 阶段 |
|---|---|---|---|---|
| 产品 | `config/agents/product.yaml` | 需求文档 / 对话 | 任务单（标题、验收标准、优先级） | 需求 |
| 测试 | `config/agents/test.yaml` | 任务单、仓库 | 测试报告（失败用例、日志、复现命令） | 测试 |
| 开发 | `config/agents/dev.yaml` | 任务单、测试报告 | diff / 分支 / 提交 | 开发 |
| 评审 | `config/agents/review.yaml` | diff、任务单 | 评审意见、放行或打回 | 评审 |
| 运维 | `config/agents/ops.yaml` | 部署单、探活结果 | 诊断结论、回滚或重启建议 | 部署 / 运维 |

Leader 是 `config/agents/orchestrator.yaml`，只负责派单与汇总，不直接改代码。角色名必须唯一且不等于 leader 名，这是 `TeamPipeline.__init__` 的硬校验（`agentscope/pipeline/_team_pipeline.py`）。

### 2.2 编排方式

| 模式 | AgentScope 类 | 用途 | 关键事实 |
|---|---|---|---|
| 单 Agent | `Agent.reply_stream` | 对话、问答、轻量任务 | 现有 `AgentScopeRuntime` 已支持 |
| 团队 | `TeamPipeline(leader, members)` | 五角色按阶段派单 | leader 通过外部工具 `TeamAssign` 派单；成员在各自上下文里跑，最终回复作为工具结果回传，leader 看不到中间步骤 |
| 目标循环 | `GoalPipeline(executor, verifier)` | 「开发修到测试通过」「运维修到探活通过」 | executor / verifier 必须产出结构化报告；`max_iters` 默认取 `load_model().max_iters_for("default")` |

约束：`TeamMember.agent` 的类型是 `Agent`，不是 Pipeline。`GoalPipeline` 不能直接塞进 `TeamPipeline` 当成员；它由 `WorkflowRunner` 在**阶段级**驱动，例如「开发阶段」内部先跑 `GoalPipeline(dev, test)`，再把最终 diff 作为团队产物交回 leader。

### 2.3 产物与审批

| 机制 | 设计 |
|---|---|
| 产物落库 | 每个阶段结束写 `workflow_artifacts`；`kind` 区分任务单 / 测试报告 / diff / 评审 / 部署单 |
| 机器校验 | 每类产物有最小字段集；缺字段视为阶段失败，不进入下游 |
| 阶段级 HITL | 阶段边界写 `workflow_approvals(kind='stage_gate')`，人批准后才进入下一阶段 |
| 工具级 HITL | 仍走 AgentScope `RequireUserConfirmEvent`，按 `reply_id` 路由到具体参与者 |
| 生产动作 | 部署 / 回滚 / 重启等 `deploy_gate`，`prod` 必须人工批准，`test` 可按策略自动 |

---

## 3. 数据模型

五张表全部归属新模块 `workflow`，DDL 由 `storage/repository/db.py` 的 `_SCHEMA` 扩展，读写函数放 `storage/repository/workflow.py`。

### 3.1 `workflow_tasks`

```sql
CREATE TABLE IF NOT EXISTS workflow_tasks (
    id TEXT PRIMARY KEY, project_ref TEXT NOT NULL DEFAULT '', title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '', acceptance TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft','ready','in_progress','review','done','cancelled','conflict')),
    priority TEXT NOT NULL DEFAULT 'P2' CHECK (priority IN ('P0','P1','P2','P3')),
    source TEXT NOT NULL DEFAULT 'manual'
        CHECK (source IN ('manual','agent_pm','agent_test','import')),
    created_by_type TEXT NOT NULL DEFAULT 'human' CHECK (created_by_type IN ('human','agent')),
    created_by TEXT NOT NULL DEFAULT '', assignee TEXT NOT NULL DEFAULT '',
    branch TEXT NOT NULL DEFAULT '', base_commit TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_tasks_status ON workflow_tasks(status, priority);
```

### 3.2 `workflow_runs`

```sql
CREATE TABLE IF NOT EXISTS workflow_runs (
    id TEXT PRIMARY KEY, task_id TEXT REFERENCES workflow_tasks(id) ON DELETE SET NULL,
    workflow_type TEXT NOT NULL CHECK (workflow_type IN ('single','team','goal')),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','running','parked','succeeded','failed','cancelled','interrupted')),
    session_id TEXT NOT NULL DEFAULT '', workspace_id TEXT NOT NULL DEFAULT '',
    leader_agent TEXT NOT NULL DEFAULT '', permission TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '', started_at TEXT, ended_at TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_status ON workflow_runs(status, created_at);
```

### 3.3 `workflow_stages`

```sql
CREATE TABLE IF NOT EXISTS workflow_stages (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    stage TEXT NOT NULL CHECK (stage IN ('requirement','design','dev','test','review','deploy','ops')),
    participant TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','running','parked','awaiting_approval',
                          'approved','rejected','succeeded','failed','skipped')),
    iteration INTEGER NOT NULL DEFAULT 1, input_json TEXT NOT NULL DEFAULT '{}',
    output_json TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '',
    started_at TEXT, ended_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_workflow_stages_run ON workflow_stages(run_id, stage);
```

### 3.4 `workflow_artifacts`

```sql
CREATE TABLE IF NOT EXISTS workflow_artifacts (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    stage_id TEXT REFERENCES workflow_stages(id) ON DELETE SET NULL,
    kind TEXT NOT NULL
        CHECK (kind IN ('task_spec','test_report','diff','review','deploy_order','evidence')),
    uri TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '',
    content_json TEXT NOT NULL DEFAULT '{}', validated INTEGER NOT NULL DEFAULT 0,
    validator TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_artifacts_run ON workflow_artifacts(run_id, kind);
```

### 3.5 `workflow_approvals`

```sql
CREATE TABLE IF NOT EXISTS workflow_approvals (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    stage_id TEXT REFERENCES workflow_stages(id) ON DELETE SET NULL,
    kind TEXT NOT NULL CHECK (kind IN ('tool_confirm','stage_gate','deploy_gate')),
    reply_id TEXT NOT NULL DEFAULT '', payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','approved','rejected','expired','superseded')),
    requested_by TEXT NOT NULL DEFAULT '', decided_by TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '', expires_at TEXT,
    requested_at TEXT NOT NULL, decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_workflow_approvals_pending
    ON workflow_approvals(status, expires_at);
```

### 3.6 归属与门禁

| 项 | 内容 |
|---|---|
| 模块 | `config/architecture.yaml` 增加 `workflow: {ring: 2, deps: [contract, config, ports, storage]}` |
| 表归属 | `tables.workflow: [workflow_tasks, workflow_runs, workflow_stages, workflow_artifacts, workflow_approvals, workflow_deploys]` |
| 为什么必须登记 | `scripts/arch_metrics.py:359-369` 的 `table_write_violations` 从 `storage/repository/*.py` 解析「仓储函数 → 表」，再按 `config/architecture.yaml` 的 `tables` 反查归属；未登记的表写不会得到归属，登记错则跨模块写直接失败 |
| 写入约束 | `WorkflowService` 是唯一写方；`conversation/runtime/workflow_runner.py` 只能调 service，不能直接 `repo.*` 写表，否则 source=`conversation`、owner=`workflow`，CI 判越权 |
| 读取约束 | 其他模块只经 `WorkflowService` 查询；跨模块读表不触发写门禁，但仍不得绕过 service 的字段校验 |
| 迁移 | `db.py` 用 `CREATE TABLE IF NOT EXISTS`；老库缺表按空工作流启动，不阻塞平台 |

---

## 4. 运行模型

### 4.1 三层运行时

| 层 | 运行时对象 | 入口 | 现有差距 |
|---|---|---|---|
| 单 Agent | `AgentScopeRuntime(agent=...)` | `stream(session_id, user_input)` | `agent` 名字写死为 `devops` |
| 团队 | `AgentScopeRuntime(pipeline=TeamPipeline(...))` | 同上 | 构造函数只收 `agent`；`_confirm` 只绑定单 agent |
| 目标循环 | `AgentScopeRuntime(pipeline=GoalPipeline(...))` 或 `WorkflowRunner` 直接驱动 | 阶段执行 | `GoalPipeline` 要求结构化报告，需接 `structured_schema` |

扩展方式：把 `AgentScopeRuntime` 的 `agent` 参数抽象成 `participant`，只要对象提供 `reply_stream` 且 `state` 可读即可。`stream` 内部从 `self._participant.reply_stream(msg)` 取事件，保持 `event_to_dict` 不变；`snapshot` 对团队模式暂不承诺，按参与者逐个快照是后续 PR。

### 4.2 多参与者确认

AgentScope 2.0.12 的真实行为（`agentscope/pipeline/_team_pipeline.py`）：

| 输入事件 | TeamPipeline 行为 |
|---|---|
| `UserConfirmResultEvent(reply_id=X)` | `reply_id != leader.reply_id` 时，找 `reply_id == X` 的挂起成员，把结果路由给它；leader 继续挂起，等成员跑完再把成员回复作为工具结果回填 |
| `UserInterruptEvent(reply_id=leader.reply_id)` | 先对每个挂起成员发 `UserInterruptEvent(reply_id=member.reply_id)`，再中断 leader；**所有挂起参与者一起中止** |
| 成员无 HITL 完成 | 最终 `Msg` 变成 `ToolResultBlock`，leader 只看到结论 |
| `reset_members=True`（默认） | leader 一次回复结束后清空所有成员上下文；跨阶段上下文必须靠产物传递 |

因此 `ConfirmBridge` 必须从「单 agent」改为「参与者集合」：

1. `awaiting_blocks()` 聚合 leader 与所有成员的 `state.get_awaiting_tool_calls(name)`。
2. `pending_calls()` 为每条待确认调用附加 `reply_id` 与 `participant`，前端卡片按参与者分组。
3. `event(decisions)` 改为 `events(decisions) -> list[UserConfirmResultEvent]`：按 `reply_id` 分组，每个 `reply_id` 一条事件；不能把多个参与者的结果塞进同一个事件，因为 `UserConfirmResultEvent` 只有一个 `reply_id`。
4. `resume(decisions)` 依次把每条事件喂回 `participant.reply_stream(event)`；`TeamPipeline` 自己完成路由。
5. 新增 `interrupt()`：向 leader 发 `UserInterruptEvent(reply_id=leader.state.reply_id)`，由 Pipeline 中止全部挂起成员。

`ConfirmRequest.results` 增加可选 `reply_id` 字段，缺省时按 `tool_call_id` 反查；服务端必须校验该 `tool_call_id` 属于对应参与者，防止跨参与者伪造确认。

### 4.3 Agent 身份

| 改动 | 位置 |
|---|---|
| 新增角色配置 | `config/agents/{orchestrator,product,test,dev,review,ops}.yaml` |
| 配置加载 | 新增 `src/devops_agent/config/agents.py`，按 `agent_id` 读取并校验 `name / description / system_prompt / tools / profile / model` |
| 请求字段 | `conversation/http/payloads.py` 的 `RunRequest` 增加 `agent_id: str | None` 与 `workflow_run_id: str | None` |
| 去掉硬编码 | `conversation/runtime/assembly.py:288` 的 `name="devops"` 改为配置值；缺省回落到 `DEVOPS_AGENT_DEFAULT_AGENT` |
| 装配入口 | `build_agentscope_runtime` 增加 `agent_id` / `pipeline` 参数；`session_runtime_factory` 透传 |

Agent 名是 `TeamMember` 的唯一键，也是 `TeamAssign.member` 的枚举值；重名在 `TeamPipeline.__init__` 直接抛错，配置加载期必须先去重。

---

## 5. 长任务

### 5.1 与 SSE 解耦

当前链路：`POST /run/stream` → `open_lease` 抢会话锁 → `StreamingResponse(run_turn(...))`；请求断开时 `SessionLease.close()` 把 run 标成 `FAILED`（`lease.py:25-36`）。

目标链路：

| 步骤 | 行为 |
|---|---|
| 启动 | `POST /api/workflow/runs` 创建 `workflow_runs`，返回 `202 {run_id}` |
| 执行 | `asyncio.create_task(WorkflowRunner.execute(run_id))`；锁由离屏任务持有，不由 HTTP 请求持有 |
| 进度 | 事件写 `workflow_stages` / `workflow_artifacts` / `runs` + `spans`；SSE 只做订阅 |
| 重连 | `GET /api/workflow/runs/{id}` 轮询状态；`GET /api/workflow/runs/{id}/events` 从最后序号续订 |
| 断开 | 订阅者退出，任务继续；不再调用 `finish(FAILED)` |
| 取消 | 显式 `POST /api/workflow/runs/{id}/cancel` 才中止 |

不引入 Temporal：当前部署是单进程 SQLite，任务状态机与 `workflow_runs.status` 足够；引入外部编排器会把「进程内 Agent 状态」和「持久化状态」拆成两套，第一版不划算。

### 5.2 单 worker 边界

`conversation/runtime/bootstrap.py:28-32` 已告警：会话锁与 Agent 实例都在进程内，多 worker 会对同一 `session_states` 并发写。离屏任务同样是进程内的 `asyncio.Task`，因此：

| 边界 | 结论 |
|---|---|
| 单 worker | 第一版唯一支持形态；`WEB_CONCURRENCY` / `UVICORN_WORKERS` 必须为 1 |
| 进程重启 | `running` / `parked` 的 run 由启动 reaper 标成 `interrupted`，不自动续跑 |
| 横向扩展 | 需要 DB 租约与跨进程任务领取；参照 `workspace_sandboxes` 的 `lease_owner / lease_until`（`storage/repository/db.py:258-281`），不在本 SPEC 内实现 |
| 会话锁 | 离屏任务绕过 `SessionLease`；同一 session 的并发对话与工作流需要单独的工作流锁，避免共用 `SessionEntry.lock` 造成假忙 |

### 5.3 断连与确认语义

| 场景 | 旧语义 | 新语义 |
|---|---|---|
| 客户端断开 | `SessionLease.close()` → `FAILED` | 订阅结束，run 继续；状态由 `workflow_runs.status` 表达 |
| 确认卡片 | 存在 `runs.pending_json`，随 run 过期 | 写 `workflow_approvals(kind='tool_confirm')`，带 `reply_id / expires_at`；重连按 `reply_id` 恢复 |
| 过期 | `park_ttl_seconds` 默认 600 秒 | 审批过期由 reaper 标 `expired`；工具级确认过期后按现有策略拒绝并续跑 |
| 中断 | 不区分「离开」与「取消」 | `disconnect` 只停订阅；`interrupt` 才向 Pipeline 发 `UserInterruptEvent` |

---

## 6. PR 序列

| # | 分支 | 内容 | 依赖 |
|---|---|---|---|
| 1 | `docs/software-factory-spec` | 本文档 | 无 |
| 2 | `feat/pipeline-runtime` | 多智能体编排 + Agent 身份 + 多参与者确认 | 1 |
| 3 | `feat/workflow-store` | `workflow` 模块 + 五张表 + `WorkflowService` + `/api/workflow/*` | 1（可与 2 并行） |
| 4 | `feat/gitops-tools` | `git push` / `gh pr create` 工具 | 2 |
| 5 | `feat/workflow-runner` | 离屏执行、任务领取、启动 reaper | 2 + 3 |
| 6 | `feat/stage-approval` | 阶段审批与恢复 | 5 |
| 7 | `feat/deploy-order` | 部署单、回滚点 | 5 + 6 |
| 8 | `feat/health-loop` | 探活闭环、运维诊断 | 7 |

### PR 1：文档

- 文件：`docs/specs/0030-software-factory.md`
- 验收：`quality` 通过；不改源码、测试、配置、`AGENTS.md`；全仓库 LF。

### PR 2：`feat/pipeline-runtime`

- 文件：`config/agents/{orchestrator,product,test,dev,review,ops}.yaml`；`src/devops_agent/config/agents.py`（新增加载与校验）；`conversation/http/payloads.py`（`RunRequest.agent_id`、`workflow_run_id`）；`conversation/runtime/assembly.py`（去掉 `name="devops"`）；`conversation/runtime/confirm_bridge.py`（参与者集合、`events()`、`interrupt()`）；`conversation/runtime/scope_runtime.py`（接受 `participant` / `pipeline`）；`conversation/application/orchestrate.py`（多事件续跑）；`tests/unit/test_confirm_bridge.py`、`tests/integration/test_team_hitl.py`
- 验收：两个不同名字的 Agent 可分别由 `agent_id` 选中；团队模式下 leader 与成员事件都能流出；成员工具确认按 `reply_id` 路由；`UserInterruptEvent` 中止全部挂起成员；源码中不再出现 `name="devops"`。

### PR 3：`feat/workflow-store`

- 文件：`src/devops_agent/workflow/{__init__,models,store,service}.py`、`workflow/adapters/http.py`；`storage/repository/workflow.py`（新增读写函数）；`storage/repository/db.py`（五张表 DDL）；`storage/repository/__init__.py`（导出）；`config/architecture.yaml`（`modules.workflow`、`tables.workflow`）；`app/routes.py`（挂载 router）；`tests/unit/test_workflow_store.py`、`tests/unit/test_workflow_http.py`
- 验收：任务 / run / 阶段 / 产物 / 审批的 CRUD 与状态迁移可用；非法状态被 `CHECK` 拒绝；`check_architecture.py` 的表写门禁通过；`/api/workflow/*` 返回稳定 JSON。

### PR 4：`feat/gitops-tools`

- 文件：`src/devops_agent/tooling/gitops.py`（新增 `git_push`、`gh_pr_create`）；`tooling/catalog.py`（注册）；`contract/__init__.py`（工具名常量）；`permission/model.py`（档位工具清单）；`tests/unit/test_gitops_tools.py`
- 验收：只接受显式 argv，`shell=False`；`git_push` 拒绝 `--force` / `--force-with-lease`，拒绝当前分支为 `main` / `master`；`gh_pr_create` 的 `--base` 固定 `main`、`--head` 必须是当前分支；`readonly` 档不暴露写型工具；沙箱内执行走 `ExecutionTarget`。

### PR 5：`feat/workflow-runner`

- 文件：`conversation/runtime/workflow_runner.py`（新增）；`conversation/runtime/supervisor.py`（构建 leader + 成员）；`conversation/application/workflow_launch.py`（新增）；`app/lifecycle.py`（启动 reaper）；`workflow/service.py`（状态迁移）；`tests/integration/test_workflow_runner.py`
- 验收：`POST /api/workflow/runs` 返回 202；客户端断开后任务继续跑完（集成测试用假 Agent）；进程重启把 `running` 标成 `interrupted`；多 worker 启动时明确拒绝或告警。

### PR 6：`feat/stage-approval`

- 文件：`workflow/approvals.py`（新增，含阶段门禁策略表）；`workflow/adapters/http.py`（审批端点）；`workflow/models.py`（审批状态）；`conversation/runtime/workflow_runner.py`（阶段边界挂起 / 恢复）；`tests/unit/test_stage_approval.py`
- 验收：阶段结束进入 `awaiting_approval`；批准后推进，拒绝后停在当前阶段并记录原因；过期审批不可再批准；审批与 run 状态一致。

### PR 7：`feat/deploy-order`

- 文件：`workflow/deploy.py`（新增）；`workflow/adapters/http.py`（部署单端点）；`storage/repository/deploys.py`（部署单读写）；`workspace/git.py`（`detect()` / `diff()` 提供回滚点所需的提交 / diff）；`tests/unit/test_deploy_order.py`
- 验收：部署单含 `commit / image / env / rollback_point`；`prod` 必须 `deploy_gate` 批准；回滚点可从部署单直接取出；失败部署不覆盖上一个成功回滚点。

### PR 8：`feat/health-loop`

- 文件：`workflow/health.py`（新增）；`conversation/runtime/workflow_runner.py`（运维阶段）；`config/agents/ops.yaml`（探活与诊断提示词）；`tests/unit/test_health_loop.py`
- 验收：部署后按 `healthPath` 探活；失败时生成诊断产物并可触发回滚建议；探活结果写 `workflow_artifacts(kind='evidence')`。

---

## 7. 明确不做（Out of scope）

| 不做 | 原因 |
|---|---|
| 多租户 / RBAC | 当前单用户本地部署；租户隔离会改会话、工作区、密钥三套模型 |
| 任务队列（Celery / Redis / Temporal） | 单 worker + SQLite 足够；引入外部队列会拆散进程内 Agent 状态 |
| MCP 市场 / 技能市场 | 能力中心已支持导入；市场涉及分发、签名、计费，单独立项 |
| 把 `web/src/pages/delivery/*` 的页面接真数据 | 后端接口未稳定；先让 `/api/workflow/*` 成型，再替换 `demoData.ts` |
| 多 worker 横向扩展 | 需要 DB 会话租约与跨进程任务领取；本 SPEC 只写边界 |
| 自动修复线上事故 | 运维角色只产出诊断与建议，执行动作必须过 `deploy_gate` |

---

## 8. 风险与取舍

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R-1 | 会话锁是进程内的（`conversation/sessions.py:33-59`） | 只能单 worker；进程重启丢运行中的任务 | 启动 reaper 标 `interrupted`；`bootstrap.py` 的多 worker 告警升级为拒绝；后续用 DB 租约替代 |
| R-2 | `TeamPipeline` 的 leader 只能看到成员结论，看不到中间步骤 | 排障信息丢失；leader 可能基于不完整结论继续派单 | 成员事件仍会流出到调用方，按参与者写 `spans`；阶段产物必须带证据字段（失败用例、日志、diff 文件列表），leader 只读产物 |
| R-3 | 长任务脱离请求后，确认卡片会过期，重连语义变复杂 | 用户离开后再回来可能看到已过期审批；重复确认 | 新增 `workflow_approvals`，以 `(reply_id, tool_call_id)` 唯一；过期由 reaper 标 `expired`；重连按 `reply_id` 恢复，不依赖 `runs.pending_json` |
| R-4 | `reset_members=True` 会清空成员上下文 | 跨阶段无法依赖成员记忆，leader 必须把完整任务写进 `TeamAssign.prompt` | 产物落库并在下一阶段显式注入；不依赖成员上下文延续 |
| R-5 | `GoalPipeline` 要求结构化输出，executor / verifier 不达标会重试 | 阶段可能因模型输出不合格而卡住 | `max_retries` 有上限；重试耗尽标 `failed`，产物保留供人工判断 |
| R-6 | SQLite 单写者 + 离屏任务频繁写 spans | 并发 run 时 `database is locked` | 沿用 WAL + `busy_timeout=5000`；事件批量写，不在长事务里调模型 |
| R-7 | 工具级确认按 `reply_id` 路由，但前端目前只认识单个 `run_id` | 多参与者卡片可能串台 | PR 2 给每个待确认项加 `reply_id / participant`；服务端校验 `tool_call_id` 归属 |

---

## 9. 验收（整体）

1. 单 Agent 模式行为不变：`RunRequest.agent_id` 缺省时仍走默认角色。
2. 团队模式能按阶段派单，leader 只收到成员结论，阶段产物全部落 `workflow_artifacts`。
3. 成员工具确认按 `reply_id` 路由；中断能中止全部挂起成员。
4. 客户端断开后任务继续跑完，重连能看到阶段与产物。
5. 阶段审批、部署审批、回滚点均可从数据库恢复。
6. `git_push` / `gh_pr_create` 不能 force push，不能直接推 `main`。
7. `config/architecture.yaml` 的表归属门禁、文件行数棘轮、复杂度门禁全部通过。
8. 每个实现 PR 有对应单测 / 集成测试，覆盖率不低于 80%。
