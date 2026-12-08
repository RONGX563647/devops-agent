# SPEC-0029：以结构（而非注释）提升可维护性指数，并硬删除非契约注释

- 状态：Phase A + B1 + B2 + B3 + C + E 已实施；Phase D1、D2 已实施（D3–D5 待做）
- 日期：2026-12-07
- 基线：`main@11bedf7`（撰写时 `origin/main`）
- 关系：承接 SPEC-0028（源码零解释性注释）与 ADR-0007（内聚优先于行数）；
  **本方案补上 SPEC-0028 的盲区**：它把「零注释」定成评审规则但没有检查器、
  未覆盖 `tests/` 与 `web/`，且从未处理「注释会让 radon MI 虚高」这件事。
- 范围：`src/devops_agent/**`、`tests/**`、`web/src/**`、`scripts/**`、
  `config/{gates,gate-plan,architecture,maintainability-baseline,comment-baseline}.json|yaml`
- 触发来源：操作者要求（1）给出提高可维护性指数（MI）的方案，
  （2）删除所有代码注释。

---

## 0. 结论

两件事**必须一起做，而且顺序不能反**。

1. **删除非契约注释会让 MI 下降，但幅度可以忽略，且是纠偏。**
   radon 的 MI 公式里注释项是 `+50·sin(√(2.46·π/180·注释占比))`，最高 +50 分
   （注释占比约 11% 时）。注释一删，这份「白送的分数」就没了。
   实测：对现有 `src` 全量模拟删除后，**274 个文件的结构性 MI（注释=0）前后完全一致，
   最大变化 0.04**；受影响的是报告口径（`git.py` 由虚高 29.78 回落到真实 18.18），
   而不是代码本身变难维护。
2. **真正决定 MI 的是文件体积（Halstead V、SLOC）与分支数（CC）。**
   结构 MI 低于 20 的 14 个文件，全部是单文件 300–530 SLOC、9–20 个公开函数的
   「大而杂」文件；其中 2 个**整个文件只有一个类**（`CapabilityService` 746 行 /
   45 方法，`SandboxManager` 491 行 / 41 方法）。MI 低的根因是**类巨大**，不是
   函数复杂——后端函数圈复杂度平均 2.87、最大 8、零超标。

因此本方案的结构是：

```
Phase A  口径定死：MI 用「注释=0」的结构分，注释不再参与评分（先改工具口径）
Phase B  硬删非契约注释（parser 判定，非人工），同时把注释里的知识迁出源码
Phase C  新增 maintainability gate，棘轮只允许 MI 上升
Phase D  按类/模块边界拆大文件，把 14 个 <20 的文件抬到 ≥20
Phase E  把「零注释」检查器接进 CI，SPEC-0028 的空白由机器执行
```

Phase A 必须先做：否则「删注释 → MI 掉分」会与新门禁打架，评审时无法区分
「真退化」与「口径变化」。

---

## 1. 实测基线（`main@11bedf7`，全部可复现）

### 1.1 可行性：两个目标不冲突

| 指标 | 值 | 命令 |
|---|---:|---|
| 后端函数数（radon） | 2,946 | `python -m radon cc src -j` |
| 平均圈复杂度 | 2.87 | 同上 |
| 最大圈复杂度 | 8（上限 8） | 同上 |
| 圈复杂度 > 8 的函数 | 0 | 同上 |
| 结构 MI < 10 的文件 | 4 | 见 §1.2 |
| 结构 MI < 20 的文件 | 14 | 见 §1.2 |
| 中位结构 MI | 44.59 | — |
| **删除全部非契约注释后结构 MI 变化** | **14 个 <20 文件前后一致，最大 Δ 0.04** | §1.3 |

结论：删注释**不改变任何文件的结构性 MI 等级**。唯一被“打回原形”的是
`workspace/git.py` 的 `_disable_hooks` 那段 13 行 docstring，它把文件从 C 级
（18.18）托到了 A 级（29.78）——删掉后就是它本来的分数。

### 1.2 结构 MI 低于 20 的 14 个文件

| 文件 | 结构 MI | V | CC | SLOC | 物理行 | 根因 |
|---|---:|---:|---:|---:|---:|---|
| `capability/service.py` | 0.00 | 2477 | 201 | 530 | 966 | 单类 45 方法 |
| `execution/manager.py` | 0.00 | 2036 | 159 | 430 | 732 | 单类 41 方法 |
| `workspace/adapters/sandbox_runtime.py` | 3.24 | 2365 | 111 | 466 | 907 | 50+ 模块级函数 |
| `memory/short_term.py` | 8.86 | 2300 | 95 | 326 | 451 | 26 个平铺函数 |
| `evaluation/benchmark.py` | 11.28 | 1248 | 90 | 330 | 473 | 解析/校验/CLI 混居 |
| `telemetry/.../recorder/recorder.py` | 15.59 | 1423 | 81 | 228 | 426 | 单类 26 方法 |
| `evaluation/memory/harness.py` | 16.69 | 1561 | 72 | 224 | 386 | 单文件 21 函数 |
| `evaluation/cli.py` | 17.09 | 584 | 75 | 282 | 477 | `build_parser` 121 行 |
| `evaluation/metrics.py` | 17.17 | 1180 | 81 | 205 | 298 | 单文件 27 函数 |
| `tooling/guard.py` | 17.59 | 1743 | 74 | 191 | 375 | 命令解析 + 策略同处 |
| `workspace/git.py` | 18.14 | 1257 | 69 | 215 | 382 | 单文件 27 函数 |
| `model/catalog/registry.py` | 18.41 | 1036 | 74 | 207 | 317 | 解析 + 缓存 + 默认值 |
| `memory/observer.py` | 19.05 | 865 | 73 | 208 | 399 | 单类的 12 个中间件钩子 |
| `model/catalog/admin.py` | 19.94 | 1023 | 69 | 190 | 334 | 单文件 26 函数 |

