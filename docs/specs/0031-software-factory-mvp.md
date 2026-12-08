# SPEC-0031：软件工厂 MVP 功能点与验收口径

- 状态：方案已评审，实施中
- 日期：2026-12-07
- 基线：`origin/main@61d6021`（「workflow 离屏执行器与任务领取」之后）
- 关系：承接 SPEC-0030（软件工厂化改造）的设计，落地其 PR 5–8 与交付域；
  与 ADR-0006（模块化单体 / 表单一归属）、ADR-0007（内聚优先、行数棘轮）、
  SPEC-0028 / SPEC-0029（源码零解释性注释）并行不冲突；
  对应 README Roadmap 中「软件工厂」方向。
- 范围：本文档只定义功能点、数据模型增量、里程碑与验收口径。实现散落在
  `src/devops_agent/workflow/**`、`conversation/runtime/workflow_runner.py`、
  `conversation/application/workflow_launch.py`、`app/**`、
  `storage/repository/{db,workflow}.py`、`config/agents/**`、`web/src/pages/delivery/**`。
  本文档本身不改任何源码、配置与前端文件。

---

## 0. 结论

| # | 决策 |
|---|---|
| D-1 | **MVP 判定标准是「一条任务能自己走到可回滚的 test 环境部署」**，不是「界面好看」或「角色齐全」。终判条件写在 §4.1，缺任一项即不算 MVP。 |
| D-2 | **dogfooding 自举是最后一道验收**：能用一个本仓库的真实小任务（改文档或修一个 gate）走完需求→PR→部署单，并把产物落库，才算工厂成立；跑不通说明流程仍靠人补位。 |
| D-3 | **单 worker 是硬边界，不是过渡妥协**：离屏执行器、会话锁、Agent 实例都在进程内，多 worker 已由 `app/lifecycle.py:171-177` 直接拒绝启动离屏执行器。MVP 不尝试破解，只把边界写进文档与启动日志。 |
| D-4 | **运维角色只产出建议，不自动执行生产动作**：诊断、回滚建议、重启建议都是产物（`workflow_artifacts`），真正的部署 / 回滚必须过 `prod` 门禁（`workflow_approvals.gate='prod'`）。生产环境的写动作 MVP 阶段全部由人点。 |
| D-5 | **前端最后接真数据**：`web/src/pages/delivery/**` 现在读 `demoStore.ts` 的示例状态，只有在 `/api/workflow/*` 的字段稳定之后才替换数据源，避免界面反过来约束后端模型。 |
| D-6 | **新增实体只加表、不改既有表语义**：三张新表（`workflow_projects / workflow_services / workflow_deployments`）与 `workflow_artifacts` 扩列都归 `workflow` 模块，DDL 仍在 `storage/repository/db.py`，唯一写方仍是 `WorkflowService`。 |

一句话：**MVP = 一条任务在无人补位的情况下，从任务单跑到 test 环境探活通过，并留下可回滚的部署单与全部阶段产物。**

---

## 1. 产品定位

**一句话定义**：把「一段对话里改代码」升级为「一条有主、有阶段、有产物、有审批、可回滚的交付流水线」，人只在阶段边界与生产动作上做决定。

### 1.1 与 AI 编码助手的差异（单位 / 产出 / 终点 / 责任人）

| 维度 | AI 编码助手 | 本平台（软件工厂 MVP） |
|---|---|---|
| 单位 | 一次补全 / 一个会话 | 一个**任务单**（`workflow_tasks`），带优先级、来源、负责人、分支与基线提交 |
| 产出 | 代码片段 / diff / 一个 PR | **一组可校验产物**：任务单、测试报告、diff、评审结论、部署单、探活证据，逐条落 `workflow_artifacts` 并带 `sha256` |
| 终点 | 代码写进编辑器 / PR 被合并 | **部署到 test 环境并探活通过**，且部署单里有可用的 `rollback_point` |
| 责任人 | 无（使用者自己） | 每个阶段有明确 `agent_key`（配置文件身份）+ 每个边界有 `workflow_approvals` 的 `decided_by` |

差异的本质：助手优化「单次生成的正确率」，本平台优化「交付链条的可追溯与可回退」。前者失败重试一次即可，后者失败必须知道停在哪、谁放行、怎么退。

### 1.2 非目标（定位层面）

- 不做代码补全器，也不做 IDE 插件；
- 不做通用 CI（不替代 GitHub Actions），只做「让 Agent 走到 PR 与部署单」；
- 不做生产值班机器人（见 D-4）。

---

## 2. 现状判定

判定基线是 `origin/main@61d6021` 的实际代码，**不以 SPEC-0030 的设计稿为准**；设计与代码不一致处按代码记录，并在 §5 说明增量如何对齐。

### 2.1 已有什么（证据到文件 + 行号 / 函数名）

