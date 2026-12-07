# ADR-0010：配置统一为「一份声明 + 一个 Broker + 一套来源」

- 状态：Accepted
- 日期：2026-12-06
- 决策者：项目所有者
- 相关：ADR-0003（模型参数落盘）、ADR-0005（运行期配置集中到 SQLite）、
  ADR-0007（内聚优先）、SPEC-0027（配置统一与可发现性）

## 背景

ADR-0005 把运行期部署策略收进 `config.db`，解决了「改配置要重启」与「找不到
来源」两个问题。但它只覆盖了**九个域**，仓库里仍然并存四套配置元信息：

| 元信息 | 位置 | 后果 |
|---|---|---|
| 域清单与 env 白名单 | `config/store/registry.py` | 与模型侧 `EDITABLE` 各写一遍 |
| 默认值与校验 | pydantic 模型 | 正确，但没人知道全量有多少键 |
| 可编辑字段 | `model/settings/bounds.py` | 第二份「哪些键可改」的事实 |
| 环境变量 | 31 个模块直读 `os.environ` | 52 个变量，解析语义各不相同 |

由此产生三类真实问题：

1. **不可发现**：`/api/config` 只覆盖 config.db 的九个域；模型文件、env、构建期
   契约、密钥都不在同一张图里。排障时最常问的「这个值哪来的」要么查三处接口，
   要么全文搜索 `os.environ`。
2. **解析不一致**：同一个布尔量在 `tooling` 里是 `== "1"`、在 `evaluation` 里是
   `in {"1","true","yes","on"}`；空串在有的地方算「未设置」，有的地方算「显式空」。
3. **两套真相**：模型参数同时写 `model.local.yaml`（真相）与 `settings` 表（账本），
   两处都能写、各自失效一半。

## 决策

### 1. 一份声明：`config/registry.py`

每个生效配置键在注册表里声明一次：`class`（runtime / reviewed / build / secret /
bootstrap / facts）、默认��、类型、来源链、生效时机、owner、写入口、是否密钥。

- 叶子键由 pydantic 模型**自动展开**（默认值、类型来自模型本身，不抄第二遍）；
- env 变量由 `config/environment.py` 的 `ENV_SPECS` 关联；
- 域级元信息（class / hot / owner / 写入口）在 `DOMAIN_META` 里声明一次，
  `config/store/registry.py` 与面板都从它派生。

### 2. 一个 Broker：`config/environment.py`

业务模块**不再直接读 `os.environ`**：

- 统一解析：`env_str` / `env_bool` / `env_int` / `env_float` / `env_list` /
  `env_paths`，布尔统一为 `1/true/yes/on`；
- 显式区分「未设置」与「设为空」：`env_optional`；
- 密钥只走 `env_secret`，返回值不进日志；
- 动态名（provider 的 `env:NAME`）走 `env_dynamic`，仍然只有一个读取点；
- `scripts/check_env_reads.py` 用 AST 把这条规则变成 CI 事实。

### 3. 一套来源与一条写路径

- 模型参数并入 `config.db` 的 `model` 域，与其它运行期域共用同一张表、同一份
  事务与审计；`model.local.yaml` 降级为**基线**（低于数据库），手改仍生效；
- 旧 `settings['model_config']` 只读保留，第一次读参数时一次性迁移；
- 写路径只剩一条：`config.store.patch` / `replace_managed`（owner 模块）；
- 版本号与负载都取自**本次事务内**捕获的状态：并发写时两个写者不会拿到同一个
  版本号（此前的实现是提交后回读，会读到别人的更高版本）。

### 4. 物理不合并，逻辑合并

`config.db` 与观测库仍然分开（寿命与清理策略不同）；`policy.yaml` 仍是安全域知识、
只读；`gates.yaml` 仍是构建期契约。它们在注册表里各归其类，`doctor` 一张表列全。

### 5. 两条新门禁

- `scripts/check_env_reads.py`：业务模块直读 `os.environ` 即失败；
- `scripts/check_baseline_duplicates.py`：运行期基线不得复制代码默认值
  （`model.yaml` 除外——它的 `null` 是「交给供应商默认」的显式声明）。

## 影响

| 指标 | 之前 | 之后 |
|---|---|---|
| 直读 `os.environ` 的业务模块 | 31 | 0 |
| 配置元信息的位置 | 4 处 | 1 处（注册表） |
| 「这个值哪来的」可查性 | 需查 3 处 | `doctor` 一张表 |
| 模型参数写路径 | 2 条（文件 + settings 表） | 1 条（config.db） |
| 环境变量布尔语义 | 至少 2 种 | 1 种 |
| 全量配置键 | 不可数 | 184（注册表自动展开） |

代价：

- 业务模块多一层 `env_*` 调用；读 env 的语义从「随手 `os.environ.get`」变成
  「声明过才能读」，新增变量必须先进 `ENV_SPECS`；
- `config.db` 与观测库分开，测试要分别隔离两个路径；
- 注册表在 import 期展开，新增 pydantic 字段若未进 `DOMAIN_META` 会缺 owner /
  写入口（单测 `test_registry_covers_all_pydantic_fields` 钉住覆盖率）。

## 不做什么

- **不引入第三方 DI / 配置框架**：依赖图小，显式表更易审；
- **不合并 SQLite 库**：配置寿命与轨迹寿命不同；
- **不把 `policy.yaml` 变成可在线编辑**：安全域知识必须走 git 评审；
- **不把构建期契约搬进数据库**：CI 在干净 checkout 上跑，没有数据库；
- **不为了统一而改变生效时机**：immediate / next_turn / restart 的区分保留。