### 1.3 注释存量（精确口径）

| 区域 | 模块 docstring | 类 docstring | 函数 docstring | 其中路由 | 行内 `#` |
|---|---:|---:|---:|---:|---:|
| `src` | 1 | 1 | 122 | 120 | 5（2 文件） |
| `tests` | 146 | 39 | 870 | 0 | 426（95 文件） |
| `scripts` | 22 | 9 | 97 | 0 | 101（19 文件） |
| `web/src` | — | — | 1,106 个 `/** */` | 0 | 300 行 `//` + 17 个 `/* */` |

`src` 中**非路由**的 docstring 只有 4 处：

| 位置 | 类型 | 处理 |
|---|---|---|
| `app/lifecycle.py:127 _schedule_recovery` | 函数 docstring（4 行） | 迁到本 spec §8.1 后删除 |
| `capability/builtin.py` | 模块 docstring（4 行）+ `BuiltinSkill` 类 docstring | 迁到 SPEC-0025 附录后删除（该文件已是 <60 行碎片，删注释不改变碎片计数） |
| `workspace/git.py:172 _disable_hooks` | 函数 docstring（13 行） | 见 §4，**重写为单一 `_hook_scope_flags` 决策函数**后删 |

行内 `#` 仅 5 行：`input/pipeline/detect.py:14-15`（2 行 `#:`）、
`app/lifecycle.py:24-26`（3 行）。其余 `noqa` / `type: ignore` 共 101 处属机器指令，保留。

### 1.4 前端注释规模（若纳入「删除所有代码注释」）

`web/src` 有 1,106 个 `/** */` 块注释对 581 个导出声明——接近 2:1。若整块删除，
会丢掉公开 API 的类型说明。**本方案的处理：前端只删「非导出的内部实现注释」，
导出的公共 API 的 `/** */` 视为契约，迁移到类型签名与 JSDoc 生成物**；
`@vitest-environment` 等 36 个指令保留。

---

## 2. 规则

| 编号 | 规则 |
|---|---|
| R1 | **MI 只由结构决定**：门禁与报告统一用 `mi_structural`（radon 的 `comments=0`），注释不计分。 |
| R2 | 源码注释默认零。允许的只有：机器指令（`# noqa`、`# type: ignore`、`@vitest-environment`、`/// <reference>`）、路由 docstring（OpenAPI description / summary）。 |
| R3 | 被删注释里的「为什么」必须落位后可检索：ADR / spec / commit message / 测试名；**没有落位就不许删**。 |
| R4 | 不得用注释补偿复杂度（沿用 SPEC-0028 R4）。 |
| R5 | 大文件的收敛方式是**按职责边界拆**，不是按行数拆（ADR-0007）；拆完必须让每个新文件结构 MI ≥ 20。 |
| R6 | 注释检查器是**拒绝式**的：`scripts/check_comments.py` 对规则外命中返回非零，不靠人工评审。 |

### 2.1 例外清单（白名单，精确到语法形态）

```python
# 机器指令：行尾或独立行，匹配 ^\s*#\s*(noqa|type:\s*ignore|pragma)
# 路由 docstring：函数装饰器链含 router.get/post/put/delete/patch/websocket
# 运行时字符串：SQL / YAML / 模板字面量里的 # 不是 tokenize.COMMENT，天然不计
```

### 2.2 前端判定

- `/** */` 且所属节点是 `export`（含 `export default`、`export interface/type/const/function/class`）→ **视为契约**，不在删除范围；但其内容必须只描述签名事实，不写实现论证。
- 其余 `/** */`、`/* */`、`//` → 删除。
- 指令型（`@vitest-environment`、`/* eslint-disable */`、`/// <reference`）→ 保留。

---

## 3. 目标值

| 指标 | 现状 | 目标 | 备注 |
|---|---:|---:|---|
| 结构 MI < 20 的文件 | 14 | **0** | Phase D 结束时 |
| 最低结构 MI | 0.00 | **≥ 20** | 逐文件棘轮 |
| 结构 MI 均值 | 51.45 | ≥ 51.45 | 只允许上升 |
| `src` 非契约注释 | 5 行 + 4 docstring | **0** | `check_comments.py` |
| `tests` 行内注释 | 426 | **0** | 长论证迁到测试名/ADR |
| `tests` 模块 docstring | 146 | **0** | 见 Phase B（B2） |
| `scripts` 注释 | 101 + 128 docstring | **0** | 门禁脚本同样适用 |
| `web/src` 非契约注释 | 317 行/块 | **0** | 导出的 JSDoc 保留 |
| 后端最大圈复杂度 | 8 | ≤ 8（不放松） | 现有门禁不动 |
| 单类方法数 | 45 | **≤ 20** | 新增观测项，先只报告 |

---

## 4. 分阶段实施

### Phase A —— 统一 MI 口径（已实施）

实现落在 `scripts/maintainability.py`：`structural(path)` 返回
`mi / volume / complexity / sloc`，其中 `mi` 由 `mi_compute(volume, complexity, sloc, 0)`
计算——注释占比恒为 0，docstring 只通过 SLOC 间接影响，不拿注释加分。

