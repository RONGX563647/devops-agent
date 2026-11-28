# ADR-0007：废除 500 行硬限，改用内聚 / 复杂度 / 公共面门禁

- 状态：Accepted
- 日期：2026-11-29
- 决策者：项目所有者
- 相关：ADR-0006（混合架构）、`config/gates.yaml`、`config/size-baseline.json`、
  `scripts/check_file_size.py`、`scripts/check_cohesion.py`

## 背景

后端长期执行「单文件 ≤500 物理行」。实测这条规则既没有阻止大杂烩，也制造了碎片：

| 现象 | 数量 | 说明 |
|---|---|---|
| <60 行的文件 | 49 | 其中 23 个不足 30 行；不少只是转发出一个函数 |
| 非 `__init__` 碎片 | 31 | 合并后能显著减少跨文件跳转 |
| 泛化命名 | 11 | `api.py` / `api_schemas.py` / `schemas.py` / `deps.py` |
| 500 行附近的大文件 | 3 | `observability/api.py` 499、`config_schema.py` 499、`memory/short_term.py` 479 |

一个 200 行的文件可能塞着 3 个互不相干的职责，一个 60 行的文件可能只是
`from … import x` 的转发。**行数不能衡量职责是否单一**；按行数拆只会把一次阅读
变成多次跳转。

## 决策

### 1. 后端行数改为软硬线

| 门禁 | 阈值 | 行为 |
|---|---|---|
| 软线 | 800 行 | 提示，不失败 |
| 硬线 | 1,200 行 | 失败；除非在 `config/size-baseline.json` 登记豁免（登记即上限，只能下降） |

前端 `web/` 保持 500 行不变（与 ESLint / Vitest 既有阈值一致）。

### 2. 用真正影响可读性的指标替代行数

由 `scripts/check_cohesion.py` 执行，全部为棘轮（不得比基线差）：

| 指标 | 最终目标 | 说明 |
|---|---|---|
| 单文件公开顶层符号 | ≤8 | def / class / 公开赋值；防止「大文件塞 20 个入口」 |
| 单文件导入边 | ≤12 | 防止一个文件同时依赖 HTTP、SQL、框架与业务 |
| 碎片文件（非 `__init__`、<60 行） | ≤25 | 要么并入所属模块，要么说明是独立契约/数据表 |
| 泛化命名 | 0 | 禁止 `api.py` / `view.py` / `utils.py` / `base.py` |
| 圈复杂度 | ≤10 | 沿用 `check_gates.py` 的 radon 检查 |

模块级公共 API（`__init__.__all__`）另有 ≤15 的上限，由架构门禁在 Phase 7 启用。

### 3. 迁移期用基线棘轮，而不是一刀切

当前存量必然超过最终目标（例如单文件公开符号最大 25）。因此 Phase 0 先把实测值写入
`config/arch-baseline.json`：

- 当前值 **不得比基线更差**（越低越好的指标）；
- 公共面覆盖率 **不得下降**；
- 迁移完成后用 `--write-baseline` 手动下调，基线只能向目标收敛。

这样每个迁移 PR 都能独立通过 CI，但不会悄悄让结构变差。

### 4. 豁免必须显式、可审计

超过硬线的文件只有两条路：拆职责，或登记到 `config/size-baseline.json` 并在 PR 描述里
说明理由。禁止用压缩空行、堆注释、`# noqa` 规避行数门禁。

## 影响

- `config/gates.yaml` 的 `quality_gates.max_lines` 改为 `soft_lines` / `hard_lines`；
- `scripts/check_file_size.py` 区分后端与前端阈值；
- 新增 `scripts/check_cohesion.py` 并接入 CI；
- `AGENTS.md §3.7` 删除「500 行硬上限」，改为内聚优先与棘轮说明。

## 不做什么

- 不为降行数而拆文件；也不为「文件够大」把无关代码塞在一起。
- 不用行数作为唯一质量指标；复杂度、公开符号、导入边与测试覆盖共同决定。
- 不放宽覆盖率门禁（仍为 80%）。