| 能力 | 事实 | 证据 |
|---|---|---|
| 沙箱三档执行面 | `local / docker / opensandbox` 三种执行目标，`isolation` 分别为 `none / container / remote`，工具 cwd 与宿主 cwd 分离 | `src/devops_agent/execution/target.py:16-20`（`_ISOLATION`）、`target.py:52`（`build_target`） |
| Git worktree | 可创建 / 删除工作树，能取 `status_porcelain` 与 `diff`，落 patch 产物 | `src/devops_agent/workspace/git.py:186`（`worktree_add`）、`:216`（`worktree_remove`）、`:234`（`diff`）、`:245`（`write_delete_patch`） |
| 权限五档 | `readonly / workspace / execute / unrestricted / auto`，档位自带工具清单与 scope；gitops 工具已进 `workspace` 及以上档 | `src/devops_agent/permission/model.py:37-83`（`PROFILES`） |
| 工具级确认挂起 | 已从单 agent 改成**参与者集合**，能聚合待确认调用、按 `reply_id` 发结果、发中断 | `src/devops_agent/conversation/runtime/confirm_bridge.py:20`（`ConfirmBridge`）、`:56`（`events`）、`:79`（`interrupt_events`） |
| 工作流五表 + 状态机 | `workflow_tasks / workflow_runs / workflow_stages / workflow_artifacts / workflow_approvals` 已建表，状态值由 `CHECK` 约束 | `src/devops_agent/storage/repository/db.py:375`（`_WORKFLOW_RUNS_DDL`）、`:408`（`_WORKFLOW_SQL`）、`:409`（tasks）、`:428`（stages）、`:444`（artifacts）、`:457`（approvals）；`workflow/states.py:6-52` |
| 工作流服务层 | `WorkflowService` 负责状态迁移校验、阶段序号、审批请求 / 裁决、`run_detail` 聚合 | `src/devops_agent/workflow/service.py:72`（`WorkflowService`）、`:122`（`move_task`）、`:162`（`transition_run`）、`:220`（`transition_stage`）、`:271`（`request_approval`）、`:316`（`run_detail`）；仓储 `storage/repository/workflow.py:11-285` |
| 工作流 HTTP 面 | `/api/workflow/tasks`、`/runs`、`/runs/{id}`、`/runs/{id}/approvals`、`/approvals/{id}/decision` 已挂载 | `src/devops_agent/workflow/adapters/http.py:11`（`router = APIRouter(prefix="/api/workflow")`）、`:68-160`；`src/devops_agent/app/routes.py:58`（`install_routes`） |
| 多智能体编排 | `build_team_pipeline` / `build_goal_pipeline` / `build_pipeline` 已接生产调用方 | `src/devops_agent/conversation/runtime/supervisor.py:16`、`:20`、`:51` |
| Agent 身份 | 六个角色配置在 `config/agents/*.yaml`（orchestrator / product / test / dev / review / ops），可按 key 加载并校验 | `config/agents/{orchestrator,product,test,dev,review,ops}.yaml`；`src/devops_agent/config/agents.py:114`（`load_agent`）、`:107`（`effective_tools`） |
| 请求携带 Agent 身份 | `RunRequest` 已有 `agent_id` 与 `workflow_run_id` | `src/devops_agent/conversation/http/payloads.py:18`、`:20` |
| push / PR 工具 | `git_push` 拒绝推 `main`、`gh_pr_create` 固定 base | `src/devops_agent/tooling/gitops.py:242`（`build_gitops_tools`）、`:251`（`git_push`）、`:264`（`gh_pr_create`）、`:65`（`validate_branch`）；`src/devops_agent/contract/__init__.py:108`（`GITOPS_TOOL_NAMES`） |
| 离屏执行器 | run 提交后由 `asyncio.Task` 领跑，HTTP 断开不终止；`WorkflowJournal` 负责 claim / settle；启动时回收 `running/parked` | `src/devops_agent/conversation/runtime/workflow_runner.py:65`（`WorkflowExecutor`）、`src/devops_agent/conversation/application/workflow_launch.py:50`（`WorkflowLauncher`）、`src/devops_agent/app/workflow_bridge.py:42`（`WorkflowJournal`）、`:116`（`build_workflow_launcher`）、`src/devops_agent/app/lifecycle.py:171`（`_boot_workflow`） |
| 单 worker 硬限制已落地 | 多 worker 时拒绝启动离屏执行器并记录 `workflow_refusal` | `src/devops_agent/app/workflow_bridge.py:35`（`reaper_notice`）、`src/devops_agent/app/lifecycle.py:172-177`；测试 `tests/integration/test_workflow_runner.py:184` |
| 已有测试覆盖 | 存储、HTTP、执行器各有测试文件 | `tests/unit/test_workflow_store.py`、`tests/unit/test_workflow_api.py`、`tests/integration/test_workflow_runner.py`、`tests/unit/test_gitops_tools.py`、`tests/unit/test_confirm_protocol.py` |

### 2.2 缺什么（证据同样到文件 + 行号）

