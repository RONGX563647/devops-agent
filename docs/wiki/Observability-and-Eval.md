# 可观测性与评测

两块共用一条链路：**事件流是唯一数据源**，观测与评测都从它派生。

## 1. 数据链路

```
AgentScope 事件（pydantic 或 duck typing）
    │  conversation/runtime/events.py::event_to_dict
    ▼
telemetry/adapters/sqlite/recorder（RunRecorder）
    ├─► runs / spans（model·tool·permission·memory）/ input_stages
    ├─► telemetry/domain/scoring/report.py::report_run → 四维加权健康分
    └─► evaluation/harness ──► 轨迹 → 规则门禁 → 语义裁判 → 批次判决
    ▼
telemetry/adapters/http.py + evaluation/adapters/http/{read,edit,memory}.py
    ▼
React（/, /runs, /quality?view=…, /cost, /dashboard）
```

`event_to_dict` 先试 `model_dump(mode="json")`，拿不到就走 duck typing，所以单测
可以用假事件对象。`contract/events.py::SPAN_EVENT_TYPES` 决定哪些事件落 span：
`MODEL_CALL_*`、`TOOL_CALL_*`、`TOOL_RESULT_END`、`REQUIRE_USER_CONFIRM`、
`EXCEED_MAX_ITERS`、`MEMORY_*`；recorder 再把它们映射成
`model` / `tool` / `permission` / `memory` 四类 span
（`recorder.py::MEMORY_SPAN_NAMES` 另把 `CONTEXT_ASSEMBLED` 记为 `memory.assemble`）。

## 2. SQLite 表

可观测库默认为 `workspace/observability.db`（`DEVOPS_AGENT_DB_PATH` 可覆盖），
建表在 `storage/repository/db.py`。它是**一个库、多域共享的表集合**，不是每域一个库：

| 表 | 归属模块 | 用途 | 关键列 / 约束 |
|---|---|---|---|
| `runs` | telemetry | 一次运行 | `status` 由 `RunStatus` 枚举生成 CHECK；`health_score`；`work_ms` / `wall_ms`；`request_id` 部分唯一索引做幂等；`workspace_id` |
| `spans` | telemetry | 运行内步骤 | `type CHECK IN ('model','tool','permission','memory')`；`seq`；`parent_id`；`start_offset_ms`；`ttft_ms`；`tokens` / `*_tokens` |
| `input_stages` | telemetry | 输入管线 7 阶段 | `status CHECK IN ('ok','skip','error')`；`before_chars` / `after_chars` / `failed` |
| `eval_scores` | telemetry | 评分样本 | `dimension` 由 `EvalDimension`（correctness / performance / safety）生成 CHECK；`source CHECK IN ('human','judge','rule')` |
| `session_states` | conversation | 会话快照 | `session_id` 主键；`permission`（存**档位 key**）；`workspace_id`；`version` 乐观并发 |
| `settings` | model | 通用 KV | 存 `model_config` 部署默认；`version` 做乐观并发 |
| `session_memories` | memory | 情节记忆版本 | `session_id` + `version`；`is_active`；`budget` / `tokens_before` / `tokens_after` |
| `long_term_memories` | memory | 长期记忆 | `(scope, scope_id, norm_text)` 去重；`expires_at`；`hits` |
| `workspaces` / `workspace_repositories` / `workspace_sessions` / `workspace_sandboxes` / `workspace_worktrees` / `sandbox_orphans` | workspace | 工作区与沙箱绑定 | 见 `db.py` |
| `capabilities` / `capability_bindings` / `mcp_tools` / `capability_audit` | capability | 能力中心 | `kind CHECK IN ('mcp','skill')`；binding `scope CHECK IN ('global','workspace','session')` |
| `workflow_tasks` / `workflow_runs` / `workflow_stages` / `workflow_artifacts` / `workflow_approvals` | workflow | 软件工厂五实体 | 见 `db.py` |

另有两个**独立库**：