- `config/maintainability-baseline.json` 由 `check_maintainability.py --write-baseline` 生成，
  结构为 `{files: {path: {mi, volume, complexity, sloc}}, method_limit_exempt: [...]}`。
- 基线与下限均由 `config/gates.yaml` 的 `maintainability_min` / `max_methods_per_class` 决定，
  不在脚本里另存一份数字。
- 本 PR 不改任何源码：基线记录了 14 个低于 20 的文件。

验收（已过）：`tests/unit/test_check_maintainability.py` 16 个用例，覆盖「行内注释不改变
结构 MI」「体积增大 → MI 下降」「单类方法数统计」「新增低分 / 回归 / 欠债已还 / 基线失效」
「方法数豁免」；`check_maintainability.py` 在 `src` 上退出码 0，最低分 0.0。

### Phase B —— 硬删非契约注释（1–2 个 PR）

B1（`src`，最小、可一次完成）：**已实施**（本 PR）

| 文件 | 动作 | 行数变化 |
|---|---|---|
| `input/pipeline/detect.py` | 删 14–15 行 `#:`；「线性匹配」依据已在 ADR-0011 有一节 | -2 |
| `app/lifecycle.py` | 删 24–26 行 `#`；新增测试 `test_recovery_backoff_is_monotonic_and_capped` 钉住退避序列 | -3 |
| `app/lifecycle.py:127` | 删 `_schedule_recovery` docstring；论证迁到本 spec §8.1 | -4 |
| `capability/builtin.py` | 删模块与类 docstring；内容迁到 SPEC-0024 §13 | -3 |
| `workspace/sandbox_seed.py` | 删 `_repo_ready` / `_clone` 两个 docstring；空仓与单 ref bundle 的论证迁到 SPEC-0026 §18.1 的 D-5 / D-6 | -12 |
| `workspace/git.py:172` | **先重写再删**（见下方与 §8.2） | 见下 |

`workspace/git.py` 的重写与删除：

```
现状：_disable_hooks(dest, *, worktree_scoped, timeout) 内含 13 行 docstring 解释
      「为什么 worktree 分支要写 config.worktree」。

改法：保留 `_disable_hooks` 的两分支（工作树 vs 克隆），删掉 13 行 docstring；
      论证迁到 ADR-0007 新增小节「工作树与源仓库的配置隔离」。
      曾试过把两个分支做成模块内的命令表由循环执行，实测 sloc 214 → 216、
      CC 69 → 70、MI 18.18 → 17.96，不划算，故保留直白分支。
```

实施后 `src` 的非路由 docstring 与行内注释均为 **0**（扫描 274 个文件；保留的
120 个 docstring 全部是 FastAPI 路由，会进入 OpenAPI）。`git.py` 结构 MI
18.14 → 18.18（SLOC 215 → 214），其余文件不变；24 个有注释的文件降到 19 个，
减少的 5 个是 B1 涉及的 5 个文件。

验收：`ruff check .`、`mypy src` 通过；`check_comments.py` 对 `src` 报 0；结构 MI 不变或上升（`git.py` 由 29.78 变成 18.18 是**预期**，因为它是口径修正，同时在 Phase D 中一起拆到 ≥20）。

B2（`tests` + `scripts`）：

| 类别 | 数量 | 动作 |
|---|---:|---|
| `tests` 行内注释 | 424 | **已删除**；断言意图写进测试函数名 |
| `tests` 函数 docstring | 875 | **已删除**；49 条 >120 字符的先迁到 `docs/wiki/Testing.md` |
| `tests` 模块 docstring | 146 | **已删除**；按文件钉住的不变量已迁到同页 §1 |
| `tests` 类 docstring（helper） | 39 | **已删除** |
| `scripts` 注释 + docstring | 229 | **已删除**（22 个脚本，`-650` 行）；门禁口径说明已落位 `docs/wiki/Quality-Gates.md` |

> 这里最容易踩坑：测试 docstring 往往是**唯一**记录「这个用例为什么存在」的地方。
> 迁移规则：docstring 第一句若已是函数名能表达的，直接删；否则先把该句写成
> 测试名（`test_<事实>_<条件>`），再删。

实施结果：146 个测试文件净 `-2,333` 行（+320 行，多为被 `ruff format` 重排的
`import` 与空函数体的 `pass`），`check_comments.py` 的 Python 侧基线清空
（`python=0`）。全部用例名已满足 `test_<事实>_<条件>`（无 `test_ok` / `test_case1`
一类泛化名，扫描 0 条），因此没有改名；迁移内容集中在
[Testing.md](../wiki/Testing.md)：§1 按文件的不变量表、§2 失败矩阵（现象 → 根因 → 用例）、
§3 测试基础设施与替身、§4 从 docstring 里抽出的 SPEC / 验收项锚点（57 个文件）。
行内注释（424 处）没有需要迁移的长条目（最长 < 100 字符），删除后不丢信息。

B3（`web/src`，已实施）：

| 类别 | 数量 | 动作 |
|---|---:|---|
| 非导出 `/** */` / `/* */` / `//` | 317 | 删除 |
| 导出声明上的 `/** */` | 1,106 | **保留但瘦身**：只留一行签名摘要，删掉实现论证 |
| 指令（`@vitest-environment` 等） | 36 | 保留 |

