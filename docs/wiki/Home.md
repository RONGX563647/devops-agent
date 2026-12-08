# devops-agent Wiki

本 Wiki 是 [README](../../README.md) 的分层展开版：README 回答「是什么、怎么跑」，
这里回答「为什么这样切分、每一层实际接了哪些代码」。所有结论以当前 `src/` 代码、
`config/*.yaml` 与 `config/architecture.yaml` 为准。

## 阅读顺序

| 页面 | 讲什么 |
|---|---|
| [Architecture.md](Architecture.md) | 20 个模块的依赖方向、框架隔离边界、请求从进入网关到落库的完整链路 |
| [Permissions.md](Permissions.md) | 5 档权限的构成、确认挂起与续跑协议、`prefix` 沉淀规则、会话隔离 |
| [Observability-and-Eval.md](Observability-and-Eval.md) | SQLite 表结构、健康分口径、评测子命令、规则门禁六类检查、P1–P4 lint |
| [Frontend.md](Frontend.md) | 前端口径：API 错误形状、null-vs-0、会话状态与看门狗、轨迹 / 质量 / 设置页的取舍、可访问性约定 |
| [Development-Workflow.md](Development-Workflow.md) | worktree + PR 流程、fast / full 两档本地门禁、CI 编排（changes/policy/子 job/quality）、nightly 评测 |
| [Quality-Gates.md](Quality-Gates.md) | 各门禁脚本的口径与取舍（代码里读不出的「为什么」）、阈值唯一来源 |
| [Testing.md](Testing.md) | 每个测试文件钉住的不变量、失败矩阵（现象→根因→用例）、SPEC 锚点 |
| [Python-Standards.md](Python-Standards.md) | python-architect 检测报告：0 error / 10 warning / 41 info 的逐条判定 |

设计决策另见 [ADR](../adr) 与 [SPEC](../specs)：
- [ADR-0001 可观测性前端](../adr/0001-agent-observability-frontend.md)
- [ADR-0002 权限模型](../adr/0002-permission-model.md)
- [ADR-0006 模块化单体](../adr/0006-hybrid-architecture.md)
- [ADR-0007 内聚优先于行数](../adr/0007-cohesion-over-line-count.md)
- [ADR-0012 CI 关键路径](../adr/0012-ci-critical-path.md)
- [SPEC-0010 权限单一事实源](../specs/0010-permission-single-source.md)
- [SPEC-0028 注释规范](../specs/0028-comment-discipline.md)

## 一句话定位

当前代码的**实际形态**是：单 Agent（AgentScope 2.x `Agent` + `ReActConfig`，可换
6 类角色定义）+ 5 档权限 + 确认挂起/续跑 + 7 阶段输入管线 + 配置中心四层合流
+ 工作区 / 本地 / Docker / OpenSandbox 四种执行面 + 能力中心（MCP / 技能）
+ 三层记忆 + 端到端可观测性（事件流 → SQLite → HTTP → React）
+ 完整评测闭环（题库 / 判卷 / 裁判 / 基线 / 静态 lint / nightly）。

尚未接线的部分（只在单测与集成测试里被调用）：
- `memory/ledger.py` 的 `build_mem0_middleware`
- `conversation/runtime/supervisor.py` 的编队能力：`PipelineSpec` / `build_pipeline`
  已由 `assembly._driver_for` 支持，但 HTTP 入口不传 `pipeline`；`workflow_runs`
  的 `pipeline` 列只是排队记录（执行器「由后续 PR 提供」）

`execution/boundary.py` 的 `build_docker_workspace` 已由 `execution/creation.py`
（`SandboxManager` 的工作区工厂）使用，不是未接线代码。

## 关键约束速查

| 约束 | 事实来源 |
|---|---|
| `agentscope` 的 import 分布在 27 个文件 / 55 处 | `grep -rn 'import agentscope\|from agentscope' src/`（见 `check_architecture.py` 的 `framework_files`） |
| 工具名只有 `contract/__init__.py` 一处定义 | `READONLY_TOOL_NAMES` / `WRITE_TOOL_NAMES` / `GITOPS_TOOL_NAMES` / `SEARCH_TOOL_NAME` |
| 模块依赖与表归属只有 `config/architecture.yaml` 一处声明 | `scripts/check_architecture.py` + `lint-imports` |
| 参数取值只有 `model/settings/resolve.py` 一处解析 | 会话 > config.db > yaml > env > 框架默认 |
| 每个工具独占一个 backend（默认 `_WorkdirBackend(cwd)`） | `tooling/catalog.py` |
| 覆盖率门槛 80%（后端）/ 65%（前端），不得放宽 | [config/gates.yaml](../../config/gates.yaml) |
| 源码默认不写解释性注释与 docstring | [SPEC-0028](../specs/0028-comment-discipline.md) + `scripts/check_comments.py` |