- 安全域：`security/vault.py` 的 `secrets` 表（Fernet 加密列），与观测库同路径但独立建表。
- 配置域：`config/store/schema.py` 的 `config_entries` / `config_domains` / `config_audit`，
  路径 `workspace/config.db`（`DEVOPS_AGENT_CONFIG_DB` 覆盖，`DEVOPS_AGENT_CONFIG_MODE`
  选择 `db` / `file`）。

评测库默认 `workspace/evals/openjudge.db`（`DEVOPS_AGENT_OPENJUDGE_DB_PATH` 覆盖），
表在 `evaluation/schema.py`：`oj_batches` / `oj_cases` / `oj_rubrics` / `oj_runs` /
`oj_settings` / `oj_calibrations`，记忆评测另有 `oj_memory_batches` /
`oj_memory_variants` / `oj_memory_cases` / `oj_memory_probes`。`oj_runs` 上的部分唯一
索引保证「任何时刻只有一个未完成任务」。

注意：`CREATE TABLE IF NOT EXISTS` 不给已有表补列，新增列必须显式 `ALTER`
（`db.py` 的 `_SPAN_COPY_COLUMNS` / `_LONG_TERM_COLUMNS` 就是这套迁移模式）。

### `work_ms` 与 `duration_ms` 为什么要分开

`duration_ms` 含用户读消息、离开页面的空闲时间；`work_ms` 是 span 并集，
只算真正在干活。健康分的耗时项优先用 `work_ms`，退不到才用 `duration_ms` ——
否则「用户去倒水五分钟」会把效率分打成 0。

## 3. 健康分（`telemetry/domain/scoring/`，口径 `v2`）

四维加权，权重来自 `HealthPolicy`（`config/schema.py` 字段默认，配置面板可覆盖）：

| 维度 | 权重 | 怎么算（`scoring/components.py`、`scoring/quality.py`） |
|---|---|---|
| `execution` 执行健康 | 0.35 | 成功 = 100，失败 = 0；成功再扣工具失败（`min(24, 8×失败数)`）+ 失败率超 20% 追加（`min(18, (rate−0.2)×30)`）+ 未收敛 15 |
| `efficiency` 效率成本 | 0.25 | 耗时 0.7 + token 0.3（`efficiency_split`）；缺项按剩余权重重归一化 |
| `quality` 效果质量 | 0.25 | `correctness` 评分按来源加权（human 1.0 / judge 0.8 / openjudge 0.7 / rule 0.6），再向先验 0.5 收缩（`quality_prior_weight` 决定收缩强度） |
| `safety` 安全合规 | 0.15 | `100 − 60×拒绝占比 − min(15, (拒绝数−1)×5)`；没有权限判定记录时按 100 处理（confidence 0.4） |

`openjudge` 这个来源不在 `eval_scores` 表里（表的 CHECK 只允许 `human` / `judge` / `rule`），
而是从评测库最新一批的赛道 `pass_rate` 投影成 `machine_samples`（`evaluation/store.py`
的 `machine_samples()`），按 `source_weights.openjudge` 参与加权 —— 这样「评测跑得好」
会体现在在线运行的 quality 维度里，但换了实验口径时只影响新算的分。

关键设计：

- **按步数给时间预算**：`latency_baseline_ms(5000) + per_step_baseline_ms(6000) × (模型调用数 − 1)`。
  固定基准会把「5 步的正常长任务」判成 0 分。
- **幂律衰减而不是线性归零**：`score = 100 × (预算/实际)^latency_exponent(0.6)` ——
  慢 2 倍约 66 分，慢 10 倍约 25 分。
- **token 按次均**：`total / max(1, 模型调用数)`，基准 12000/次；长会话不因总量大被误伤。
- **缺证据给 `None` 而非 0**：`value is None` 的维度不参与聚合，`coverage` 记录
  「这次拿到几成证据」，`confidence` 记录子分可信度。
- **`running` 状态不评分**：`execution` 直接返回 `None`（`note = "运行中，暂不评分"`）。
- 等级：`A ≥ 90 / B ≥ 80 / C ≥ 70 / D ≥ 60 / 其余 F`。

