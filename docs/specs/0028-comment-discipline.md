# SPEC-0028：注释纪律 —— 代码自解释，论证进 ADR

- 状态：提议（未实现）
- 日期：2026-12-07
- 基线：`main@8d9efad`
- 关系：补充 AGENTS.md §3.7「注释规范」与 ADR-0007「内聚优先于行数」；
  本文不改变二者的目标，只修正它们在落地时产生的副作用。
- 范围：`src/devops_agent/**/*.py`（测试、生成文件、第三方代码不在范围内）

---

## 0. 一句话结论

注释应该解释「代码为什么必须这样」，不应该替「本来可以更简单的代码」辩护。
当一段注释需要 3 行以上才能让读者接受这段代码时，先问：**把注释删掉，这段代码还站得住吗？**
站不住，改代码；站得住，注释本来就不需要那么长。

---

## 1. 问题：注释在替代码背锅

### 1.1 五类症状（全部带证据）

行号基于 `main@8d9efad`。

| 类型 | 证据 | 后果 |
|---|---|---|
| **A. 把 ADR 写进源码** | `workspace/sandbox.py:26-28` 用 3 行解释「为什么不直接用 `/workspace`」；`workspace/sandbox.py:31-34` 再用 4 行解释 `LOCAL_SOURCES`；`workspace/sandbox_seed.py:38-53` 用 16 行解释四个哨兵常量；`workspace/sandbox_lifecycle.py:1-11` 的模块 docstring 复述 `close()`/`destroy()` 的设计取舍 | 决策散落在代码里，无法被索引、评审或更新；同一决策在 spec、ADR、注释三处各写一份，改一处漏两处 |
| **B. 把事故复盘写进源码** | `workspace/adapters/sandbox_runtime.py:479-480`：「这是本轮最贵的一个 bug」；`memory/context.py:52-53`：「这里曾经用轨迹预览长度（160 字）截断……真实会话……」；`conversation/runtime/prompt.py:53-57`：「修复前……实测……六种写法」；`security/redaction.py:63`：「`detect.py` 上真实踩过」；`permission/compile.py:34`：「原来写在 policy.yaml……」 | 源码变成 changelog；读者需要倒推历史才能理解当前约束；事故的“证据”没有可复现的测试或指标 |
| **C. 注释替复杂分支/碎片背书** | `workspace/adapters/sandbox_runtime.py:351-380` 的 `_converge`：5 行注释 / 33 行代码 / 5 个分支；同文件 `_seed_decision`、`_sync_dirty_marker` 是 10–20 行的碎片，docstring 解释“我为什么存在”；`telemetry/.../recorder.py:32` 的 `__init__`：15 行注释 / 38 行代码；`conversation/http/health.py:110` 的 `health`：12 行注释 / 39 行代码 | 注释在替读者接受复杂度；门禁一放松，代码就会以“已经解释过了”为由继续膨胀 |
| **D. 注释复制阈值/状态** | `sandbox_runtime.py:63-64` 写「30 秒内只探一次」，真实来源是 `_PROBE_TTL_S = 30.0`；`sandbox_seed.py:108-110` 又列了一遍 `.env.*` 模板后缀，真实来源是 `_TEMPLATE_SUFFIXES`；`memory/context.py:94` 写「top_k=5 实际只能看到 1~2 条」 | 常量改了注释不改，读者被过期的数字误导；同一规则两处维护 |
| **E. 风格传播** | `workspace` 包：120 条注释 / 5111 行、23 处 `SPEC-` 引用；`sandbox_runtime.py` 从 327 行增至 887 行、35 条注释。新增的 `sandbox_*` / `workspace_*` 模块都复制了「模块 docstring 先写 10 行设计论证，再给每个函数写一段为什么」的模板 | 新代码把“解释性密度”当成默认风格；reviewer 看到注释写得完整就放行，不再追问能否简化 |

### 1.2 量化基线

| 指标 | 当前值 | 说明 |
|---|---:|---|
| 行内 `#` 注释块 ≥4 行 | 26 处 | 其中 ≥6 行 7 处 |
| 行内注释/代码 ≥15% 且代码 ≥25 行的函数 | 14 个 | 最高的是 `recorder.__init__`（15/38）与 `health`（12/39） |
| `src` 内 `SPEC-xxxx` 引用 | 157 处 | 引用本身不是错；问题在于“裸引用”替代了可执行规则 |
| 事故叙事词（修复前/曾经/踩过/最贵/真实会话/原来） | 约 10 处 | 不含“本轮”这类正常业务词 |
| `workspace` 包 | 120 条注释 / 5111 行 / 23 处 SPEC | 是本轮新增代码最集中的区域 |
| `sandbox_runtime.py` | 887 行 / 35 条注释 | `_converge` 5/33，`_seed` 9/70 |

