# ADR-0006：模块化单体 + 模块内六边形 + 共享内核

- 状态：Accepted
- 日期：2026-11-29
- 决策者：项目所有者
- 相关：ADR-0004（按变更原因拆分）、ADR-0005（配置中心）、ADR-0008（网关子包）、
  ADR-0007（行数策略）、`config/architecture.yaml`、`scripts/check_architecture.py`

## 背景

当前后端按**技术分层**切包：`gateway/` 是 HTTP 中心，`runtime/` 是编排，其余能力各自
成包。实测的后果都是可度量的：

| 指标 | 基线 | 问题 |
|---|---|---|
| 模块级 SCC（>1 个包） | 1 个，含 9 个包 | `executor, governance, memory, model_settings, observability, openjudge, runtime, secrets, tools` 成环，任何一处改动都可能沿环传播 |
| 跨包深路径 import | 110 条语句 / 35 条包对边 | 读代码必须同时打开多个包的内部文件 |
| `APIRouter` | 17 个，11 个在 `gateway/routes` 外 | 端点散落，找 API 要全局搜索 |
| 根模块 | 8 个 | `config*.py` / `model_api.py` 等没有归属 |
| 公共 API | 9/16 个包有 `__all__` | 「能 import 什么」靠口头约定 |
| 泛化命名 | 11 个 `api.py` / `schemas.py` / `deps.py` | 文件名不表达职责 |

根因不是「文件太大」，而是**模块边界与业务能力不重合**：改一个权限规则要横跨
`governance`、`runtime`、`gateway` 三个包；新增一个只读指标端点要改 `observability`
与 `gateway` 两处装配。

## 决策

采用**模块化单体 + 模块内六边形 + 共享内核**，一句话：

> 按业务能力垂直切模块；模块内分 domain/application/adapters；模块之间只走公共 API
> 与领域事件；共享内核只放契约、记录、端口与配置；`app/` 是唯一组合根。

### 1. 模块地图（18 个模块）

| 模块 | 职责 | 允许依赖 |
|---|---|---|
| `contract` | 线协议、错误码、状态枚举、事件类型 | 无 |
| `records` | 持久化记录模型 | `contract` |
| `ports` | 同步端口协议（`RunTracker` / `EventBus` / `Clock` …） | `contract`, `records` |
| `config` | 部署配置 schema 与加载 | `contract` |
| `permission` | 档位、风险分级、确认规则、shell 词法 | `contract`, `config` |
| `tooling` | 工具名、schema、web_search | `contract`, `config` |
| `execution` | 沙箱与执行边界 | `contract`, `config` |
| `input` | 7 阶段输入管线与附件 | `contract`, `config`, `ports` |
| `security` | 脱敏、密钥保险箱、中间件 | `contract`, `config`, `ports` |
| `workspace` | 工作区与 git 操作 | `contract`, `config`, `ports` |
| `memory` | 短/中/长期记忆、观察、策略 | `contract`, `config`, `ports` |
| `model` | 模型参数、目录、能力声明 | `contract`, `config`, `ports` |
| `settings` | 运行期配置覆盖（原 `config_store`） | `contract`, `config`, `ports` |
| `conversation` | 会话、turn、SSE、确认生命周期 | 上述能力模块 + 内核 |
| `telemetry` | 运行记录、span、健康分、只读 API | `contract`, `records`, `ports`, `config` |
| `evaluation` | 评测子应用（题库、裁判、报告） | `contract`, `records`, `ports`, `conversation`, `memory`, `tooling`, `model` |
| `devtools` | 提示词 lint 等开发工具 | `contract`, `permission`, `tooling`, `model` |
| `app` | 组合根、启动、CLI、HTTP 挂载 | 全部 |

完整列表与表归属见 `config/architecture.yaml`（唯一事实源）。

### 2. 模块内分层（按规模启用，不建空壳）

```text
<module>/
├── __init__.py        # 公共 API + __all__ + 30 行模块说明
├── domain/            # 实体、值对象、纯策略；无 IO、无框架
├── application/       # 用例编排；只依赖 domain + ports
└── adapters/          # HTTP / SQLite / 框架实现；实现 ports
```

小模块允许扁平（`rules.py` + `adapters.py`），不强制三层。判据是**变更原因数**与
规模，而不是目录好看。

### 3. 跨模块只有两条通道

- **同步**：`from devops_agent.permission import resolve_profile, decide`，目标符号必须
  在对方 `__init__.__all__` 中；禁止 import 内部文件与 `_private`。
- **异步**：`EventBus.publish(RunFinished(...))`，订阅方按 `event_id` 幂等；事件失败只
  记日志，不阻断会话。run 生命周期必须同步（SSE 需要立刻拿到 `run_id`），走
  `RunTracker` 端口而不是事件。

### 4. 硬约束（由 `check_architecture.py` + `.importlinter` 执行）

| 编号 | 规则 |
|---|---|
| D1 | 依赖方向构成 DAG：内核 → 能力模块 → `conversation` → `app`；`telemetry` / `evaluation` 为旁路/子应用，不被能力模块依赖 |
| D2 | 模块级 SCC 必须为 1；禁止用函数内 import 掩盖环 |
| D3 | 跨模块只认 `__init__.__all__` |
| D4 | HTTP 只在 `*/adapters/http*`；domain/application 不出现 `Request` / `APIRouter` / 状态码 |
| D5 | 持久化只在适配器；domain/application 不出现 SQL |
| D6 | `agentscope` 只在声明过的适配器；`py-openjudge` 只在 `evaluation/application/judge/` |
| D7 | 一个表只有一个可写模块；跨模块只能走拥有者的查询 API |
| D8 | `src/devops_agent/*.py` 只允许 `__init__.py` |
| D9 | 只有 `app/` 可以同时 import 多个模块的适配器 |

## 迁移路线

按模块分阶段，每阶段独立 PR，指标只能变好：

1. **Phase 0**（本 ADR）：定地图、基线、脚本与门禁，不动业务代码。
2. **Phase 1**：共享内核 `contract/records/ports/config`，根模块 8 → 4。
3. **Phase 2**：`observability` → `telemetry`，引入端口与事件，切断 `conversation → telemetry`。
4. **Phase 3**：`permission` / `tooling` / `execution`，切断三条环边。
5. **Phase 4**：`input` / `security` / `workspace` / `memory`。
6. **Phase 5**：`model` / `settings`，根模块归零。
7. **Phase 6**：`evaluation` 子应用。
8. **Phase 7**：`conversation` / `app`，旧包退役，全量启用公共面契约。

每阶段退出标准见 `docs/wiki/Architecture.md` 与 `config/architecture.yaml` 的 `limits`。

## 影响

- 收益：找功能从「跨 5 个包」变成「进 1 个模块」；依赖方向可脚本验证；新增端点落在
  所属模块的 `adapters/http.py`。
- 代价：迁移期需要双轨（旧包与新模块并存），`architecture.yaml` 与基线必须同 PR 更新；
  模块内目录比平铺更深一层。
- 不改变：HTTP 路径、SSE 帧、错误码、配置键、数据库 schema 与前端契约。

## 不做什么

- 不拆微服务、不引入 Kafka/Redis；单进程模块化单体足够。
- 不引入 DI 框架、事件溯源或 CQRS 全套。
- 不做一次性大爆炸重写；按模块迁移，每步可运行、可回滚。
- 不保留兼容 re-export；迁移一次到位，避免第二公开面。
- 不新增 `core/`、`common/`、`utils/`、`base/` 这类无职责包名。
