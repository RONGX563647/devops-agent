# AGENTS.md — 本仓库的智能体协作契约

适用对象：所有在本仓库工作的 AI 编码智能体（Claude Code / Codex / WorkBuddy / Copilot 等）及人工开发者。
本文件描述**强制流程**，不是建议。违反这些规则的改动不应被创建、审核或合并。

---

## 1. 铁律：一切改动走 worktree 分支 + PR

`main` 分支受 GitHub 分支保护：强制 PR、`quality` CI 必过、禁止强推与删除、管理员同样受约束。
因此：

- **禁止在 `main` 上直接编辑、提交或 push 任何文件。**
- **每个任务必须在独立的 git worktree + 独立分支上开发**，无论改动多小（哪怕只改一个标点）。
- **唯一进入 `main` 的路径是合并 PR。**
- 禁止 `git push --force` 到任何共享分支；禁止带 `--no-verify` 绕过检查。

---

## 2. 标准开发流程（每个任务从头到尾执行）

### 2.1 建 worktree

分支命名：`<type>/<short-slug>`，type 取 `feat` / `fix` / `docs` / `refactor` / `test` / `chore`。
worktree 统一放在 `workspace/worktrees/<slug>`（该目录已被 `.gitignore` 排除，不会污染主仓库）。

```bash
git fetch origin
git worktree add -b feat/xxx workspace/worktrees/xxx origin/main
cd workspace/worktrees/xxx
```

**开始前先确认当前目录确实在 worktree 里**：

```bash
git rev-parse --show-toplevel   # 必须以 /workspace/worktrees/ 结尾
git branch --show-current       # 必须是 feat/xxx，不能是 main
```

任何一步不在 worktree 或分支是 `main`，立即停下，不要写任何代码。

### 2.2 开发与本地验证

门禁清单的**唯一事实来源**是 `config/gate-plan.yaml`：它列出跑哪些检查、每个检查
归 CI 跑还是本地跑、归本地哪一档。下表的「门禁 id」与该文件的 `id` 逐字一致，
CI workflow 的 step 名也必须与它一致 —— `scripts/check_gate_plan.py` 会校验这三处，
**改任何一处而忘了另外两处，CI 直接失败**。

本地装一次钩子（每个克隆都要做一次）：

```bash
python scripts/install_hooks.py
```

它把 `core.hooksPath` 指向仓库内的 `.githooks/`：
- `pre-commit` 跑 **fast** 档（秒级：`lint`、`format`、`comment gate`、`secret scan`），只查已暂存的文件；
- `pre-push` 跑 **full** 档（下面的本地清单），在 push 前暴露 CI 问题。

没装钩子时手动跑同一份清单：

```bash
python scripts/local_gate.py full    # 等价于 pre-push
python scripts/local_gate.py fast    # 等价于 pre-commit
```

本地门禁（**提交前必须全部通过**）：