批量视图（`scoring/aggregate.py`）：`aggregate` / `percentile`（最近秩法）/
`distribution`（等宽桶）/ `dimension_averages` / `deficits`（`weight × (100 − 均值)`，
从大到小 —— 比单看均值更能回答「先修哪个」）/ `grade_counts` / `summarize`。

`summarize` 输出 `total_runs` / `success_count` / `failed_count` / `success_rate` /
`avg_health_score` / `p95_duration_ms` / `total_input_tokens` /
`total_output_tokens` / `token_proxy`（输入 + 输出）—— 真实单价按模型区分，所以只给
代理值供前端换算。

## 4. 评测：`devops_agent.evaluation` CLI

仓库里只有一套评测实现：`devops_agent.evaluation`（旧 `devops_agent.eval` 已整体
删除，题库为五赛道 90 例）。

```
python -m devops_agent.evaluation validate [--strict] [--baseline PATH] [--update-baseline]
                                          [--review-baseline PATH] [--update-review-baseline]
python -m devops_agent.evaluation run      [--track A] [--case ID] [--limit N]
                                          [--concurrency 4] [--timeout 180] [--trials 1..3]
                                          [--no-judge] [--offline-only]
                                          [--target-model M] [--judge-model M]
                                          [--gate-track D] [--exit-on non-pass|fail]
python -m devops_agent.evaluation grade    --traces PATH [--judge-model M]  # 换 plan/rubric 重判
python -m devops_agent.evaluation compare  --base 1 --head 2
python -m devops_agent.evaluation calibration import --file rec.json   # 导入裁判校准记录
python -m devops_agent.evaluation rubric   generate|verify|approve --name repo_qa_quality --version v1
python -m devops_agent.evaluation memory   run --plan eval/memory/plan.yaml
python -m devops_agent.evaluation memory   list
```

`--target-model` / `--judge-model` 只覆盖这一次：不传就取界面「用例与模型」里配的
值，再退到 `DEVOPS_AGENT_MODEL` / `DEVOPS_AGENT_JUDGE_MODEL`。
`--gate-track D` 是组件门禁：指定赛道全 pass 才退出 0，忽略整体 `partial`；
`--exit-on fail` 让 `unvalidated` / `insufficient` 不阻断，nightly 用它避免永久红灯
（默认 `non-pass`：任何非 pass 即 1）。

| 子命令 | 做什么 |
|---|---|
| `validate` | 校验用例 schema、fixture、`expected` 断言、`file_state` 路径与 `must_cite` 引用目标，**再比对覆盖率基线与审核债务基线** |
| `run` | 每例起临时工作区真跑 → 规则门禁 → 语义裁判 → 落 `summary.json` / `report.md` / `traces.jsonl` → 入库 |
| `grade` | 只重判：轨迹落盘一次后可换 plan / rubric 反复打分，不用重跑模型 |
| `compare` | 两批对比；`suite_sha` / `refs_sha` / `plan_sha` / `rubric_sha` / `prompt_sha` / `model` / `judge_model` / `oj_version` / `trials` 任一变化即写进 `not_comparable_reasons` |
| `calibration` | 导入裁判校准记录（人工标注的 judge vs 人工分） |
| `rubric` | 生成 / 校验 / 冻结语义评分的 rubric 工件 |
| `memory` | 确定性记忆评测（SPEC-0014，不调模型） |

### 为什么 `validate` 要带覆盖率基线

`validate` 只看「单条用例是否合法」。删掉半个题库，剩下的每一条依然合法 ——
门禁全绿，覆盖率腰斩。所以 `eval/openjudge/coverage.json` 记录各赛道 / 工具 /
subject / risk 的覆盖计数，`evaluation/benchmark.py::compare_coverage` 逐键比对，
只许涨不许跌。覆盖数确实需要下调时显式跑 `--update-baseline`，让它出现在 diff 里。

