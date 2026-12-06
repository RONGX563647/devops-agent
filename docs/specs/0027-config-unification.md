# SPEC-0027：配置统一与可发现性

- 状态：已实现
- 日期：2026-12-06
- 相关：ADR-0010（配置统一）、ADR-0005（运行期配置集中到 SQLite）

## 1. 问题

配置散在多处**本身不是问题** —— 不同存储对应不同的信任边界、生命周期与写权限。
真正的问题是**契约不统一**：

1. 不可发现：`/api/config` 只覆盖 config.db 的九个域；模型文件、52 个环境变量、
   构建期契约、密钥都不在同一张图里。
2. 解析不一致：同一个布尔量在不同模块语义不同；空串有时算「未设置」，有时算
   「显式空」。
3. 元信息重复：域清单、env 白名单、可编辑字段、默认值散在四处，新增一个键要
   改四处，漏一处就出现「界面没有、日志没有、来源说不清」。
4. 两套真相：模型参数同时写 `model.local.yaml` 与 `settings` 表。

## 2. 目标

- 任意一个生效配置键都能回答：**当前值 / 来源 / 存储位置 / 生效时机 / 谁能写 /
  是否密钥**；
- 只有一套解析算法、一套来源语义、一个环境变量读取入口；
- 物理存储不合并，但每类存储都变成同一注册表的条目；
- 模型参数收敛为单一写路径；
- 新增配置键漏声明时，CI 直接失败。

## 3. 方案

### 3.1 配置分类

| class | 存储 | 运行时可写 | 例子 |
|---|---|---|---|
| `runtime` | yaml 基线 + `config.db` + env | 有写入口的域 | health / input / memory / gateway / sandbox / workspace / capability / model |
| `reviewed` | git yaml | 否 | `policy.yaml` 的高危正则 |
| `build` | 仓库文件 | 否 | `gates.yaml`、`size-baseline.json`、`architecture.yaml` |
| `secret` | `.env` / 环境变量 / `secrets` 表 | 走密钥入口 | API key、OSB key、Secret key |
| `bootstrap` | 环境变量 | 否 | `CONFIG_MODE` / `CONFIG_DB` / `CONFIG_DIR` |
| `facts` | 业务表 | 走业务 API | capability 启停、workspace 绑定 |

### 3.2 注册表

`config/registry.py` 生成 `REGISTRY` 与 `BY_DOMAIN_KEYS`：

- 叶子键从 pydantic 模型自动展开（默认值、类型）；
- env 关联由 `ENV_SPECS.config_key` 提供；
- 域级元信息（class / hot / owner / writable_via）声明一次，
  `config/store/registry.py`、面板、`doctor` 都从它派生。

### 3.3 环境变量 Broker

`config/environment.py`：

- `ENV_SPECS`：全部 52 个变量的声明（名字、类型、是否密钥、作用域、对应配置键）；
- `env_str` / `env_bool` / `env_int` / `env_float` / `env_list` / `env_paths`：
  统一解析；布尔为 `1/true/yes/on`；
- `env_optional`：区分「未设置」与「设为空」；
- `env_secret`：密钥读取（返回值不进日志）；
- `env_dynamic`：动态名（provider 的 `env:NAME`）；
- `process_env`：交给子进程的整份环境副本（`git` 继承环境用）。

### 3.4 单一写路径

- 模型部署默认写入 `config.db` 的 `model` 域，与其它运行期域共用表、事务、审计；
- `model.local.yaml` 降级为基线（低于数据库），手改仍生效；
- 旧 `settings['model_config']` 只读保留，首次读参数时一次性迁移；
- `save_setting` 写路径删除；`load_setting` 仅供迁移读取。

### 3.5 版本号取自本次写

`patch` / `reset` / `replace_managed` 返回的版本与负载都来自**事务内**捕获的
状态。旧实现提交后回读，并发写时两个写者可能拿到同一个版本号（乐观锁形同虚设）。

### 3.6 读接口

| 接口 | 用途 |
|---|---|
| `GET /api/config` | 域清单 + 分类（新增 `classes`） |
| `GET /api/config/{domain}` | 单域快照（新增 `class` / `owner` / `writable_via`） |
| `GET /api/config/tree` | 全量配置树：逐键值 / 来源 / 存储 / hot / owner |
| `GET /api/config/env` | 环境变量清单（值脱敏） |
| `GET /api/config/resolved?key=` | 单键解析 |
| `GET /api/config/doctor` | 体检报告（含非法 env 与默认漂移） |
| `GET /health` | `config.env` 与 `config.env_invalid` |

CLI：

```bash
python -m devops_agent.config doctor [--json]
python -m devops_agent.config export <domain>
```

## 4. 门禁

| 门禁 | 规则 |
|---|---|
| `scripts/check_env_reads.py` | 业务模块（`config/` 之外）不得出现 `os.environ` / `os.getenv` |
| `scripts/check_baseline_duplicates.py` | 运行期基线不得复制代码默认值（`model.yaml` 除外） |
| `tests/unit/test_config_registry.py` | 注册表覆盖全部 pydantic 字段；每个运行期域有写入口 |
| `tests/unit/test_config_environment.py` | 统一解析语义；未声明变量报错；密钥脱敏 |

## 5. 迁移

| 阶段 | 内容 | 状态 |
|---|---|---|
| P0 | 注册表骨架 + `doctor` + CLI | 完成 |
| P1 | Env Broker + AST 门禁 | 完成 |
| P2 | 域清单 / env 白名单 / `EDITABLE` 合并进注册表 | 完成（`EDITABLE` 保留在模型侧，字段集由 `BOUNDS` 单点维护） |
| P3 | 模型配置迁入 `config.db` | 完成 |
| P4 | 基线去重 + class 门禁 | 完成 |
| P5 | 全量读接口 + `/health` 暴露 | 完成 |
| P6 | 删除旧写路径（`save_setting`）与兼容别名 | 完成 |

## 6. 验收

- `python -m devops_agent.config doctor` 列出全部 184 个配置键，含来源与存储；
- 业务模块 `os.environ` 直读归零（AST 门禁）；
- 模型参数只有一条写路径，`settings` 表不再被写；
- 基线不含与代码默认相同的项；
- `/api/config` 现有字段保持兼容（新增字段只增不改）；
- 覆盖率 ≥ 80，架构 / 内聚 / 行数棘轮不变。

## 7. 已知取舍

- `config.db` 与观测库分开（寿命不同）：测试需分别隔离 `DEVOPS_AGENT_CONFIG_DB`
  与 `DEVOPS_AGENT_DB_PATH`；
- `model.yaml` 保留在基线豁免名单：它的 `null` 是「交给供应商默认」的显式声明，
  删掉读者就看不出这项是没配的；
- `policy.yaml` 仍是只读的安全域知识，不进注册表的运行时写路径。