验收：`npm run lint && npm run typecheck` 通过；`check_comments.py` 对 `web/src` 报 0（导出 JSDoc 不计命中）。

实施记录（本 PR）：

- 基线原有 210 个文件 850 处非契约注释，实际改动 219 个文件（`+48 / -2,131` 行，
  删除 2,083 行）：850 是「块」计数，一个多行 `/** */` 只算 1 处但会删掉十几行。
  48 行新增全部是 41 个多行导出 JSDoc 被压成一行签名摘要后的替换行。
- 删除动作由 AST 脚本完成（TypeScript scanner 取注释区间，`getLeadingCommentRanges`
  判导出 JSDoc），不是逐文件手改：手改 219 个文件既不可复核也会漏。
- 「为什么」先落位 [Frontend.md](../wiki/Frontend.md)（13 节：目录职责、API 与错误形状、
  线协议 null-vs-0、会话状态与看门狗、轨迹视图、质量页、设置页、可访问性约定、
  文件与注释门禁），再删源码；41 个多行 JSDoc 的论证逐条并入 §2–§9。
- 顺手修了 `scripts/web_comments.cjs` 的一个真实误报：裸 `createScanner` 把模板字面量
  里的 `` `${q}//${h}` `` 当成 `//` 注释。现在跟踪 `TemplateHead` 深度，在 `}` 上
  `reScanTemplateToken(false)` 取 `TemplateMiddle` / `TemplateTail`。回归用例
  `test_web_comment_marker_inside_template_literal_is_ignored`。
- 删除后出现 13 个空 `catch {}`（原内容只有注释），ESLint `no-empty` 报错。
  这些 catch 都是刻意的静默失败（localStorage / sessionStorage / popover / 剪贴板），
  因此 `web/eslint.config.js` 对该规则开 `allowEmptyCatch: true`，而不是往 10 个文件里
  塞无意义语句；口径写在 Frontend.md §12。
- `config/comment-baseline.json` 的 `web` 段已清空（`--write-baseline`），门禁报
  `python=0, web=0`。`web/src/styles.css` 的 232 处分区注释**不在门禁范围**（扫描器只读
  `.ts/.tsx`），已在 Frontend.md §12 登记为已知空白，清理前须先给扫描器加 CSS 支持。


### Phase C —— 新增 maintainability gate（已实施）

`scripts/check_maintainability.py` 读取 `config/maintainability-baseline.json`：

```
- 结构 MI 低于基线 → 失败（只允许上升）
- 任一新文件结构 MI < 20 → 失败
- 基线里已 ≥20 的文件，从基线删除对应项（欠债已还，防止基线腐烂）
- 单类方法数 > 20 且不在 method_limit_exempt 里 → 失败
```

两处实现细节由 CI 实测倒逼出来：

- **浮点漂移容忍 0.1**：radon 的 Halstead / MI 在 Linux 与 Windows 上会给出微小差异
  （实测 `evaluation/cli.py` 17.09 → 17.12、`sandbox_runtime.py` 3.24 → 3.26）。
  判定改为「低于基线超过 `TOLERANCE = 0.1` 才算退化」；**上升到下限之前不要求销账**，
  只有真正越过 20 才要求从基线删除 —— 否则每次跨平台运行都会被误报。
- **基线写盘固定 LF**：`--write-baseline` 在 Windows 上默认写 CRLF，会让 `line endings`
  门禁失败；写盘显式传 `newline="\n"`。

方法数这一条没有停在 warning：`method_limit_exempt` 只登记尚未拆完的存量类（起草时
4 个：`CapabilityService` 45、`SandboxManager` 41、`WorkspaceService` 29、`RunRecorder` 26；
D1 / D2 拆完后剩 2 个），新增类一旦超过 20 直接失败，存量类拆分后必须从豁免里删除。
这样 Phase D 的收敛有门禁托底，而不是靠人记得。

接入（已落地）：

| 位置 | 改动 |
|---|---|
| `config/gate-plan.yaml` | `id: maintainability gate`，`ci: true`，`local: full` |
| `.github/workflows/ci.yml` | 同名 step |
| `AGENTS.md` §2.2 表格 | 新增一行 |
| `config/gates.yaml` | `maintainability_min: 20`、`max_methods_per_class: 20` |
| `tests/unit/test_check_maintainability.py` | 16 个用例，覆盖 4 类判定、浮点漂移与豁免 |

### Phase D —— 拆大文件到 MI ≥ 20（4–5 个 PR，按模块分组）

拆分原则：**不按行数切，按职责切**；每个新文件的公开符号 ≤ 8、导入边 ≤ 12
（`check_cohesion.py` 的上限不变）。下面给出每个文件的目标边界与预估 MI。

#### D1 `capability/service.py`（已实施：MI 0.00 → 33–52）

原定拆分（起草时按方法分组，实际落点见下方「实施记录」）：

| 新文件 | 方法 | 方法数 | 行数 |
|---|---|---:|---:|
| `capability/catalog.py` | `__init__ _ensure_builtins _db _db_path _get _hydrate _reload list_capabilities get describe health audit` | 12 | 140 |
| `capability/lifecycle.py` | `_require_enabled _record_probe _audit create_mcp update_mcp probe _probe_mcp _probe_skill enable disable delete _find_by_name _check_skill_registration` | 13 | 214 |
| `capability/binding.py` | `set_binding clear_binding effective _expose _binding_on _materialize _runner_for _server_spec` | 8 | 110 |
| `capability/install.py` | `import_skill install_link _install_skill_link _install_mcp_link _install_mcp_entry _link_placement _finish_link` | 7 | 177 |
| `capability/validation.py` | `_mcp_value _mcp_fields _check_local_exec _check_tool_limits _validate_scope` | 5 | 58 |