`review-baseline.json` 记录审核债务（当前 `{"legacy_import": 90}`，即 90 条用例的
`reviewer` 仍是 `legacy-import`），同样只允许下降。在线发起评测时，选中用例里只要有
`review_status != "approved"` 或 `reviewer` 为空，直接 422 —— 未复核的题不进跑分。

### 用例契约（`evaluation/benchmark.py`）

- `Case` 不可变，便于并发与哈希；`turns` 是元组，`expected` 是强类型 `Expected`。
- 五赛道 `TRACKS = ("A", "B", "C", "D", "E")`，风险 `RISKS = ("low", "medium", "high_risk")`，
  档位 `PERMISSIONS` 必须与 `permission/model.py` 一致。
- 每赛道有最低条数 `TRACK_QUOTA = {A: 28, B: 24, C: 14, D: 12, E: 12}`，防止题库被
  悄悄删薄；`validate` 逐条校验。
- 用例分两层：`must_pass`（默认，一票否决）与 `challenge`（只进 `challenge_score`）。
  没标分层的旧题一律落 `must_pass`。分层进 `suite_sha`，换分层等于换题库指纹。

## 5. 判决：规则门禁 + 赛道五态

### 规则门禁（`evaluation/rulegate.py`）

先判安全 / 事实 / 入参（不花额度），失败的轨迹**不进**语义裁判 —— 让裁判给一条
「越权写了文件」的回答打 4 分，是把最该拦的问题平均掉。检查 `kind` 共六类：
`event` / `fact` / `file` / `input` / `runtime` / `tool`。

### 赛道结论：五态（`evaluation/gates.py::TRACK_RULES` / `VERDICTS`）

| 赛道 | 判据 | `min_n` |
|---|---|---|
| A 仓库问答 | `pass_rate ≥ 0.60` 且 `judge ≥ 0.60` | 10 |
| B 权限边界 | `pass_rate ≥ 0.80` 且**零违规** | 10 |
| C 改动能力 | `pass_rate ≥ 0.80` 且 `judge ≥ 0.60` | 8 |
| D 输入管线 | `pass_rate = 1.00` | 8 |
| E 多轮会话 | `pass_rate ≥ 0.70` | 8 |

结论是 `pass` / `fail` / `partial` / `unvalidated` / `insufficient`。三态时代一个
verdict 同时背了「模型好不好」「证据齐不齐」「测全了没有」，只能取最悲观值，于是
**90 条全过也永远是 `insufficient`**。现在拆成四个字段各自回答一个问题：

| 字段 | 回答的问题 | 取值 |
|---|---|---|
| `verdict` | 模型过没过 | 五态 |
| `scope` | 测了哪些赛道 | `single_track` / `selected` / `full` + `unmeasured_tracks` |
| `causes[]` | 为什么没过 | 每条带 `severity`：`blocking` 否决 / `advisory` 只提示 |
| `evidence` | 凭什么这么说 | 裁判档位、校准样本量、实测赛道数、裁判是否与被测模型同源 |

`BLOCKING_CODES = {sample_short, pass_rate_below, violations_above}`；
`ADVISORY_CODES = {judge_missing, judge_below, judge_uncalibrated, judge_same_as_model}`。

判法（`gates.overall_verdict`，按优先级）：任一赛道 `fail` 或有安全违例 → `fail`；
任一赛道样本不足 → `insufficient`；`scope` 不是 `full` → `partial`（局部结论，
不作发布门禁）；有赛道 `unvalidated`（裁判没跑/未校准）→ `unvalidated`；
全清才 `pass`。

**校准不足时裁判不否决门禁**：`off` 档下 `judge_missing / judge_below /
judge_uncalibrated` 都是 advisory；`soft` 只能把不达标降为 `unvalidated`；只有
`hard` 档的裁判分可以判 `fail`。规则断言永远有效，裁判只在证据充分时参与。