| 缺口 | 事实 | 证据 |
|---|---|---|
| 无阶段审批状态 | `StageStatus` 只有 `queued/running/parked/succeeded/failed/skipped`，没有 `awaiting_approval`；审批门只有 `pr/test/prod` 三档 | `src/devops_agent/workflow/states.py:24-31`、`:42-45`；`db.py:428-442`（stages CHECK） |
| 无阶段序列 | 领取 run 时只 `append_stage` 一个名为 `run` 的阶段，执行器一次跑完就 settle；没有「需求→开发→测试→评审→部署→运维」的多阶段推进 | `src/devops_agent/app/workflow_bridge.py:31-32`（`_STAGE_NAME = "run"`）、`:53-57`（claim 只建一个阶段）；`conversation/runtime/workflow_runner.py:93`（`_execute` 单次 stream） |
| 无部署单实体 | 没有 deployments 表；`ArtifactKind.DEPLOY` 只是一个产物类型字符串，承载不了 commit / image / env / rollback_point | `src/devops_agent/workflow/states.py:37`；`db.py:444-455`（artifacts 只有 `kind/path/sha256/summary`） |
| 无探活闭环 | 代码里没有任何 Workflow 侧探活 / 健康判定；部署后是否成功没有机器判据 | `rg "health" src/devops_agent/workflow/` 无命中；`app/routes.py` 只有平台自身 `/health`（`conversation/http/health.py:90`） |
| 无交付域项目 / 服务实体 | 没有 projects / services 表；`workflow_tasks.project_id` 只是 `TEXT NOT NULL DEFAULT ''` 的悬挂字段，无外键、无校验 | `db.py:412`（`project_id`）；`workflow/models.py:28`（`TaskRecord.project_id`）；`config/architecture.yaml:56`（`tables.workflow` 只登记五张表） |
| 无容器视图 | 前端有 `Container` 类型与 `Containers.tsx`，后端无任何容器数据源 | `web/src/pages/delivery/types.ts:98`（`Container`）、`web/src/pages/delivery/Containers.tsx` |
| 交付域前端仍是示例数据 | 8 个页面全部经 `demoStore` 读 `demoData` 的 `initialState`；`useDeliveryContext` 从该 store 取项目 | `web/src/pages/delivery/demoStore.ts:3`、`:18`、`:37`（`useDeliveryData`）；`demoData.ts:77`（`initialState`）；`useDeliveryContext.ts:14`；`App.tsx:43-49`（路由） |
| 前端无 workflow 客户端 | `web/src/api/` 下没有 workflow 模块，`/api/workflow/*` 未被任何前端代码调用 | `web/src/api/` 目录清单（capabilities / client / http / memory / openjudge / sandbox / stream / workspaces） |
| 无部署 / 回滚执行面 | `workspace/git.py` 只有 worktree 与 patch，没有镜像构建、环境启动、回滚动作 | `src/devops_agent/workspace/git.py` 全部导出函数（`_run` / `diff` / `apply_artifact` 等） |

结论：**底座齐了，缺的是「多阶段推进 + 部署单 + 探活 + 交付域实体」这四层事实**。当前能跑通一次「任务 → 一次 Agent 执行 → 产物」，但还不能自称工厂。

---

## 3. 功能点地图

优先级口径：**P0 = MVP 必需**（缺了 §4.1 判定不成立）；**P1 = 紧随其后**（MVP 之后一个迭代内）；**P2 = 明确延后**（不进当前路线，或只在 §7 里被排除）。

### A. 需求与任务

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| A-1 | 任务单 CRUD 与优先级 | P0 | 已有 `WorkflowService.create_task / move_task / list_tasks` |
| A-2 | 任务单来源标记 | P0 | `workflow_tasks.source` + `source_ref`，区分人工 / 产品 Agent / 测试 Agent / 导入 |
| A-3 | 任务挂到项目 | P0 | `project_id` 从悬挂字符串升级为对 `workflow_projects` 的引用（§5.1） |
| A-4 | 任务验收标准结构化 | P1 | `description` 之外单独存可勾选验收项，供评审阶段机器比对 |
| A-5 | 任务看板拖拽改状态 | P1 | 前端接真数据后启用；MVP 阶段走 PATCH 接口 |
| A-6 | 需求冲突检测（同文件多任务） | P2 | 需要跨任务 diff 预演，成本高于收益 |

### B. 编排

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| B-1 | 单 / 团队 / 目标三种 pipeline | P0 | 已有 `PipelineSpec.kind = single\|team\|goal`（`supervisor.py:37-42`） |
| B-2 | 多阶段序列推进 | P0 | 新增：run 内按阶段顺序推进，每阶段一个 `workflow_stages` 行 |
| B-3 | 阶段输入输出落库 | P0 | 已有 `append_stage / transition_stage`，需按阶段名区分 |
| B-4 | 阶段间产物注入 | P0 | 上一阶段产物作为下一阶段 input，成员上下文 `reset` 后仍可续（SPEC-0030 R-4） |
| B-5 | 团队派单（leader → 成员） | P1 | `TeamPipeline` 已可构建，阶段内派单在 B-2 之后接 |
| B-6 | 目标循环（修到通过） | P1 | `GoalPipeline` 用于「开发修到测试通过」，需要结构化报告 |
| B-7 | 跨 run 的经验复用 | P2 | 依赖长期记忆策略，不在 MVP |

### C. 执行

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| C-1 | 离屏执行 + 断连不中止 | P0 | 已有 `WorkflowExecutor` + `WorkflowLauncher` |
| C-2 | 进程重启标 `interrupted` | P0 | 已有 `WorkflowService.reap_interrupted_runs`（`service.py:189`） |
| C-3 | 工作树隔离执行 | P0 | 已有 `workspace/git.py` 的 worktree 面 |
| C-4 | push 功能分支 + 开 PR | P0 | 已有 `git_push` / `gh_pr_create`，禁推 `main` |
| C-5 | 执行目标三档可选 | P1 | 已有 `local/docker/opensandbox`，MVP 只用 `local`，另两档按需开放 |
| C-6 | 单 worker 显式拒绝 | P0 | 已落地（`lifecycle.py:172-177`） |
| C-7 | 跨进程任务领取（DB 租约） | P2 | 见 §7 |

