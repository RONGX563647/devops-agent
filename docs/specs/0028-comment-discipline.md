# SPEC-0028：源码零解释性注释

- 状态：已实现（部分：19 个小模块待合并）
- 日期：2026-12-07（修订）
- 基线：`main@db6d712`
- 关系：取代本文件先前的「注释预算」方案；与 AGENTS.md §3.7、ADR-0007 对齐。
- 范围：`src/devops_agent/**/*.py`

---

## 0. 结论

源码默认**不写解释性注释与 docstring**。可读性由命名、类型、小函数和测试承担；
长「为什么」、失败矩阵、事故复盘放 ADR / spec / commit message / 测试名。

判断标准只有一句：**删掉注释，代码还站得住吗？** 站不住就重写代码，而不是补注释。

---

## 1. 已执行的改动

PR #243（`main@db6d712`）：

| 项 | 结果 |
|---|---|
| 删除解释性注释 / docstring | 263 个文件，约 -8800 行 |
| 重写沙箱编排 | `workspace/adapters/sandbox_runtime.py` 887 → 838 行；引入 `_Provision` 上下文、`_set_state`、`_record_ready`、`_is_sandbox`，把 `prepare → _provision → _converge` 改成线性流程 |
| 保留的机器指令 | `# noqa`、`# type: ignore` |
| 保留的接口文档 | FastAPI 路由函数 docstring（进入 OpenAPI） |
| 保留的运行时字符串 | SQL / YAML 模板里的 `#`（不是源码注释） |
| 存量例外 | 19 个模块（见 §3） |

CI 的架构棘轮在删除过程中发现：19 个小模块的 docstring 是它们唯一超过 60 行的原因。
删掉后会新增 19 个「碎片文件」（49 > 基线 30），因此暂时保留原文，见 §3。

---

## 2. 规则

- **R1 默认零注释。** 新增/修改的源码不得包含解释性行内注释或 docstring。
- **R2 例外仅三类：**
  1. `# noqa: CODE` / `# type: ignore[...]` 等机器指令；
  2. FastAPI 路由函数 docstring（会进入 OpenAPI 的 description，属于接口契约）；
  3. SQL / YAML 模板等运行时字符串内容（它们是写出的文件内容，不是源码注释）。
- **R3 长论证离开源码。** 选型、失败矩阵、已知限制进 ADR 或 spec；事故复盘进
  ADR / commit message / 测试 docstring；变更史进 CHANGELOG。
- **R4 不得用注释补偿复杂度。** 如果必须写注释才能让读者接受一段代码，先重写：
  改名、提类型、拆纯函数、补测试。重写后再判断是否还需要注释（通常不需要）。
- **R5 不变量用代码承载。** 阈值用常量/枚举，状态用类型/`CHECK`，顺序用测试，
  安全边界用校验函数；不要用注释复述这些事实。
- **R6 新增代码不得引入例外之外的注释。** 评审时看到解释性注释，直接要求删除
  并把论证移到 R3 指定的位置。

---

## 3. 存量例外：19 个 <60 行模块

这些模块删除 docstring 后会落到约 40–60 行，触发 <60 行的碎片棘轮。它们的代码
本身没有变化，只是注释占了行数；正确的退出方式是**合并进相邻模块**，不是永久豁免。

| # | 模块 | 合并方向（建议） |
|---|---|---|
| 1 | `permission/presets.py` | `permission/model.py` 或 `permission/__init__.py` |
| 2 | `conversation/application/ending.py` | `conversation/application/orchestrate.py` |
| 3 | `config/store/health.py` | `config/store/__init__.py` / `store.py` |
| 4 | `workspace/queries.py` | `workspace/store.py` 或 `service.py` |
| 5 | `storage/repository/pending.py` | `storage/repository/__init__.py` |
| 6 | `model/settings/payload.py` | `model/settings/bounds.py` |
| 7 | `telemetry/.../recorder/memory.py` | `recorder/recorder.py` |
| 8 | `telemetry/application/cost.py` | `telemetry/application/__init__.py` |
| 9 | `evaluation/memory/schema.py` | `evaluation/memory/runner.py` |
| 10 | `memory/episodic.py` | `memory/short_term.py` |
| 11 | `conversation/runtime/frames.py` | `conversation/runtime/events.py` |
| 12 | `conversation/settings.py` | `conversation/__init__.py` 或 `runtime/bootstrap.py` |
| 13 | `tooling/search_mode.py` | `tooling/web_search.py` |
| 14 | `memory/turns.py` | `memory/short_term.py` |
| 15 | `config/__main__.py` | `config/cli.py`（需新建聚合入口） |
| 16 | `telemetry/adapters/sqlite/pending_store.py` | 同目录 `store.py` |
| 17 | `memory/snapshot.py` | `memory/context.py` |
| 18 | `workspace/adapters/bindings.py` | `workspace/adapters/http.py` 或 `workspace/__init__.py` |
| 19 | `tooling/mcp_tools.py` | `tooling/catalog.py` |

**退出条件**：每个模块合并后，从本表删除；合并 PR 不得为了凑 60 行添加空函数或注释。
合并完成后，内聚棘轮的 `fragment_files` 基线应保持不变或下降。

---

## 4. 门禁与评审

当前没有自动的「注释检查器」；本规范靠人工评审与以下检查项落地：

- 新增源码中出现解释性注释 → 评审阻塞；
- 新增长 docstring → 评审阻塞；
- 用 `# noqa` 规避 lint/复杂度 → 评审阻塞（机器指令本身合法，理由必须成立）；
- 需要长注释才能解释的代码 → 要求重写，而不是接受注释。

后续可增加 `scripts/check_comments.py`（规则：除 §2 例外外零命中），接入
`config/gates.yaml`。在检查器落地前，不把「注释数量」作为 CI 指标。

---

## 5. 风险与缓解

| 风险 | 缓解 |
|---|---|
| 删掉有价值的「为什么」 | 先迁移到 ADR / spec / commit / 测试名，再删；迁移内容可检索 |
| 代码变得难读 | 用改名、类型、纯函数、测试替代注释；评审以「能否直接读懂」为标准 |
| 19 个模块长期例外 | 在 §3 登记退出条件；按模块合并，不永久豁免 |
| FastAPI 文档变空 | 路由 docstring 明确保留；其余 docstring 删除不影响 OpenAPI |
| 后续 PR 又写回注释 | AGENTS §3.7 与 §4 清单已同步；评审按 R6 执行 |

---

## 6. 与既有规范的关系

| 规范 | 变化 |
|---|---|
| AGENTS.md §3.7 | 删除「注释分三层」；改为默认零解释性注释、三类例外、存量例外 |
| AGENTS.md §4 | 「编排函数有步骤注释」改为「新增代码没有解释性注释」 |
| ADR-0007 | 补充：注释不是复杂度的补偿，需要长注释的代码应重写 |
| SPEC-0026 | 沙箱模块的设计论证保留在 spec/ADR；源码不再复述 |

---

## 7. 验收

- [x] PR #243 完成 263 个文件的注释清理与 `sandbox_runtime` 重写；
- [x] AGENTS.md §3.7 / §4 与本 spec 同步；
- [x] ADR-0007 补充「注释不是复杂度补偿」；
- [ ] 19 个存量模块按 §3 合并，合并后删除本表；
- [ ] 后续 5 个 PR 未新增解释性注释。