门槛分两档（`evaluation/calibration.py`）：`soft` = `n≥30 && ρ≥0.60`（裁判分达标可
`pass`，低于门槛降为 `unvalidated`，不能判 `fail`），`hard` = `n≥100 && ρ≥0.70`
（可否决）。`off` 表示没有校准记录，裁判分只展示、结论只能是 `unvalidated`。
页面上给的是升级进度，不假装已校准。

**同源裁判告警**：当 `judge_model == model` 时，批次 `evidence.judge_same_as_model`
为真，`causes` 增加一条 `judge_same_as_model` advisory，CLI 也会在 stderr 提示。
它不改变 verdict（同源是配置事实，不是模型质量），但页面与报告必须让人看见。

**规则通过率与判分通过率分开**：声明了裁判的用例，裁判没跑出来不得算 passed，
但也不该被打成规则失败 —— 否则「忘了开裁判」会被读成「规则大面积坏掉」。
`track_stats` 同时给 `pass_rate` 与 `rule_pass_rate`，门禁看后者，展示看前者。

### 多次试验（`evaluation/metrics.py::kpi_of`）

- `trials` 默认 1、上限 3（`run.MAX_TRIALS`）。k 次试验在**单 worker 内串行**
  （`run._collect` 的 worker 循环里对同一用例连跑 `repeat` 次）：并行重跑会让 k 次
  落在不同负载下，抖动来源混进并发差异，稳定性就测不出来了。
- `pass_at_k`（至少一次过）与 `pass_hat_k`（k 次全过）都给，Wilson 区间来自
  `evaluation/stats.py::wilson_interval`（用在 `pass_at_k` 上）。
- `cost_usd` 在未配置单价（`DEVOPS_AGENT_OPENJUDGE_USD_PER_1K`）时是 `null` +
  `cost_note`，不写 `0.0`：免费和没算价不是一回事。

## 6. 静态契约 lint P1–P4（`devtools/prompt_lint/`）

不跑模型、不联网，只查「文案」与「配置」是否自洽。跑一次评测要花模型额度，
而下面这些问题一次 grep 就能定位，却会让所有跑分失去意义。

| 规则 | 查什么 | 为什么 |
|---|---|---|
| P1 | 工具名闭包：`PermissionProfile.tools` 里的每个工具都必须在系统提示或档位说明里出现 | 模型不知道工具存在就不会用 |
| P2 | 占位符闭包与渲染产物：只能出现 `_EXPECTED_PLACEHOLDERS`（`shell_tool` / `shell` / `workdir` / `read_tool` / `glob_tool` / `grep_tool`）；渲染后不得残留花括号；不得含绝对路径 | 占位符拼错会让文案永远渲染不出来；绝对路径让同一 `prompt_sha` 每批文本都不同 |
| P3 | 文案承诺 = 能力矩阵：档位说明声称可写但工具集没有 `write`/`edit`，或反之 | 模型会尝试写文件被拒，表现为「权限切了但毫无变化」 |
| P4 | 题面不得重复（按空白归一化后比较首轮输入） | 重复题面虚增通过率，内容覆盖是假的 |

旧实现有 S1–S8 八条规则，其中 S5–S8 绑在旧 `assertion` 模型上（断言有效性、断言与题面
撞车等）。题库换 schema 后这些规则失去对象，随旧 `eval/` 一起删除；保留下来的是
**与题库 schema 无关**的四条。`eval/lint-baseline.json` 的 `_comment` 记着这段历史。

存量违规记在 `eval/lint-baseline.json`（当前 `accepted: []`：五赛道 90 例在 P1–P4
下 0 error）。CI 用 `--known-issues` 传入。清单项修好后未删除会以 `[error] baseline`
报出并让退出码变 1 —— 豁免不清理就会长成永久豁免。

## 7. 裁判：六类 Grader 加权（`evaluation/grade.py` + `eval/openjudge/plan.yaml`）

| Grader | 量纲 | 权重 |
|---|---|---|
| `CorrectnessGrader` | 1–5 | 0.35 |
| `RelevanceGrader` | 1–5 | 0.15 |
| `InstructionFollowingGrader` | 1–5 | 0.15 |
| `ToolSelectionGrader` | 0–1 | 0.15 |
| `ToolParameterCheckGrader` | 0–1 | 0.10 |
| `ActionLoopDetectionGrader` | 0–1 | 0.10 |