### D. 质量门禁

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| D-1 | 测试阶段跑真实命令并落报告 | P0 | 报告作为 `workflow_artifacts(kind='report')` |
| D-2 | 阶段边界人工审批 | P0 | 新增 `awaiting_approval` + `workflow_approvals.gate='stage'` |
| D-3 | 评审结论放行 / 打回 | P0 | 评审产物带 `approve / request_changes`，打回回到开发阶段 |
| D-4 | 机器校验产物最小字段集 | P1 | 缺字段即阶段失败，不进入下游 |
| D-5 | 覆盖率 / 复杂度门禁随任务跑 | P1 | 复用仓库既有 gate，不在本 SPEC 内重定义 |
| D-6 | 变异测试 / 性能门禁 | P2 | 成本高，先不做 |

### E. 交付

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| E-1 | 项目 / 服务 / 环境实体 | P0 | 三张新表（§5.1、§5.2） |
| E-2 | 部署单（commit / image / env / rollback_point） | P0 | 新增 `workflow_deployments`（§5.3） |
| E-3 | test 环境部署与状态机 | P0 | `queued → awaiting_confirm → deploying → verifying → succeeded/failed` |
| E-4 | 回滚点记录与回滚 | P0 | 失败部署不覆盖上一个成功回滚点 |
| E-5 | 容器视图数据源 | P1 | 前端已有 `Container` 类型，后端补只读视图 |
| E-6 | 多环境（pre / 灰度） | P2 | MVP 只有 `test / prod` |
| E-7 | 蓝绿 / 金丝雀发布 | P2 | 超出单机 docker-compose 能力 |

### F. 运维

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| F-1 | 部署后探活 | P0 | 按 `health_path` 探活，结果落 `workflow_artifacts(kind='evidence')` |
| F-2 | 失败诊断产物 | P0 | 运维角色输出结论，不执行生产动作（D-4） |
| F-3 | 回滚 / 重启建议 | P0 | 建议 + 需人批准的目标，写入审批请求 |
| F-4 | 事故时间线聚合 | P1 | 按 run 串起阶段、部署、探活、审批 |
| F-5 | 自动重启 / 自动扩容 | P2 | 明确不做（§7） |

### G. 治理与可观测

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| G-1 | 每次 run 的蹦迹落 `runs / spans` | P0 | 已有遥测表，按 `agent_key` 与阶段打标 |
| G-2 | 审批留痕（谁、何时、为什么） | P0 | `workflow_approvals.decided_by / decided_at / note` |
| G-3 | 产物指纹 | P0 | 已有 `sha256` 列，路径 + 摘要一起落 |
| G-4 | 权限档位与工具集同源 | P0 | 已有 `permission/model.py` 的 `PROFILES` |
| G-5 | 成本归因到任务 | P1 | token / 时长按 run → task 汇总 |
| G-6 | 审计导出 | P2 | 先有数据再谈导出 |

### H. 平台工程

| 编号 | 功能点 | 优先级 | 说明 |
|---|---|---|---|
| H-1 | 表归属登记 | P0 | 新表必须进 `config/architecture.yaml` 的 `tables.workflow`，否则 `scripts/check_architecture.py:163` 判越权 |
| H-2 | 行数 / 内聚 / 复杂度棘轮 | P0 | 新模块同样受 800 / 1200 行与公开符号限制 |
| H-3 | 覆盖率不低于 80% | P0 | 每个实现 PR 自带测试 |
| H-4 | 迁移幂等 | P0 | 新表用 `CREATE TABLE IF NOT EXISTS`；改 `CHECK` 用重建表（先例 `db.py:600` 的 `_ensure_workflow_run_status`） |
| H-5 | 启动体检 | P1 | `/health` 增加 workflow 子块（执行器是否就绪、是否单 worker） |
| H-6 | 多租户 | P2 | 见 §7 |

---

## 4. MVP

### 4.1 判定标准

**在单 worker、仓库自身（dogfooding）下，提交一条任务单后不经任何人工补位，能自动跑到「test 环境部署成功 + 探活通过 + 部署单里有可用的回滚点」，且全部阶段产物、审批记录、蹦迹可从数据库与接口复原；中途仅有的两个人工介入点是阶段审批与生产门禁。**

拆成可勾选项见 §9。

### 4.2 范围

| 做 | 不做（本 MVP 内） |
|---|---|
| 任务单 → 多阶段推进（需求 / 开发 / 测试 / 评审 / 部署 / 运维） | 多租户与 RBAC |
| 阶段边界人工审批（`awaiting_approval`） | 外部任务队列（Celery / Redis / Temporal） |
| 部署单 + test 环境部署 + 回滚点 | 真实 Docker 部署（探活走 `local`，见 §6.3） |
| 部署后探活与证据落库 | 自动执行生产动作（回滚 / 重启只给建议） |
| 交付域项目 / 服务实体与只读接口 | 前端中途接数据（MVP 末段才替换 `demoStore`） |
| push 分支 + 开 PR（已有工具） | 容器编排、K8s、灰度发布 |
| dogfooding 自举一条闭环 | 跨进程任务领取 / 横向扩展 |