### 1.3 根因：不是“作者爱写注释”，是门禁在奖励它

1. **行数棘轮 + 内聚棘轮**：800/1200 行与“公开符号 ≤8 / 导入边 ≤12 / 禁止 <60 行碎片”共同作用，
   把一个 60 行的函数拆成 3 个 20 行的碎片；碎片必须有名字和 docstring，于是注释总量上升。
2. **AGENTS §3.7 只说了“写为什么”，没说“写到哪里、写多长”**：长论证自然留在源码里。
3. **spec / ADR / 注释没有单一事实源**：同一个决策三处各写一份，代码注释往往是最先过期的那份。
4. **评审默认接受“解释得通”**：注释把异常写清楚了，reviewer 就不再问“能不能让它不异常”。
5. **没有度量**：行数、复杂度、死代码都有门禁，注释没有；它只会单向增长。

---

## 2. 决策

### D1：注释只有三种合法用途

| 用途 | 写什么 | 上限 |
|---|---|---|
| **契约** | 不变量、单位、外部约束、并发/安全边界、为什么必须保持顺序 | 行内 ≤3 行；函数 docstring ≤5 行 |
| **指路** | 指向测试、ADR、spec、常量的名字，帮助读者跳到完整论证 | 1 行 |
| **非显然实现** | 反直觉但无法再简化的实现（如 `split -a 6` 的字典序） | 行内 ≤3 行 |

### D2：长论证必须离开源码

| 内容 | 归属 |
|---|---|
| 不变量 / 单位 / 边界 | 源码注释（≤3 行） |
| 为什么选 A 不选 B、已知限制、失败矩阵 | ADR 或 spec |
| 事故复盘、真实会话证据 | ADR 的「证据」段、commit message、测试 docstring |
| 变更史 / 版本演进 | CHANGELOG 或 spec 的实施记录 |
| 可执行契约 | 测试 |

### D3：删注释测试（review 必问）

> 把这段注释删掉，代码还站得住吗？
>
> - 站不住 → 代码需要更清楚的名字/类型/拆分，或者需要一条测试把约束钉住；
> - 站得住 → 注释不需要写这么长，留 1 行指路即可。

---

## 3. 规则（可执行）

- **R1 行内注释块 ≤3 行。** 与 AGENTS §3.7 一致，扩展到所有源码；超过即失败。
- **R2 docstring 预算。** 模块 ≤8 行；函数 ≤5 行；公开 API 的契约说明可到 8 行，
  超出必须在文件头用一行 `# comment-budget: <理由>` 显式豁免，并在基线里登记。
- **R3 禁止事故叙事。** 源码注释不得出现：`修复前`、`曾经`、`踩过`、`最贵`、`真实会话`、
  `原来`（历史语义）。`实测` 允许，但必须同时给出可复现的测试名、指标或 spec 章节；
  只写“实测过”不算证据。
- **R4 “为什么不能 X”必须落地。** 注释里出现“为什么不/不能用 X”时，必须满足其一：
  (a) 注释指向钉住该约束的测试名或 ADR；
  (b) 删除注释并简化代码。
  两者都没有，视为设计债，review 阻塞。
- **R5 注释不得复制字面量。** 阈值、状态列表、后缀集合、默认值只能引用常量/枚举/类型；
  注释里出现数字时，必须写成 `_PROBE_TTL_S` 这样的符号，而不是 `30 秒`。
- **R6 SPEC 引用必须带上下文。** 每个 `SPEC-xxxx` 引用旁边必须有一句可执行的不变量，
  或一个测试名；禁止裸 `SPEC-0026 §8.1`。引用是链接，不是解释。
- **R7 workaround 必须可追踪。** 解释“只能这样/不得已”的注释，必须配 `TODO(#issue)` 或测试；
  否则迁移到 ADR 的“已知限制”，源码只留一行指针。
- **R8 触发词进入 review 清单。** `只能`、`不得不`、`反直觉`、`坑`、`代价` 出现时，
  reviewer 必须问：能否用命名、类型或拆分消除？不能，则要求 ADR 记录。