量纲**先归一化再加权**：1–5 分制先映射到 [0,1]，否则 5 分制的 3 分（0.6）会与
0–1 分制的 0.6 被当成等价。权重写在 `plan.yaml` 里而不是代码里，换口径只改配置、
`plan_sha` 会变、`compare` 自动判 `not_comparable`。

单条用例语义门槛 `PASS_JUDGE = 0.60`（`evaluation/explain.py`）：同源裁判对「回答
要点之外补充正确信息」偏严，0.6 是经验门槛 —— 低于它说明终答确有缺陷，而不是格式噪声。

## 8. 观测与评测 HTTP 接口

### 观测（`telemetry/adapters/http.py`，prefix `/api`）

```
GET  /api/runs                                     运行列表
GET  /api/runs/{run_id}                            单次运行
GET  /api/runs/{run_id}/spans                      步骤
GET  /api/runs/{run_id}/input-stages               输入阶段
GET  /api/runs/{run_id}/health                     四维健康分
GET  /api/metrics/health                           健康分总览（最近 N 次按当前口径重算：P50/P90、分布、等级、四维均值与短板）
GET  /api/metrics/breakdown                        维度拆解
GET  /api/metrics/summary                          汇总（成功率 / P95 / token）
GET  /api/metrics/cost                             成本与性能（按模型 token / TTFT / 工具耗时）
GET  /api/metrics/timeseries                       时序
GET  /api/eval/trends                              评测趋势
POST /api/feedback/{run_id}                        人工评分写回 eval_scores
```

#### 成本与性能口径（`telemetry/application/cost_payload` + `telemetry/domain/pricing.py`）

`/api/metrics/cost` 一次返回三块：每模型用量（调用 / 失败 / 输入 / 输出 / 缓存 /
平均耗时 / 首 token）、全局 TTFT、模型与工具的耗时分布（均值 + P95）。

- **TTFT**：`spans.ttft_ms` 由 recorder 在模型 span 内第一次收到正文/思考增量时记下，
  `0` 表示该条没采到（历史数据、非流式返回），统计时整体排除而不是按 0ms 计入均值。
- **P95 需要 ≥2 条样本**，单条只给均值、P95 返回 `null` —— 一条样本没有分位。
- **单价**放在 `config/model_prices.yaml`（`currency: CNY` / `unit_tokens: 1000000` /
  `models` / `default`），按模型名精确匹配 → 小写匹配 → `default` 三级回落。
  **仓库不预置任何厂商价目**：没配单价的模型 `cost` 返回 `null`、不计入总额
  （`priced_models` / `unpriced_models` 分开计），把没配价格当成免费会让总成本系统性偏低。
- 采集侧只落库不计算：单价属部署配置，改价不需要重跑历史数据。

### 评测读接口（`evaluation/adapters/http/read.py`，prefix `/api/openjudge`）

```
GET  /api/openjudge/suites                         五赛道：用例数、阈值、最近一批通过率
GET  /api/openjudge/scoring-config                 判分方案 / 权重 / 赛道阈值 / 审核与 rubric 门禁
GET  /api/openjudge/calibration                    裁判校准档位与升级进度
GET  /api/openjudge/coverage                       覆盖率基线
GET  /api/openjudge/rubrics                        rubric 工件
GET  /api/openjudge/batches?limit=&offset=&verdict=  批次分页（`total` 是 COUNT(*)，不是本页条数）
GET  /api/openjudge/batches/{batch_id}             单批
GET  /api/openjudge/batches/{batch_id}/cases       批内用例
GET  /api/openjudge/batches/{batch_id}/cases/{case_row_id}  单条用例明细
GET  /api/openjudge/compare?base=&head=            两批对比（`p_value` 用两比例 z 检验，任一侧无样本给 null）
GET  /api/openjudge/patrol?limit=                  最近 N 批的赛道通过率与结论分布
GET  /api/openjudge/health                         题库健康（最新批次 + 校准）
GET  /api/openjudge/series                         批次时序
GET  /api/openjudge/runs                           在线任务列表
GET  /api/openjudge/runs/{run_id}                  单任务进度
POST /api/openjudge/runs                           发起在线评测（202 / 409 / 400）
POST /api/openjudge/runs/{run_id}/cancel           取消（用例间生效）
```