### 4.3 里程碑

| 里程碑 | 交付内容 | 依赖 | 验收方式 |
|---|---|---|---|
| **M0** | 本文档（`docs/specs/0031-software-factory-mvp.md`） | SPEC-0030 已评审；PR #283 / #285 / #290 / #291 已合入 | `quality` 绿；不改源码、配置、前端；全仓库 LF |
| **M1 阶段序列与阶段审批** | `workflow/states.py` 的 `StageStatus` 增加 `awaiting_approval`，`ApprovalGate` 增加 `stage`；阶段序列与推进条件放 `workflow/service.py`；`conversation/runtime/workflow_runner.py` 按阶段循环执行；`app/workflow_bridge.py` 的 `_STAGE_NAME` 换成阶段序列 | M0 | 集成测试：一个 team run 产生 >1 个 `workflow_stages` 行；阶段结束 run 为 `parked` 且阶段为 `awaiting_approval`；批准后推进到下一阶段，拒绝后停在当前阶段并记录 `note`；`test_workflow_runner.py` 中原有单阶段用例改写后仍绿 |
| **M2 交付域实体** | `workflow_projects` / `workflow_services` 建表 + `WorkflowService` 读写 + `/api/workflow/projects`、`/services`；`workflow_tasks.project_id` 与 `workflow_deployments.project_id` 建立引用；`config/architecture.yaml:tables.workflow` 扩容 | M0（可与 M1 并行） | 建表幂等（同库跑两次迁移不报错）；非法 `status` 被 `CHECK` 拒绝；`check_architecture.py` 表归属通过；接口返回稳定 JSON 且有 404 / 422 用例 |
| **M3 部署单与回滚点** | `workflow_deployments` 建表；部署单生成（`commit_sha / image / env / rollback_point`）；`prod` 门禁走 `workflow_approvals.gate='prod'`；回滚单引用 `rollback_of` | M1 + M2 | 部署单缺字段拒绝落库；`env='prod'` 无批准不可进入 `deploying`；失败部署不覆盖上一个 `succeeded` 记录的 `rollback_point`；回滚单可反查到目标提交 |
| **M4 探活闭环** | `workflow/health.py`（探活 + 状态判定）；部署后自动探活；结果落 `workflow_artifacts(kind='evidence')`；失败时运维阶段产出诊断与建议 | M3 | 探活失败 → 部署单 `health_state='failing'` 且 run 停在运维阶段产出诊断产物；探活通过 → 部署单 `succeeded` 且证据带 `sha256`；探活超时按失败处理，不悬挂 |
| **M5 交付域前端接真数据** | `web/src/api/workflow.ts`（新增）；`web/src/pages/delivery/**` 的数据源从 `demoStore` 换成接口读取；`demoData.ts` 仅保留空态骨架或移除 | M2 + M3 + M4 | `cd web && npm run lint && npm run typecheck` 绿；`Delivery.test.tsx` 改为 mock 接口后通过；页面上不再出现写死的示例项目名；后端不可达时有空态与错误提示 |
| **M6 dogfooding 自举** | 用本仓库的一条真实小任务（例如改一个 gate 脚本或一篇文档）走完整链路：任务单 → 开发 → PR → 评审 → 部署单 → test 探活 | M1–M5 全绿 | 该 run 的 `run_detail` 能取到完整阶段、产物、审批；PR 号与实际创建的 PR 一致；部署单的 `commit_sha` 与该 PR 合并提交一致；产物 `sha256` 可复算 |

里程碑之间的顺序是硬依赖：M3 需要 M2 的项目 / 服务实体来挂部署目标，M4 需要 M3 的部署单来挂探活结果，M5 需要 M2–M4 的接口稳定，M6 是全部前置的回归验收。

---

## 5. 数据模型增量

三张新表与一次扩列，**归属模块仍是 `workflow`**：写入方只有 `WorkflowService`，DDL 落在 `storage/repository/db.py` 的 `_WORKFLOW_SQL`（当前 `db.py:408`），仓储函数在 `storage/repository/workflow.py`，表名必须同步登记到 `config/architecture.yaml` 的 `tables.workflow`（当前 `architecture.yaml:56` 只有五张表），否则 `scripts/check_architecture.py:163` 的表写门禁会判越权。

### 5.1 `workflow_projects`

```sql
CREATE TABLE IF NOT EXISTS workflow_projects (
    id           TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL DEFAULT '',
    name         TEXT NOT NULL,
    repo_url     TEXT NOT NULL DEFAULT '',
    branch       TEXT NOT NULL DEFAULT 'main',
    owner        TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active','paused','archived')),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_projects_status
    ON workflow_projects(status, updated_at);
```

字段口径：`repo_url` 只存可克隆地址，凭据不进库（沿用 `security` 模块的密钥面）；`branch` 是默认基线分支，任务实际分支记在 `workflow_tasks` 的现有字段之外不新增。

### 5.2 `workflow_services`