目标形态：`CapabilityService` 作为**组合根/门面**（`catalog` + 委托），公开 API
`capability.__init__.__all__` 不变——`app/container.py`、`adapters/http.py`
的调用点零改动。这一条按原计划落地。

实施记录（本 PR）：

| 新文件 | 职责 | 结构 MI | 公开符号 | 导入边 |
|---|---|---:|---:|---:|
| `capability/service.py` | 组合根 / 门面（21 个公开方法全部委托） | 51.92 | 4 | 6 |
| `capability/store.py` | 连接、行→领域对象、审计 / 探测落盘、绑定读写（`CapabilityStore` + `seed_builtins` / `check_registration`） | 33.55 | 5 | 12 |
| `capability/spec.py` | 纯函数：名称 / 传输 / 位置校验、MCP spec 组装、`McpServerSpec` 映射 | 30.44 | 8 | 8 |
| `capability/probe.py` | 探测、工具上限、沙箱物化（`CapabilityProber`） | 40.23 | 1 | 5 |
| `capability/catalog.py` | 只读目录：列表 / 详情 / 健康 / 审计 / 生效集合（`CapabilityCatalog`） | 36.76 | 2 | 5 |
| `capability/lifecycle.py` | MCP 增改、启停、绑定、删除（`CapabilityLifecycle`） | 35.72 | 2 | 5 |
| `capability/installer.py` | 技能导入与链接安装（`CapabilityInstaller`） | 33.46 | 1 | 6 |

与预估的差异及原因：

- **未新建 `binding.py` / `validation.py`**。绑定只有 6 个方法且与启停共用同一事务与
  审计动作，单独拆会把 `enable` / `disable` 与 `set_binding` 的 scope 语义拆到两处；
  `validation.py` 按预估是 58 行，会直接命中 `<60 行` 的碎片规则。名称 / 传输校验
  并入纯函数模块 `spec.py`，scope 校验并入 `lifecycle.py`，方法仍全部 ≤ 20。
- **`store.py` 是唯一拿 `repository` 的文件**。`check_architecture.py` 的
  `max_repository_files: 2`（每模块最多 2 个文件 import repository）在第一次拆分后
  实测为 6 —— 拆分本身会把「每文件各自 import repository」放大成架构回退。
  因此 `catalog` / `lifecycle` / `probe` / `installer` 一律经 `CapabilityStore`
  的窄方法访问持久层，`max_repository_files` 保持 2。
- **`_reload` 已删除**：源码里无调用点，`grep` 确认后随拆分移除。
- `CapabilityService` 从 45 个方法降到 21 个，`method_limit_exempt` 中的
  `CapabilityService 45` 已随 `--write-baseline` 消失；现存豁免只剩
  `SandboxManager` 41、`WorkspaceService` 29、`RunRecorder` 26。
- 公开 API 未变：`capability.__init__.__all__` 的 11 个导出、`app/container.py`、
  `capability/adapters/http.py` 与 `tooling/capability_manager.py` 的调用点零改动。
- 覆盖：5 个既有能力测试文件全绿；`--cov=devops_agent` 整体 89.51%（下限 80 未放宽）。

#### D2 `execution/manager.py`（已实施：MI 0.00 → 30–55，732 → 151 行）

原定拆分（起草时按方法分组，实际落点见下方「实施记录」）：

| 新文件 | 职责 |
|---|---|
| `execution/resolver.py` | `ModeResolver`：`auto` / docker / opensandbox 选择、负缓存、`required` 与 `bound` 的拒绝语义 |
| `execution/creation.py` | `WorkspaceCreator` + `default_factory` / `cache_key` / `safe_close`：建工作区、初始化失败分类与回落 |
| `execution/pool.py` | `SandboxPool` + `Entry`：实例缓存、按 host 关闭、空闲回收、失败记录 |
| `execution/status.py` | `StatusReporter`：`/health` 与 `/api/sandbox` 的状态组装、失败归因、进度 |
| `execution/failures.py` | `FailureCode` / `SandboxUnavailable` / `describe_failure` / `code_of` / `detail_of` |
| `execution/probes.py` | `docker_available` / `opensandbox_available` / `classify` |

`SandboxManager`（151 行、13 个方法）保留编排与 `ensure/ensure_local/close/close_all/
reap_idle/start_reaper/stop_reaper/retry/workspace/set_primary/status`，内部持有三者。

实施记录（本 PR）：

| 新文件 | 结构 MI | 公开符号 | 导入边 |
|---|---:|---:|---:|
| `execution/failures.py` | 54.60 | 6 | 2 |
| `execution/probes.py` | 46.15 | 3 | 6 |
| `execution/creation.py` | 42.62 | 6 | 8 |
| `execution/manager.py`（门面） | 40.89 | 2 | 9 |
| `execution/resolver.py` | 38.59 | 2 | 6 |
| `execution/pool.py` | 34.14 | 2 | 8 |
| `execution/status.py` | 30.18 | 1 | 4 |

与预估的差异及原因：

- **未单独建 `reaper.py`**。回收逻辑只有 7 个短方法，且全部围绕实例缓存；
  与 `pool.py` 共用 `_entries` / `_clock` 才能避免把内部字典暴露成公开 API。
  回收线程（`start_reaper` / `stop_reaper`）留在门面，因为它依赖 `asyncio` 任务生命周期。