---

## 4. 检查器与棘轮

### 4.1 `scripts/check_comments.py`

扫描 `src/`，输出 JSON 与人话两层：

| 指标 | 目标 | 失败条件 |
|---|---:|---|
| `max_inline_block` | ≤3 | 新增/变更文件超过 3 |
| `module_docstring_lines` | ≤8 | 超过且无豁免 |
| `function_docstring_lines` | ≤5（公开 API ≤8） | 超过且无豁免 |
| `func_comment_ratio` | ≤10%（仅统计 ≥25 行代码的函数） | 超过基线或目标 |
| `banned_phrases` | 0 | 出现 R3 词表 |
| `literal_dup` | 0 | 注释里的数字无法对应到常量符号（人工复核项） |
| `spec_refs_without_context` | 0 | 裸 `SPEC-xxxx` 引用（报告模式先行） |

误报豁免：

- `# noqa`、`# type:`、shebang、版权头；
- 数据表/映射的逐行说明，用 `# comment-budget: table` 在块首声明；
- 生成文件与第三方目录不扫描。

### 4.2 棘轮

- 新增 `config/comment-baseline.json`：按文件记录当前指标；
- 与行数/架构/内聚棘轮同一套语义：**只能下降，不能上升**；
- 新文件必须直接满足目标值，不进基线；
- CI 在 `config/gates.yaml` 的 `dead_code` 之后增加 `comments` 步骤；
- 第一阶段只报告不失败（`--report-only`），基线稳定后再收紧。

### 4.3 与现有门禁的顺序

```
ruff → mypy → vulture → check_comments → radon cc → pytest
```

注释检查放在复杂度之前：先看作者是否在用注释掩盖复杂度，再看复杂度本身。

---

## 5. 迁移路线

### Phase 0：可见（1 个 PR）

- 实现 `check_comments.py`（报告模式）；
- 生成 `config/comment-baseline.json`；
- 在 CI 里只输出、不失败。

### Phase 1：治理 Top 10（按文件分批，每批 1 个 PR）

| 文件 | 当前问题 | 目标 |
|---|---|---|
| `workspace/adapters/sandbox_runtime.py` | 887 行 / 35 注释；`_converge` 5/33，`_seed` 9/70 | 行内块 ≤3；`_converge` 注释 ≤2；把“最贵的 bug”迁到测试 docstring |
| `workspace/sandbox.py` | 常量上的 3–4 行设计论证 | 每个常量 ≤1 行 + ADR/spec 链接 |
| `workspace/sandbox_seed.py` | 16 行解释四个哨兵 | 每个哨兵 ≤2 行；完整语义进 SPEC-0026 §6 |
| `workspace/sandbox_lifecycle.py` | 模块 docstring 复述设计取舍 | ≤8 行；细节进 ADR |
| `conversation/runtime/workspace_note.py` | 12 行事故叙事 | 事故进 ADR；源码留 2 行 |
| `conversation/runtime/prompt.py` | 版本变更史 10 行 | 版本史进 CHANGELOG；源码留版本号 |
| `memory/context.py` | “曾经……真实会话” | 迁到 ADR / 测试 |
| `security/redaction.py` | “真实踩过” | 迁到测试 docstring |
| `permission/compile.py` | “原来写在 policy.yaml” | 删除；历史不进源码 |
| `conversation/http/health.py` | 12/39 行内注释 | 字段说明改为类型/常量名 + ≤3 行 |

### Phase 2：阻止新增

- 在 PR 的 changed-files 上运行检查器：新增违规直接失败；
- 存量文件按基线允许不升高，但修改到的行必须满足 R1/R3；
- 连续 5 个 PR 无新增违规后，收紧到全量。

### Phase 3：规范收口

- 更新 AGENTS.md §3.7：加入 D1/D2 的归属表与注释预算；
- 更新 ADR-0007：明确“不得为过门禁拆出需要长注释解释的碎片”；
- 在 PR 模板/评审清单加入 D3 的三个问题；
- 可选：pre-commit 钩子（与 CI 同一脚本）。

---

## 6. Before / After

### 例 1：常量上的设计论证

Before（`sandbox.py:26-29`）：