```sql
CREATE TABLE IF NOT EXISTS workflow_services (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    image       TEXT NOT NULL DEFAULT '',
    ports       TEXT NOT NULL DEFAULT '[]',
    depends_on  TEXT NOT NULL DEFAULT '[]',
    health_path TEXT NOT NULL DEFAULT '/health',
    resources   TEXT NOT NULL DEFAULT '',
    env_json    TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (project_id, name)
);
CREATE INDEX IF NOT EXISTS idx_workflow_services_project
    ON workflow_services(project_id, name);
```

`ports` / `depends_on` / `env_json` 存 JSON 文本（与现有仓储的 `TEXT` 风格一致，SQLite 无 JSON 约束），解析与校验在 `WorkflowService` 内做，不依赖 DB。

### 5.3 `workflow_deployments`

```sql
CREATE TABLE IF NOT EXISTS workflow_deployments (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    service_id     TEXT NOT NULL DEFAULT '',
    run_id         TEXT NOT NULL DEFAULT '',
    env            TEXT NOT NULL CHECK (env IN ('test','prod')),
    state          TEXT NOT NULL DEFAULT 'queued'
                   CHECK (state IN ('queued','awaiting_confirm','deploying','verifying',
                                    'succeeded','failed','rolling_back','rolled_back','cancelled')),
    trigger        TEXT NOT NULL DEFAULT 'manual'
                   CHECK (trigger IN ('manual','feature','main','tag')),
    commit_sha     TEXT NOT NULL DEFAULT '',
    image          TEXT NOT NULL DEFAULT '',
    version        TEXT NOT NULL DEFAULT '',
    rollback_of    TEXT NOT NULL DEFAULT '',
    rollback_point TEXT NOT NULL DEFAULT '',
    health_path    TEXT NOT NULL DEFAULT '',
    health_state   TEXT NOT NULL DEFAULT 'unknown'
                   CHECK (health_state IN ('unknown','passing','failing','skipped')),
    approval_id    TEXT NOT NULL DEFAULT '',
    note           TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    started_at     TEXT,
    ended_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_workflow_deployments_project
    ON workflow_deployments(project_id, env, created_at);
CREATE INDEX IF NOT EXISTS idx_workflow_deployments_run
    ON workflow_deployments(run_id);
```

状态取值刻意与前端 `web/src/pages/delivery/types.ts:5-15` 的 `DeployState` 对齐（去掉 `building`，构建过程记在产物里而不是部署状态），避免 M5 接数据时再做一次映射。

### 5.4 `workflow_artifacts` 扩列

现有列：`id / run_id / stage_id / kind / path / sha256 / summary / created_at`（`db.py:444-455`）。增量：

| 新增列 | 类型 | 用途 |
|---|---|---|
| `deployment_id` | `TEXT NOT NULL DEFAULT ''` | 探活证据、构建日志挂到具体部署单 |
| `service_id` | `TEXT NOT NULL DEFAULT ''` | 多服务项目里区分产物归属 |
| `size_bytes` | `INTEGER NOT NULL DEFAULT 0` | 大产物（构建日志）先看体积再拉 |
| `created_by` | `TEXT NOT NULL DEFAULT ''` | 产生产物的 `agent_key`，与 `workflow_stages.agent_key` 交叉校验 |

`kind` 的取值从现有 `task / report / diff / deploy / note / evidence`（`states.py:33-40`）扩为再加 `deploy_order` 与 `health`。**改 `CHECK` 在 SQLite 里必须重建表**：沿用 `db.py:600` 的 `_ensure_workflow_run_status` 那套「探测旧 DDL → 重命名 → 建新表 → 逐列搬运 → 删旧表 → 重建索引」的做法，不要用 `PRAGMA writable_schema`。

### 5.5 归属与写入约束

| 项 | 内容 |
|---|---|
| 模块 | `workflow`（`config/architecture.yaml:38` 已存在，ring 3，deps `[contract, config, storage]`） |
| 表归属 | `tables.workflow` 从五张扩到八张：`workflow_tasks, workflow_runs, workflow_stages, workflow_artifacts, workflow_approvals, workflow_projects, workflow_services, workflow_deployments` |
| 唯一写方 | `WorkflowService`；`conversation/runtime/workflow_runner.py` 与 `app/workflow_bridge.py` 只能调 service，不能直连 `storage/repository/workflow.py` |
| 读取 | 其他模块经 `WorkflowService` 查询；跨模块读表不触发写门禁，但不得绕过 service 的字段校验 |
| 迁移 | 新表 `CREATE TABLE IF NOT EXISTS`；扩列走 `_ensure_columns`（`db.py:635`）；改 `CHECK` 走重建表；老库缺表按空工作流启动 |

---

## 6. 门禁与安全

### 6.1 阶段门禁（`awaiting_approval`）

| 项 | 口径 |
|---|---|
| 触发 | 阶段进入终态（`succeeded`）后、下一阶段开始前，阶段置为 `awaiting_approval`，同时写一条 `workflow_approvals(gate='stage', state='pending')` |
| 不批准就停 | run 置 `parked`，执行器不再推进；`parked` 的 run 在进程重启时由 reaper 标 `interrupted`（已有语义，`service.py:189`） |
| 批准 | 阶段转 `succeeded`，run 转 `running`，执行器推进下一阶段 |
| 拒绝 | run 停在当前阶段，审批 `state='rejected'` 且必须带 `note`；打回评审则由编排决定回到开发阶段 |
| 幂等 | 同一 `(run_id, stage_id, gate)` 只能有一条 `pending`；重复请求返回既有记录而不是新建 |
| 过期 | MVP 不设自动过期（`expires_at` 暂无此列），由人显式裁决；后续加 reaper 再引入 |