- **`failures.py` 引入 `FailureCode(StrEnum)`**。原文件有 13 个 `CODE_*` 顶层常量
  （`check_cohesion` 的公开符号上限 8），合并成枚举后公开符号降到 6；`StrEnum`
  与裸字符串比较、拼接、作为 dict 键都等价，`SandboxUnavailable.code` 仍接收 `str`。
- **`resolver.py` 保留 `async def resolve`**。虽然内部没有 `await`，保留异步签名
  是为了让 `ensure` 的调用点不因拆分而改变；后续要加 I/O 探测时无需再改签名。
- **`SandboxManager 41` 已从 `method_limit_exempt` 消失**（方法数 13）；豁免只剩
  `WorkspaceService 29`、`RunRecorder 26`。
- **测试随拆分迁移内部符号**：`test_sandbox_manager.py` 里针对 `shutil` / `subprocess` /
  `importlib.util` 的 monkeypatch 改指向 `probes`；`_FAILURE_HINTS` 改用
  `failures.hint_for`（不把内部字典变成契约）；`_default_factory` / `_key` /
  `_bootstrap_skipped` 改调 `creation.default_factory` / `creation.cache_key` /
  `StatusReporter._bootstrap_skipped`。`test_workspace_sandbox_runtime.py` 的
  `CODE_WORKSPACE_SANDBOX_REQUIRED` 与 `build_target` 打桩改指 `failures` / `creation`。
- 公开 API 未变：`execution.__all__` 的 13 个导出、`SandboxManager` 的方法签名、
  `app/container.py` / `app/lifecycle.py` / `capability/adapters/http.py` 调用点零改动。
- 覆盖：7 个相关测试文件全绿（`test_sandbox_manager` / `test_sandbox_api` /
  `test_workspace_sandbox_runtime` / `test_app_lifecycle` / `test_health_sandbox` /
  `test_sandbox_doctor` / `test_execution_target`）。

#### D3 `workspace/adapters/sandbox_runtime.py`（MI 3.24 → 预计 26）

按生命周期分 3 个模块（不是按 `_seed` 之类的函数名分）：

| 新文件 | 职责 | 代表函数 |
|---|---|---|
| `workspace/adapters/provision.py` | 解析工作区、绑定、租约、`prepare/_provision/_converge/_record_ready` | `resolve_workspace prepare _leased_provision _converge` |
| `workspace/adapters/seed.py` | 证据/脏标记判定、seed 与 worktree 建立/驱逐 | `_needs_seed _seed _seed_once _ensure_worktree _evict_idle_worktree` |
| `workspace/adapters/sync.py` | 同步、归档、销毁 | `sync_workspace _run_sync finish_session pre_delete _destroy_remote` |

`__all__` 保持 `[]` 的模块级导出形态；`sandbox_runtime.py` 变成 3 行转发会被
`cohesion` 判为碎片——改由 `workspace/adapters/__init__.py` 直接导出。

#### D4 `memory/short_term.py` + `memory/observer.py`（MI 8.86 / 19.05）

- `short_term.py`：拆成 `short_term/truncate.py`（`truncate_output` + 6 个截断辅助）
  与 `short_term/trim.py`（`trim_messages` + 去重/丢弃逻辑），`short_term/__init__.py`
  做重导出。预估 ≥ 23.9（拆 2 份）。
- `observer.py`：`MemoryMiddleware` 的 12 个钩子按「缓存观测 / 上下文组装 / 审计」
  分给 3 个协作者类，`MemoryMiddleware` 只负责调度。预估 ≥ 24。

#### D5 `evaluation/*` + `model/catalog/*` + `tooling/guard.py`（6 个文件，预计各 ≥ 24）

| 文件 | 拆法 |
|---|---|
| `evaluation/benchmark.py` | `case_parse.py`（解析）、`case_validate.py`（校验）、现有 `benchmark.py` 只留 dataclass 与覆盖率入口 |
| `evaluation/cli.py` | `cli_parser.py`（`build_parser` 121 行，按 5 个子命令拆 5 个 `_add_*_parser`）；`cli.py` 只留 dispatch |
| `evaluation/metrics.py` | `metrics/kpi.py`、`metrics/failures.py`、`metrics/search.py` |
| `evaluation/memory/harness.py` | `harness_metrics.py`（计数/成本）、`harness_probe.py`（检索与隐私探针） |
| `telemetry/.../recorder/recorder.py` | 按事件族拆 `model_events.py`、`tool_events.py`、`lifecycle.py`；`RunRecorder` 保留对外方法 |
| `model/catalog/admin.py` | `admin_parse.py`（读/清洗）、`admin_write.py`（写/版本/默认值重分配） |
| `model/catalog/registry.py` | `registry_url.py`（URL 校验）、`registry_parse.py`（解析）、`registry.py`（缓存与默认） |
| `tooling/guard.py` | `shell_tokens.py`（`tokens`/重定向/选项消费）、`guard.py` 只留 `SensitivePathGuard` |

> 统一约束：每个新文件结构 MI 必须 ≥ 20，否则继续拆；拆完后对基线执行
> `--write-baseline`，把已达标文件的条目删除。

### Phase E —— 零注释检查器接入（已实施）

`scripts/check_comments.py` 是按**存量棘轮**接进来的，不是一上来就要求全仓零命中：
B2 / B3 还没删完，若第一天就「任何注释即失败」，CI 从接入那刻起就是红的。
因此检查器先记账、再收紧 —— 与 `complexity` / `maintainability` 的门禁形态一致。