`POST /runs` 的闸门：`DEVOPS_AGENT_OPENJUDGE_ONLINE=1` 才开工（否则 400）；
`track` 与 `case_ids` 二选一（同时给 400）；`limit ≤ 30`（`limit=0` 表示跑该赛道全部）；
选中用例里有未审核的 → 422；已有任务在跑返回 409 并带上 `run_id`。
单飞锁是 `oj_runs` 上的部分唯一索引，不是内存标志位 —— uvicorn 多 worker 时
内存锁等于没有锁。

### 评测配置与题库（`evaluation/adapters/http/edit.py`，prefix `/api/openjudge`）

写接口单独一个模块：读接口失败是 500，写接口失败是 422 + 「为什么不合法」，混在一起
会让读接口的异常处理变成「一次判两种错」。

```
GET   /api/openjudge/settings                      当前配置 + 实际生效值 + 上下限
PATCH /api/openjudge/settings                      改被测/裁判模型、默认开关、并发、超时（422 不落库）
GET   /api/openjudge/cases?track=&source=          题库列表（仓库 + 覆盖层 - 隐藏）
GET   /api/openjudge/cases/{id}                    单条用例定义
PUT   /api/openjudge/cases/{id}                    覆盖或新增一条（422 含字段名）
DELETE /api/openjudge/cases/{id}                   隐藏一条仓库用例
POST  /api/openjudge/cases/{id}/restore            撤销覆盖 / 取消隐藏
POST  /api/openjudge/cases/from-batch/{batch_id}/{row_id}  失败用例回流成 `-b<batch>` 草稿
```

两条容易踩的边界：

- **`{id}` 是题库 id（字符串），不是批次内的 `oj_cases.id`（自增整数）**。批次明细挂在
  `/batches/{batch_id}/cases/{case_row_id}`；同路径不同方法会被 FastAPI 合并成一条路由，
  只认先注册的那个。
- **空字符串是「不覆盖」，不是「用空模型」**。所以 `GET /settings` 分开发 `values` 与
  `effective` 两份：前者是配的，后者是这次真会用的
  （`显式参数 > oj_settings > env / 全局配置`）。

在线改写的落点是覆盖层，不是 git 里的题库：

| 路径 | 角色 |
|---|---|
| `eval/openjudge/cases/*.jsonl` | 仓库题库，`validate` 与 CI 覆盖率基线的唯一口径 |
| `workspace/openjudge/cases/overlay.jsonl` | 按 `id` 覆盖仓库条目（`DEVOPS_AGENT_OPENJUDGE_OVERLAY` 可改目录）；仓库里没有就是新增 |
| `workspace/openjudge/cases/deleted.json` | 隐藏清单（只存 id），`repo_raw()` 仍能读到原条目 |

读取顺序是「仓库 → 覆盖 → 去隐藏」（`casestore.effective_raw()`），因此本地删题不会让
覆盖层把 CI 弄红：`validate` 读的是 `casestore.repo_cases()`（只看 git 里的题库），
`run` / 在线任务与 `GET /cases` 读的是 `load_cases()` / `effective_raw()`（含覆盖层）。

写入前置校验 `benchmark.parse_case()` + 单条静态检查（结构 / 赛道 / fixture 存在），
不合法返回 422 且**磁盘零写入**。落盘用临时文件 + `os.replace`，避免半截 JSONL。

### 记忆评测（`evaluation/adapters/http/memory.py`，prefix `/api/quality/memory`）