### 6.2 生产门禁（`deploy_gate`）

| 项 | 口径 |
|---|---|
| 谁需要 | `env='prod'` 的部署单必须有一条 `workflow_approvals(gate='prod')` 且 `state='approved'`，否则部署单停在 `awaiting_confirm` |
| 谁能批 | 人工（`decided_by` 记操作者标识）；Agent 不能自批：`decided_by` 的取值必须与参与者 `agent_key` 集合不相交，冲突时接口返回 409 |
| `test` 环境 | 默认允许按策略自动通过（记一条 `approved` 且 `decided_by='policy:test'`），可用配置关掉 |
| 与阶段门禁的关系 | 两者独立：阶段审批管「流程能不能往下走」，生产门禁管「这个动作能不能落到生产」。一个 run 可以阶段全批完但仍卡在 `prod` 门禁 |

### 6.3 回滚点语义

| 项 | 口径 |
|---|---|
| 定义 | 部署单上 `rollback_point` = 上一次在该 `(project_id, env)` 上 `state='succeeded'` 的部署单 `id`；首次部署为空字符串表示「无回滚点」 |
| 写入时机 | 新部署单进入 `deploying` 前冻结，之后不再随当前部署变化 |
| 失败不覆盖 | 部署失败（`failed`）不改写上一张成功单的 `rollback_point`；失败单自身的 `rollback_point` 指向上一张成功单，可直接用于回滚 |
| 回滚单 | 回滚也是部署单：`trigger='manual'`、`rollback_of` 指向被回滚的部署单；回滚单的 `rollback_point` 指向回滚前的状态 |
| MVP 的执行范围 | `health_path` 探活走 `local` 目标（`execution/target.py:52` 的 `build_target` 返回 `mode='local'`），即对本地已起的服务做 HTTP 探活；真实容器部署不在 MVP 内（§7） |

### 6.4 运维角色边界

| 允许 | 禁止 |
|---|---|
| 读部署单、探活证据、日志产物 | 直接改生产环境配置 |
| 产出诊断结论与回滚 / 重启**建议** | 自己调用回滚 / 重启接口 |
| 请求 `prod` 门禁审批（发起，不裁决） | 自己批准自己的请求 |
| 写 `workflow_artifacts(kind='evidence')` | 写任意表（只能经 `WorkflowService`） |

依据 D-4：生产动作的「发起」与「裁决」必须落在不同主体，Agent 只能做前者。

---

## 7. 明确不做（Out of scope）

| 不做 | 原因 |
|---|---|
| 多租户 / RBAC | 当前是单用户本地部署；租户隔离会同时改会话、工作区、密钥三套模型，与 MVP 判定无关 |
| 外部队列 / 编排器（Celery、Redis、Temporal） | 单 worker + SQLite 已够跑 MVP；引入外部编排会把「进程内 Agent 状态」与「持久化状态」拆成两套，排障成本翻倍 |
| 自动执行生产动作（自动回滚、自动重启、自动扩容） | 与 D-4 冲突；生产动作的正确性判据不足，先积累诊断产物 |
| 真实 Docker 部署 | MVP 用 `local` 探活验证闭环；容器面要处理镜像构建、网络、端口占用与 `workspace_sandboxes` 租约，单独排期 |
| 前端中途接数据 | 见 D-5：接口字段稳定（M2–M4）之后再动 `web/src/pages/delivery/**`，避免界面倒逼模型 |
| 多 worker / 横向扩展 | 会话锁与执行器都在进程内，已由 `lifecycle.py:172-177` 拒绝；跨进程领取需要 DB 租约（可参考 `workspace_sandboxes` 的 `lease_owner / lease_until`），不在本 SPEC 内 |
| 灰度 / 蓝绿 / K8s | 超出单机部署模型 |
| 阶段审批自动过期与自动续跑 | 需要 reaper 与补偿逻辑，MVP 先靠人显式裁决 |

---

## 8. 风险与取舍

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R-1 | 单 worker 是进程内事实，进程重启会把 `running/parked` 的 run 标成 `interrupted` | 长任务被打断，用户以为「跑完了」 | 启动日志与 `/health` 明示；`interrupted` 的 run 保留全部阶段与产物，可人工重发；不假装能续跑 |
| R-2 | 阶段推进依赖产物字段，但 Agent 输出是自由文本 | 产物缺字段时阶段无法判定，链条卡在中间 | 每类产物定义最小字段集，缺字段即阶段 `failed` 并保留原始输出；校验在 `WorkflowService` 内做 |
| R-3 | 回滚点只记「上一张成功单」，不校验目标环境真实状态是否仍等于该单 | 回滚到一个已被手工改动覆盖的状态 | 部署单落 `commit_sha` + `image` + `sha256`；真正回滚前做一次实际状态比对，不一致则要求人工确认；MVP 阶段只保证记录正确，不保证世界没变 |
| R-4 | 探活走 `local`，与真实部署环境的网络 / 端口差异 | 本地探活通过不代表部署可用，容易给假绿灯 | 产物里显式标 `mode='local'` 与探活 URL；报告口径写明「MVP 探活仅证明进程可达」，不写「部署成功验证」 |
| R-5 | 前端在 M5 才接数据，之前 `demoStore` 与真实接口并存 | 界面显示与库内事实不一致，演示时误导 | M5 前在页面上标注示例数据（或在路由层挡住）；M5 一次性替换数据源并加空态，不留双写 |
| R-6 | 新表 / 扩列都要动 `CHECK` 约束，SQLite 必须重建表 | 迁移写错会丢数据 | 沿用 `db.py:600` 的探测 + 重命名 + 逐列搬运模式；迁移函数带幂等判断，测试覆盖「旧库迁移一次、再启动一次」两条路径 |