```python
# 沙箱内的仓库根。为什么不直接用 /workspace：框架在那底下建 data/ skills/
# sessions/，而 `git clone` 要求目标目录为空；放子目录还顺带把这些系统目录
# 排除在 git 之外（SPEC-0026 §8.1）。
REPO_PATH = "/workspace/repo"
```

After：

```python
# 必须为空目录才能 clone；框架的 data/skills/sessions 在 /workspace 下。
REPO_PATH = "/workspace/repo"
```

完整论证放 SPEC-0026 §8.1；常量注释只留“不变量”。

### 例 2：事故复盘

Before（`sandbox_runtime.py:479-480`）：

```python
# 指纹必须落库：否则下一轮又判定「还没 seed」，`_clone` 的 rm -rf 会清掉
# 沙箱里的改动 —— 这是本轮最贵的一个 bug，用 mark_seeded 钉住。
```

After：

```python
# 指纹必须落库，否则下一轮重播会清掉沙箱改动（见 test_converge_...）。
```

把“最贵”的复盘写进测试 docstring 或 ADR；源码只留约束与测试指针。

### 例 3：为门禁拆出的碎片

Before：

```python
def _seed_decision(...) -> tuple[bool, bool]:
    """返回 (是否需要 seed, 宿主是否脏)；两个 git 调用都在同一个线程里跑。"""

def _sync_dirty_marker(...):
    """不重播时同步「宿主脏」标记；sandbox_seed_behind 优先级更高，保持不动。"""
```

After（二选一）：

1. 如果两个函数都只有 1–2 个分支：合并进 `_converge`，用局部变量命名意图；
2. 如果确实需要独立测试：保留函数，但 docstring 压到 1 行，把“为什么优先级更高”
   写进 ADR 或测试名，而不是 docstring。

---

## 7. 验收标准

- [ ] `scripts/check_comments.py` 合并，CI 有 `comments` 步骤；
- [ ] `config/comment-baseline.json` 入库，指标只降不升；
- [ ] Top 10 文件达到：行内块 ≤3、模块 docstring ≤8、函数行内比例 ≤10%；
- [ ] 源码中 R3 词表为 0；`实测` 全部带测试/指标/spec 指向；
- [ ] 裸 `SPEC-xxxx` 引用为 0（报告模式先归零）；
- [ ] AGENTS.md §3.7 与 ADR-0007 已更新；
- [ ] 连续 5 个 PR 无新增违规。

---

## 8. 风险与非目标

### 风险

| 风险 | 缓解 |
|---|---|
| 删掉有价值的“为什么” | 只迁移不删除：长论证进 ADR/spec，源码留指针 |
| 检查器误报 | Phase 0 只报告；基线 + 三类显式豁免 |
| 过度纠正，连契约注释也删 | R1/R2 是上限不是目标；不变量、单位、安全边界必须保留 |
| reviewer 负担增加 | 检查器自动阻断机械违规；人只看 R4/R8 两类 |
| 与行数/内聚门禁冲突 | 明确优先级：先让代码可读，再拆文件；拆出的碎片不得靠长注释解释 |

### 非目标

- 不追求统一的“注释率”，也不考核注释数量；
- 不删除测试 docstring（测试允许更长的“为什么”）；
- 不改第三方代码、生成代码、数据表；
- 不要求一次性清理全部存量；用棘轮逐步收敛。

---

## 9. 与既有规范的关系

| 规范 | 本 spec 的补充 |
|---|---|
| AGENTS.md §3.7 | 保留“三层注释”；增加每层的行数上限与归属表；R3/R4 成为可检查项 |
| ADR-0007（内聚优先于行数） | 补充“不得为过门禁拆出需要长注释解释的碎片”；碎片必须自解释 |
| SPEC-0026（工作区沙箱） | 沙箱模块是首批治理对象；迁移时把设计论证回填到 §6/§7 |
| 行数/内聚/复杂度棘轮 | 注释棘轮与它们并列；注释不能用来规避行数或复杂度门禁 |

---

## 10. 开放问题

- **O-1**：`literal_dup` 的自动判定精度有限（注释里的数字未必对应常量）。
  先作为报告项；连续两个 Phase 观察误报率后再决定是否阻断。
- **O-2**：公开 API 的 docstring 上限是否放宽到 8 行，需要看 `contract/` 的实际使用；
  Phase 1 结束后用数据决定。
- **O-3**：是否把“注释预算”纳入 `config/gates.yaml` 的软目标（提示）而非硬失败，
  取决于团队对 CI 时长的容忍度。