| 门禁 id | 手动命令 | 拦什么 |
|---|---|---|
| `lint` | `ruff check .` | 风格与常见缺陷 |
| `format` | `ruff format --check .` | 格式漂移会让 diff 噪音化 |
| `type check` | `mypy src` | 类型（strict） |
| `architecture contracts` | `lint-imports` | 模块边界与分层方向（ADR-0006） |
| `legacy import guard` | `python scripts/check_legacy_imports.py` | 已删除的兼容门面复活 |
| `file size ratchet` | `python scripts/check_file_size.py` | 后端软 800 / 硬 1200，前端 500（ADR-0007） |
| `architecture ratchet` | `python scripts/check_architecture.py` | 模块图 / 深导入 / HTTP 归属（ADR-0006） |
| `cohesion ratchet` | `python scripts/check_cohesion.py` | 公开符号 / 导入边 / 碎片文件（ADR-0007） |
| `css theme gate` | `python scripts/check_css_theme.py` | 颜色只在 tokens.css、皮肤层不改布局、同一属性不写两遍 |
| `maintainability gate` | `python scripts/check_maintainability.py` | 结构可维护性指数（注释不参与评分）与单类方法数，只允许上升（SPEC-0029） |
| `comment gate` | `python scripts/check_comments.py` | 非契约注释（docstring / 行内注释）棘轮，新文件必须零注释（SPEC-0028 / SPEC-0029） |
| `env read gate` | `python scripts/check_env_reads.py` | 业务模块直读 `os.environ` |
| `baseline duplicate gate` | `python scripts/check_baseline_duplicates.py` | 运行期基线复制代码默认值 |
| `config metadata gate` | `python scripts/check_config_metadata.py` | 域模型 / 可编辑字段 / env 取值各只有一份出处 |
| `python standards gate` | `python scripts/check_python_standards.py --strict` | python-architect 硬规则 |
| `complexity gate` | `python scripts/check_complexity.py` | 圈复杂度（后端）+ 认知复杂度（前端） |
| `line endings` | `python scripts/check_line_endings.py` | 全仓库 LF 行尾 |
| `secret scan` | `python scripts/check_secrets.py` | 提交内容里的凭据形状 |
| `gate plan consistency` | `python scripts/check_gate_plan.py` | 门禁清单三处一致 |
| `openjudge suite validate` | `python -m devops_agent.evaluation validate --strict` | 题库结构与覆盖率基线 |
| `openjudge D-track smoke` | `python -m devops_agent.evaluation run --track D --no-judge --gate-track D` | 离线输入管线真跑 |
| `memory eval` | `python -m devops_agent.evaluation memory run --plan eval/memory/plan.yaml` | 确定性记忆评测 |
| `prompt contract lint` | `python -m devops_agent.devtools.prompt_lint --known-issues eval/lint-baseline.json` | 提示词与能力矩阵自洽 |
| `dependency scan` | `python scripts/check_dependencies.py` | 依赖漏洞（基线外的新增阻断；要联网查公告库） |
| `web lint` | `cd web && npm run lint` | ESLint |
| `web typecheck` | `cd web && npm run typecheck` | `tsc --noEmit` |
| `affected tests` | `python scripts/run_affected_tests.py` | 按导入图挑出受改动影响的测试并跑（挑不出就全量） |

**只在 CI 跑**（本地跑不划算，别在本地补）：`quality gates (config/gates.yaml)`
（覆盖率 / 死代码，全量 pytest 带覆盖率约 35 秒）、`complexity gate (PR diff)`
（PR 级判定，要 merge-base 历史）、`web test`、`web build`、`dependency scan`
（要联网查公告库；扫描器临时装在 `.audit-venv`）。

CI 编排在 `.github/workflows/ci.yml`：`changes`（`dorny/paths-filter` 分类改动）→
`policy`（总是跑：锁文件新鲜度、清单一致性、行尾、凭据）→ `lint` / `types` / `test` / `eval`
（代码改动时）→ `dependencies`（依赖改动时）→ `frontend`（`web/**` 改动时）→
`quality`（汇总全部 job，是分支保护的必需检查）。改 `ci.yml` 后 `check_gate_plan.py`
会校验 step 名、`quality.needs` 覆盖与 AGENTS.md 三处一致。

依赖安装统一走 `uv sync --frozen`（锁文件 `uv.lock` 入库），**改依赖必须用 `uv lock` 同步**。