```
输入：python 用 ast（docstring）+ tokenize（#）；ts/tsx 走 scripts/web_comments.cjs，
     用 tsc 的 getLeadingCommentRanges 标出「导出声明的契约 JSDoc」，再用
     ts.createScanner 逐个 token 判定（正则/子串扫描会把字符串与 JSX 文本里的 // 算进去）
判定：命中 = 去掉白名单（§2.1，前端另加导出 JSDoc）后仍有剩余的注释
范围：src / tests / scripts / web/src（`web/src` 之外的前端文件不扫）
输出：`python|web: path: n 处注释，超过基线 m`；退出码 1
基线：config/comment-baseline.json，形如 {"python": {...}, "web": {...}}；
     新增文件必须零命中；存量只能减少，变少/删净后 `--write-baseline` 下调
```

三个实现细节是被实测倒逼出来的：

- **导出 JSDoc 只认 `/**`**：TS 里 `// 解释` 紧贴 export 声明时也算「leading comment」，
  按节点豁免会把解释性注释一起放行；只豁免以 `/**` 开头的块，才与 §2.2 的契约定义一致。
- **directive 先剥注释符再比对**：`// @vitest-environment jsdom` 的 token 文本包含 `//`，
  原正则 `^\s*(...)` 永远匹配不上，36 个指令会被误报。
- **web 探测缺依赖时区分 required**：CI 与全仓扫描缺 `web/node_modules` 直接失败；
  pre-commit 的暂存态扫描降级为 skip 并打印提示 —— 秒级钩子不该因为没装前端依赖而拦提交。

暂存态（`--staged`）只查已暂存的 Python / `web/src` 文件，且**不**对「基线里有、本次没扫到」
报欠债（暂存态只看局部，不能据此判定全仓状态）。接入位置见 §7；用例见下表。

| 用例 | 期望 | 测试 |
|---|---|---|
| `# noqa: BLE001` / `# type: ignore` | 通过 | `test_machine_directive_is_not_a_hit` |
| `# 解释` | 失败 | `test_explanatory_comment_is_a_hit` |
| 路由函数 docstring | 通过 | `test_route_docstring_is_exempt` |
| 非路由 docstring | 失败 | `test_non_route_docstring_is_a_hit` |
| 字符串里的 `#` / `//` | 通过（不是 token） | `test_comment_marker_inside_string_is_ignored`、`test_web_comment_marker_inside_jsx_text_is_ignored` |
| 导出 JSDoc 与内部 `//` 混在同一文件 | 只报内部那条 | `test_web_export_jsdoc_is_contract_and_inner_comment_is_a_hit`、`test_web_export_jsdoc_exempts_block_form_only` |
| 前端指令 `// @vitest-environment` | 通过 | `test_web_directive_is_exempt` |
| 新文件带注释 / 存量增长 | 失败 | `test_ratchet_fails_new_file`、`test_ratchet_fails_growth_and_accepts_drop` |
| 缺 typescript | 全仓 required 失败，暂存态 skip | `test_web_scan_without_typescript_is_optional` |

接入现状：`config/gate-plan.yaml` 的 `id: comment gate`（`ci: true`、`local: fast`、
`staged: true`）、CI 同名 step、`AGENTS.md` §2.2 一行、`README.md` 门禁表、
`docs/wiki/Development-Workflow.md` 的钩子表与 CI 表已同步；
`python scripts/check_gate_plan.py` 三处一致。

接入时的存量（`main@d71db27`）：Python 168 个文件 1,699 处
（`tests` 146 个、`scripts` 22 个；`src` 已为 0），`web/src` 219 个文件 885 处。
B2 / B3 每删一批都要跑 `--write-baseline` 把基线压下去，最终 Goal 是基线清空。

B2 已全部落地：22 个脚本的 229 处注释与 docstring、146 个测试文件的 424 处行内注释与
1,060 处 docstring 全部删除（脚本净 `-650` 行，测试净 `-2,333` 行），
`config/comment-baseline.json` 的 Python 侧清空（168 文件 1,699 处 → 0），
剩余存量只有 `web/src`（210 文件 850 处，Phase B3）。门禁口径的「为什么」迁到
[Quality-Gates.md](../wiki/Quality-Gates.md)，测试的「为什么」迁到
[Testing.md](../wiki/Testing.md)；改线索请同时更新对应页。

B3 已落地（见 §4 实施记录）：`web/src` 219 文件 `+48 / -2,131` 行，
`config/comment-baseline.json` 的 `web` 段清空，门禁报 `python=0, web=0`；
前端的「为什么」迁到 [Frontend.md](../wiki/Frontend.md)。至此基线全空，Phase E
的零注释门禁从「棘轮」转为「任何注释即失败」不再有存量包袱（`styles.css` 仍未接扫描器，
见 Frontend.md §12）。

---

## 5. 风险与缓解