---

## 9. 验收总表

把 §4.1 的判定标准拆成可勾选项，全部勾上才算 MVP 达成：

- [x] **V-1 单 worker 边界明确**：多 worker 启动时离屏执行器被拒绝且给出可读原因（`tests/integration/test_workflow_runner.py:284` 断言 4 worker 时 `workflow_launcher is None` 且原因含 worker 数）。
- [x] **V-2 任务单闭环**：一条 `workflow_tasks` 记录带 `project_id`、优先级、来源，能从 `todo` 走到 `done`，非法迁移返回 409（`tests/unit/test_workflow_store.py:22` 断言 `project_id` / `priority` / `source`，`:65` 走完全程，`:72` 断言 409）。
- [x] **V-3 多阶段推进**：一个 run 至少产生 `需求 → 开发 → 测试 → 评审` 四个 `workflow_stages` 行，顺序与 `seq` 一致。
- [x] **V-4 阶段审批生效**：阶段结束进入 `awaiting_approval`，run 为 `parked`；批准推进、拒绝停留并记录 `note`；重复请求幂等。
- [x] **V-5 产物可校验**：每阶段至少一条 `workflow_artifacts`，带 `path` 与 `sha256`；缺最小字段的阶段不进入下游。
- [ ] **V-6 PR 交付**：开发阶段产出分支与 PR，`git_push` 未被用来推 `main`，PR base 为 `main`。
- [x] **V-7 部署单完整**：部署单含 `commit_sha / image / env / rollback_point`，缺字段拒绝落库。
- [x] **V-8 生产门禁硬拦**：`env='prod'` 无 `gate='prod'` 的 `approved` 审批时不能进入 `deploying`；Agent 自批被拒（409）。
- [x] **V-9 回滚点正确**：失败部署不覆盖上一张 `succeeded` 单的 `rollback_point`；回滚单可通过 `rollback_of` 反查目标。
- [x] **V-10 探活闭环**：部署后按 `health_path` 探活，结果落 `evidence` 产物；失败时运维阶段产出诊断与建议，不执行生产动作。
- [x] **V-11 断连不中止**：客户端断开后 run 继续跑完（`tests/integration/test_workflow_runner.py:155` 的 `test_client_disconnect_does_not_stop_run`：HTTP 返回 202 后关闭连接，run 仍 `running`，放行后落到 `succeeded`）。
- [x] **V-12 重启可复原**：进程重启把 `running/parked` 标 `interrupted`，`run_detail` 仍能取到全部阶段 / 产物 / 审批（`tests/integration/test_workflow_runner.py:218` 的 `test_run_detail_survives_restart_reap`：reap 后 run 为 `interrupted`，阶段 / 产物 / 审批 id 全部可取）。
- [x] **V-13 表归属合规**：八张 workflow 表全部登记在 `config/architecture.yaml:tables.workflow`，`python scripts/check_architecture.py` 通过（八张表齐备，棘轮 `ok`，`deep_imports=0`）。
- [x] **V-14 门禁全绿**：`ruff`、`mypy`、`lint-imports`、文件行数 / 内聚 / 复杂度 / 注释棘轮、`python scripts/check_gate_plan.py` 全部通过，覆盖率不低于 80%（`local_gate.py full` 22/22 通过，全量 pytest 覆盖率 89.57%）。
- [x] **V-15 前端接真数据**：`web/src/pages/delivery/**` 从 `/api/workflow/*` 读数据，`npm run lint` / `npm run typecheck` / `npm run test` 绿，页面无写死的示例项目。
- [ ] **V-16 dogfooding 自举**：一条本仓库真实小任务走完 M1–M5 全链路，PR 号、合并提交、部署单 `commit_sha`、产物 `sha256` 四者互相可核对。

其中 V-1 / V-2 / V-3 / V-4 / V-5 / V-11 在 M1 结束时即可勾选，V-7 / V-8 / V-9 属 M3，V-10 属 M4，V-15 属 M5，V-16 属 M6。任何一个里程碑验收未过，不进入下一个。

M1–M5 之后仍未勾选的两项，都需要真实执行而非补测：

- **V-6**：现有 `tests/unit/test_gitops_tools.py` 已覆盖 `git_push` 拒推 `main`、PR base 校验（`:83` / `:120` / `:171`），但「开发阶段在真实 run 里产出分支 + PR，并把 `commit_sha` 写回部署单」这一段只有工具级证据，缺端到端链路，留到 M6 自举时用真实任务补齐。
- **V-16**：dogfooding 自举本身是 M6 交付物，需一条本仓库真实小任务走完 M1–M5，四类编号互相可核对。