> 注 1：worktree 目录没有自己的 `.venv`，请用主仓库的 `E:/code/devops-agent/.venv` 绝对路径。
>
> 注 2（**重要陷阱**）：`pip install -e` 生成的 `.pth` 指向主仓库的 `src/`，所以在 worktree 里直接跑 pytest，
> 覆盖率报告里显示的仍是 `E:/code/devops-agent/src/...`——即**测的是主仓库源码，不是 worktree 里的改动**。
> 要让测试真正加载 worktree 的源码，在 worktree 里自己 `uv sync`（editable 指向当前 checkout），
> 或显式覆盖 `PYTHONPATH=src`：
>
> ```bash
> PYTHONPATH=src E:/code/devops-agent/.venv/Scripts/python.exe -m pytest --cov=devops_agent --cov-report=term --cov-fail-under=80
> ```
>
> 注 3：CI 在 Ubuntu + Python 3.11 上跑，本地 3.13 通过不等价于 CI 必过，因此**以 CI 结果为准**。
>
> 注 4（远端沙箱）：黄金镜像（`docker/sandbox.Dockerfile`）已把
> `pytest`/`ruff`/`mypy`/`vulture`/`radon`/`lint-imports` 与 Node 24 装进
> gateway venv。沙箱里没有 Windows 的 `.venv/Scripts`，用 `python3 -m ...` 并在
> 仓库根加 `PYTHONPATH=src`；项目源码不装进 venv。沙箱内 git 的 `origin` 是本地
> seed bundle，不是真实远端，**不要 push**；改动通过回灌 patch 交付。

覆盖率门槛：任何新增源码分支都要有测试，`--cov-fail-under=80` 不得放宽。

全量 pytest 要两分半，所以它不在本地门禁里（CI 才是权威）。想在 push 前就知道
测试结果，用**按改动挑子集**：

```bash
python scripts/run_affected_tests.py            # 对比 origin/main
python scripts/run_affected_tests.py --base HEAD  # 只看未提交改动
```

它按导入图挑出受影响的测试文件（挑不出就全量，基准分支不存在也全量 ——
挑不出范围不等于不用跑）。改动只碰 `web/` / `docs/` 时直接跳过 Python 测试。

后端行数棘轮（软 800 / 硬 1200，存量基线只能下降）与架构 / 内聚棘轮：

```bash
python scripts/check_file_size.py     # 后端软 800/硬 1200；前端 500
python scripts/check_architecture.py  # 模块图 / 深导入 / HTTP 归属
python scripts/check_cohesion.py      # 公开符号 / 导入边 / 碎片 / 泛化命名
```

复杂度门禁（后端圈复杂度 + 前端认知复杂度，存量基线只允许下降）：

```bash
python scripts/check_complexity.py                       # 全量：绝对上限 + 逐函数棘轮
python scripts/check_complexity.py --base origin/main    # PR 级：本次改动的函数也要达标
```

新增 / 本次改动的函数必须低于 `config/gates.yaml` 里的 `new_code_complexity_threshold`
（后端 8）与 `new_code_cognitive_complexity_threshold`（前端 12）；存量超标函数记在
`config/complexity-baseline.json`，只能变好、变好要销账。前端 `.tsx` 用认知复杂度
（`sonarjs`）而不是圈复杂度：后者把 JSX 里线性罗列的 `&&` / 三元按分支计分，
正常写法反而超标。

架构演化的观测项（变更耦合 / 模块度）只报告不拦截，跑在夜间任务里：

```bash
python scripts/check_architecture_evolution.py
```

### 2.3 提交与推送

```bash
git add -A
git commit -m "<type>: <一句话描述>"       # 例：fix: 修正权限规则分桶类型
git push -u origin feat/xxx
gh pr create --fill --base main
```

提交信息用 `<type>: <描述>`，type 与分支前缀一致。每个 PR 只做一件事，保持小而可审。

### 2.4 等待 CI 与合并

- PR 创建后确认 `quality` check 为绿色；红色则在工作树里修复、再 push，PR 会自动更新。
- 本仓库 `required_approving_review_count=0`（单人仓库不强制自审），但**CI 必须通过**才能合并。
- 合并用 squash，保持 main 历史线性：

```bash
gh pr merge <num> --squash --delete-branch
```

### 2.5 清理 worktree

```bash
cd E:/code/devops-agent
git worktree remove workspace/worktrees/xxx
git fetch origin && git checkout main && git pull
```

---