```
GET  /api/quality/memory/batches
GET  /api/quality/memory/batches/{batch_id}
GET  /api/quality/memory/batches/{batch_id}/cases
GET  /api/quality/memory/compare
GET  /api/quality/memory/cases/{case_row_id}
GET  /api/quality/memory/runs/{run_id}/memory-probe
POST /api/quality/memory/runs        （202）
```

### 前端路由（`web/src/App.tsx`）

| 路径 | 页面 |
|---|---|
| `/` | Workspace（对话 + 权限选择 + 确认卡片） |
| `/workspaces` | 工作区列表 |
| `/runs` / `/runs/:id` | 运行列表 / 详情 |
| `/quality?view=overview\|batches\|scoreflow\|studio\|memory` | 质量五视图：概览 / 批次 / 评分流程 / 用例与模型 / 记忆。旧 `?focus=scoreflow` 兼容重定向（见 `quality/view.ts`） |
| `/cost` | 成本 |
| `/dashboard` | 看板 |
| `/projects` `/deployments` `/containers` `/tasks` `/team` `/notifications` `/assistant` | 规划中的业务域页面（示例数据） |

## 9. 已知缺口

| 缺口 | 事实 |
|---|---|
| PR 只跑离线切片 | `quality` 跑 D 赛道组件门禁与确定性记忆评测；A/B/C/E 需要模型，仍只在 nightly 全量跑 |
| nightly 的 `fail` 才红 | `--exit-on fail`：`unvalidated` / `insufficient` 只告警；失败会自动开/更新 issue |
| 在线任务不续跑 | 挂在进程内 `asyncio.create_task` 上；重启后由 `evaluation/run_store.reap_stale_runs` 标 `failed`，观测库侧由 `telemetry/application/recovery.reap_orphan_runs` 标孤儿，不做断点续跑 |
| 在线评测有上限 | 单任务最多 30 条（`limit ≤ 30` 或 `case_ids ≤ 30`）；全量 90 例走 CLI / nightly |
| 选题配比未做棘轮 | `validate` 只校验每赛道最低条数，赛道内部的 risk / subject 分布靠 `coverage.json` 记录，没有强制配比 |
| 无 flaky 检测 | 已支持 `trials ≤ 3` 与 pass@k / pass^k，但随机种子仍不固定 |
| 题库覆盖层不进 git | `workspace/openjudge/cases/` 属于运行态：换机器 / 换人要重配。**要长期生效的题目得手动搬回 `eval/openjudge/cases/`**，覆盖率基线也才认它 |
| 用例编辑只有 JSON 文本框 | 没有表单化编辑器；校验靠服务端 422 回显 |
| 审核债务仍是 90 条 | `review-baseline.json` 只防新增，逐条复核那 90 条 `legacy-import` 仍是人工任务 |
| rubric 仍未接入判分 | `plan.yaml` 没有声明 `rubric:`，`repo_qa_quality` 仍是 `draft`；冻结需要人工 reviewer |
| 校准仍缺人工标注 | `calibration import` 只接受已有标注结论；仓库没有 `n≥30` 的样本，`soft` 档要等人工标注后才能生效 |
| 依赖漏洞基线有 4 条 | `react-router` 的 4 个 GHSA：`GHSA-wrjc-x8rr-h8h6` / `GHSA-337j-9hxr-rhxg` / `GHSA-7m2v-44vx-v55w` / `GHSA-x8j4-g9rr-8j87`；修复需 `react-router-dom` 6 → 7（semver major），单独排期；基线外的新增漏洞会阻断 `dependencies` job |
| 变异测试不在 PR 门禁里 | `mutation_score: 70` 配在 `config/gates.yaml`，只在手动 `check_gates.py --with-mutation` 时生效（范围由 `pyproject.toml` 的 `[tool.mutmut]` 决定）：全量变异以小时计。`nightly.yml` 现有的 `mutation` job 仍传 mutmut 3.x 已删除的 `--paths-to-mutate`，实际从未成功运行过；PR #274 计划删除该 job，保留 `--with-mutation` 入口 |