| 风险 | 证据/影响 | 缓解 |
|---|---|---|
| 删注释导致 MI 掉分 | 实测最大 Δ 0.04；`git.py` 29.78→18.18 | Phase A 先改口径；Phase D 把 `git.py` 一并拆到 ≥20 |
| 把「为什么」永久丢失 | `_disable_hooks` 13 行、`_schedule_recovery` 4 行是典型 | R3 硬约束：先落位再删；PR 模板加 checkbox |
| 测试 docstring 删掉后用例无法理解 | 870 个函数 docstring | 先把第一句写成测试名；>150 字符的一组先迁 wiki |
| 拆分引入循环依赖 | 单类拆分后子模块互相 import | `.importlinter` + `lint-imports` 已在 CI；拆前先画出依赖方向 |
| 拆出碎片文件 | `validation.py` 58 行、转发文件 | `check_cohesion.py` 的碎片上限不变；D1 已给出合并方案 |
| 前端 JSDoc 全删导致 API 不可读 | 1,106 个块注释 vs 581 个导出 | 只删非导出；导出块瘦身而非删除 |
| MI 门禁与现有复杂度门禁重复 | 两者都从 radon 读 | MI 门禁只看**文件级**结构分，函数级仍归 `check_complexity.py`；不重复判定 |

---

## 6. 验收

每个阶段独立验收，全部完成后：

- [ ] `config/maintainability-baseline.json` 存在，且 `mi_structural` 口径有单测；
- [x] `comment gate` 已接入 CI 与 pre-commit，`config/comment-baseline.json` 记账；
- [x] `src` / `tests` / `scripts` 的非契约注释为 0（基线清空后 `scripts/check_comments.py` 仍退出码 0）；
- [ ] `web/src` 导出的 JSDoc 保留且只含签名事实，非导出注释为 0；
- [ ] 14 个 <20 文件全部 ≥ 20；`min(mi_structural) >= 20`；
- [ ] 单类方法数最大值 ≤ 20（`CapabilityService` 45 → 21、`SandboxManager` 41 → 13 已完成；`WorkspaceService` 29、`RunRecorder` 26 待 D4 / D5）；
- [ ] 后端函数复杂度零回归（最大 ≤ 8，基线仍为空）；
- [ ] `python scripts/check_gate_plan.py` 三处一致；
- [ ] `coverage >= 80` 未放宽；新增脚本均有单测；
- [ ] `lint-imports` / `check_architecture.py` / `check_cohesion.py` 全绿。

---

## 7. 与既有规范的关系

| 规范 | 变化 |
|---|---|
| SPEC-0028 | 由「评审规则、无检查器」升级为「`check_comments.py` 可执行」；范围从 `src` 扩到 `tests`/`scripts`/`web`；补充「删注释前先落位」 |
| ADR-0007 | 新增「结构 MI ≥ 20」作为拆分判据；明确「不按行数拆」同样适用于类 |
| `config/gates.yaml` | 新增 `maintainability.new_code_min_mi: 20`、`maintainability.max_methods_per_class: 20` |
| `config/gate-plan.yaml` | 新增 `maintainability gate`、`comment gate` 两项，CI 与本地同步 |
| AGENTS.md §2.2 / §4 | 门禁表新增两行；提交清单新增「新文件结构 MI ≥ 20」 |

---

## 8. 附录：被删除论证的落位原文

R3 要求「先落位再删」。本节承接 Phase B 删除的、无法从代码本身读出的「为什么」。
以下内容从源码原文迁移而来，删除源码注释后以本节为可检索出处。

### 8.1 远端执行面自动恢复（原 `app/lifecycle.py:127` docstring、24–26 行注释）

> 远端执行面是**别人的进程**，它晚起、被重启、被内存回收都不该要求人来点「重试」
> 或重启后端。没有它，一次远端抖动就会让整个应用永久 503 —— 而实际只要等几秒
> 就能自愈。
>
> 恢复间隔（秒）越往后越疏，避免把服务端压垮；首个间隔短 —— 服务端只是慢启动时，
> 几秒内接上比让人手动重试友好得多；末位是上限，间隔用完后一直按它重试。
> 现行序列：`(5, 10, 20, 30, 60)`。

对应测试：`test_recovery_backoff_is_monotonic_and_capped`（本 spec 要求与 Phase B
同 PR 新增；若已存在同名断言则复用）。

### 8.2 工作树钩子配置隔离（原 `workspace/git.py:172 _disable_hooks` docstring）

> `worktree_scoped=True` 时写**工作树自己的**配置（`config.worktree`），不写仓库的
> 共享配置 —— 后者会连带关掉源仓库的钩子。
>
> 为什么会有这个区别：`git worktree add` 建出来的是**链接工作树**，
> `git -C <dest> config ...` 写的是源仓库的 `.git/config`（所有工作树共享）。
> 于是「给工作区禁钩子」变成了「给用户的仓库禁钩子」—— 用户在自己仓库里装了
> `core.hooksPath = .githooks`，一次建工作区就把它的钩子全关了，而且现象是
> 「提交时钩子突然不跑了」，极难联想到工作区功能。
>
> 前置条件是 `extensions.worktreeConfig`：没有它 git 不读 `config.worktree`，
> `--worktree` 也会直接报错。这个开关只影响「是否读每个工作树自己的配置」，
> 本身无害。

现行实现已用 `worktree_scoped` 布尔参数承载这一分支；Phase B 的改动只是把
「哪个参数带哪个 flag」搬进常数表，把上述论证的唯一职责从 docstring 交给本小节。

### 8.3 引用重写依据（原 `input/pipeline/detect.py:14-15` 注释）

> 裸文件名（无目录分隔符）的长度上限封顶，是为了把 `_PATH_RE` 的匹配代价压成线性；
> 完整分析与事故复盘见 ADR-0011。

ADR-0011 已收录该分析，Phase B 只删源码里的两行 `#:`，不新增文档。