## 3. 架构约束（写代码时遵守）

1. **框架使用**：允许直接使用 AgentScope / OpenJudge 的类型与 API，不再维护 `import agentscope`
   的白名单；第三方 pip 依赖 `openjudge`（`py-openjudge`）仍只在 `devops_agent/evaluation/` 内
   import，保持可选依赖隔离——没装 `[openjudge]` extra 时其余功能不受影响。分层依赖仍由
   `.importlinter` + `lint-imports` 强制（`devops_agent.devtools.prompt_lint` / `input` / `telemetry`
   不直接依赖 `agentscope`，能力模块不反向依赖 `telemetry`）。`conversation/runtime/events.py` 仍靠 duck typing 不 import 框架，
   以保持事件转译可用假事件测试。现有代码不为此规则重构。
2. **编排与执行分离**：`conversation/application/` 只做编排，`execution/boundary.py` 管沙箱执行面。
3. **过程态与源码分离**：运行态写 `workspace/`（已 gitignore），源码改动才进 git/PR。
4. **能力用内置、不手搓**：权限、沙箱、记忆、Pipeline 一律用 AgentScope 2.x 内置类，
   新增能力先 introspect 真实签名再写，不要凭记忆猜 API。
5. **未知即占位**：缺参数或缺文件时用占位符并继续交付，不要停下来只提问。
6. **证据优先**：不编造哈希、偏移量、测试结果；未运行的步骤显式标注 `NOT RUN` 和复现命令。
7. **注释规范与单文件内聚**：
   - 后端源码（不含测试）改为**内聚优先**：软线 **800 物理行**（仅提示）、硬线
     **1,200 物理行**（失败），由 `scripts/check_file_size.py` + `config/gates.yaml`
     执行；超过硬线须在 `config/size-baseline.json` 显式登记豁免（登记即上限，只能
     下降）。前端 `web/` 仍保持 500 行。
   - 同时由 `scripts/check_cohesion.py` 限制单文件公开顶层符号（最终 ≤8）与导入边
     （≤12），禁止 <60 行的纯转发碎片与 `api.py` / `view.py` / `utils.py` / `base.py`
     类泛化命名；存量记录在 `config/arch-baseline.json`，只能向目标收敛。
   - **禁止为降行数拆文件，也禁止为「文件够大」把无关代码塞在一起**；禁止用压缩空行、
     堆注释或 `# noqa` 规避门禁。详见 ADR-0007。
   - **源码默认不写解释性注释与 docstring。** 可读性由命名、类型、小函数与测试承担；
     长「为什么」、失败矩阵、事故复盘放 ADR / spec / commit message / 测试名，
     不放函数中间。禁止用注释为绕的实现辩护：删掉注释后代码站不住，就重写代码。
   - **例外仅三类**：`# noqa` / `# type: ignore` 等机器指令；FastAPI 路由函数 docstring
     （会进入 OpenAPI）；SQL / YAML 模板等运行时字符串内容（不是源码注释）。
     `# noqa` 仍不得用于规避门禁。
   - **存量例外已清零**：19 个模块已全部合并；`__main__.py` 作为进程入口不计入
     碎片统计（见 SPEC-0028）。新增代码不得再引入解释性注释。
8. **前端改动必用 modern-web-guidance skill**：凡修改 `web/**`（TS / TSX / CSS / HTML，
   含 `web/src/pages/**`、`web/src/styles.css` 等），开始前必须先读取
   `skills/.seed/modern-web-guidance/SKILL.md` 并按其流程执行：
   1. `npx -y modern-web-guidance@latest search "<2–5 词英文能力名>" --skill-version 2026_11_16-268fb9ea`
      检索相关 use case（框架名与业务名词不进 query，多特性拆多次 search）。
   2. 对匹配的 `id`（及适用的 discipline guide，如 `html` / `css` / `a11y`）执行
      `npx -y modern-web-guidance@latest retrieve "<id>"` 取完整指南。
   3. 按指南校验实现：现代 API 与必要 fallback 均需落地，不擅自引入未要求的能力；
      don't run `legacy-scan`（那是全库现代化审计用的，不是单点改动的入口）。
   4. 交付回复末尾按 SKILL.md 要求写 `### Modern Web Guidance` 段，逐 `<id>` 披露
      本轮采纳的非显然决策并附指南原文短引；未采纳则一句说明检查过哪些主题。
   浏览器支持默认按指南的 Baseline Widely available 判定；项目若有自定义支持策略，
   在 AGENTS.md 本条后追加，并按指南的兼容性数据决定是否允许省略 fallback。
   该 skill 是指南检索器而非静态知识：内容以 `search` / `retrieve` 的当次输出为准，
   `skills/.seed/modern-web-guidance/guides/` 是随发布仓库同步的离线副本。
   DO NOT trigger：后端（SQL / ORM / API 路由）、基础设施与脚本（CI/CD、Docker、Python/Go、
   Git）、纯工具与琐碎改动（Vite / tsconfig / ESLint / 测试 / 复制重命名）不调用。

9. **Python 改动按 python-architect 规范**：`skills/.seed/python-architect/SKILL.md`
   是本仓库 Python 代码的规范来源（ralvaskills `python-architect` v1.5.1）。修改
   `src/devops_agent/**` 时：
   1. 先读该 SKILL.md 的相关章节（§1 类型与领域安全、§3 数据结构、§4 接口与依赖注入、
      §5 并发、§7 异常与测试）；
   2. 跑 `python scripts/check_python_standards.py --strict`（CI 门禁，只拦 error 级）；
   3. 报告里说明判定：哪些命中是**真实问题**、哪些是**有意偏离**（附理由）。
   skill 面向 Python 3.14，本仓库 CI 跑 3.11：**3.12+ 才有的能力**（如
   `typing.override`）只作提示不判违规；判定口径与检测器的边界见
   `docs/wiki/Python-Standards.md`。
   检测器只覆盖 skill 里**可机械判定**的子集；skill 的判断题（DTO 该不该 frozen、
   依赖该不该注入）仍靠人工评审。

   **技能入库位置是 `skills/.seed/`，不是 `skills/` 顶层。** 执行目录就是仓库根，AgentScope
   把 `<workdir>/skills` 当技能分区根，首次调用技能时会把 `skills/<name>/`（含 `SKILL.md` 的目录）
   整体搬进 `skills/.seed/` 当模板；模板入库后这步就是空操作，否则每次启动都会让 214 个已跟踪
   文件显示为删除。新增 vendored 技能直接放 `skills/.seed/<name>/`。`skills/` 顶层只允许
   `.seed/`、`.gitkeep` 与不含 `SKILL.md` 的目录（如 `understand-anything/` 文本快照）。

---

## 4. 自我检查清单（提交前逐条确认）

- [ ] `git rev-parse --show-toplevel` 指向 worktree，不是主仓库根目录
- [ ] 当前分支不是 `main`
- [ ] 本地质量门禁全部通过（含文件行数棘轮）
- [ ] 新增代码有测试覆盖，覆盖率门禁未被放宽
- [ ] 后端源码超过 1200 行已拆分或已登记豁免；公开符号 / 导入边未超过基线
- [ ] 新增代码没有解释性注释/docstring；长论证已放 ADR / spec / commit / 测试名
- [ ] 提交信息符合 `<type>: <描述>`
- [ ] 没有 force push、没有 `--no-verify`
- [ ] CI `quality` 通过后才请求合并
- [ ] 合并后 worktree 已清理，主仓库 main 已更新

---

## 5. 违规处理

发现改动直接在 main 上发生、或绕过 CI 合并：视为流程事故。回滚该提交
（`git revert`，不要 rewrite 共享历史），在分支上以合规 PR 重做，并在 PR 描述里说明原因。
