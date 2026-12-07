# 开发流程与质量门禁

本页是 [AGENTS.md](../../AGENTS.md) 的可执行版本：列出每一步实际跑什么命令、
在哪一步容易出错、失败时看哪里。门禁清单的**唯一事实来源**是
[config/gate-plan.yaml](../../config/gate-plan.yaml)（30 项），阈值在
[config/gates.yaml](../../config/gates.yaml)。

## 1. 铁律

`main` 受 GitHub 分支保护：强制 PR、`quality` CI 必过、禁止强推与删除。
本仓库 `required_approving_review_count = 0`（单人仓库不强制自审），但 CI 必须绿。

- 禁止在 `main` 上直接编辑、提交或 push。
- 每个任务在**独立 worktree + 独立分支**上开发，改动再小也一样。
- 唯一进入 `main` 的路径是合并 PR。

## 2. 建 worktree

分支名 `<type>/<slug>`，type 取 `feat` / `fix` / `docs` / `refactor` / `test` / `chore`。
worktree 统一放 `workspace/worktrees/<slug>`（已被 `.gitignore` 排除）。

```bash
git fetch origin
git worktree add -b docs/xxx workspace/worktrees/xxx origin/main
cd workspace/worktrees/xxx
```

写代码前先确认两件事：

```bash
git rev-parse --show-toplevel   # 必须以 /workspace/worktrees/ 结尾
git branch --show-current       # 必须是 docs/xxx，不能是 main
```

任何一条不满足就停下，不要继续。

## 3. 本地门禁：fast 4 项 / full 21 项

[config/gate-plan.yaml](../../config/gate-plan.yaml) 的每个重灾项都有 `local` 字段：
`fast` 进 pre-commit（秒级），`full` 进 pre-push（几十秒），`null` 表示本地不跑（CI 才跑得起）。
另有 5 项是 `local: null` 的**只在 CI 跑**。

装一次钩子（每个克隆一次）：

```bash
python scripts/install_hooks.py
```

它把 `core.hooksPath` 指向仓库内的 `.githooks/`：

| 钩子 | 档位 | 跑什么 |
|---|---|---|
| `pre-commit` | `fast`（4 项） | `lint`、`format`、`comment gate`、`secret scan` —— **只查已暂存的文件** |
| `pre-push` | `full`（21 项） | 下表全部 |

两个钩子都是 `sh` 薄壳，真正逻辑在 `scripts/local_gate.py`：它读 `gate-plan.yaml`、
解析解释器、并发跑（`ThreadPoolExecutor`，`full` 串行约 40 秒、并发约 15 秒），
按清单顺序报告。没装钩子时手动跑同一份清单：

```bash
python scripts/local_gate.py fast
python scripts/local_gate.py full
```

`local_gate.py` 的三个行为约定：

- **解释器解析**：worktree 没有自己的 `.venv`，按「主仓库 `.venv`（`ROOT.parent/.venv`）
  → PATH 上的 `python3` / `python`」找；找不到返回 **`EXIT_NO_INTERPRETER = 3`**，
  与「门禁不通过」（1）区分开。缺工具被跳过也返回 3 —— 跳过 ≠ 通过。
- **自动注入 `PYTHONPATH`**：`_run()` 把 `<root>/src` 插到最前，否则 `pip install -e`
  的 `.pth` 指向主仓库 `src/`，跑的是主仓库源码。
- **逃生阀**：`SKIP_HOOKS=1` 跳过当前钩子（pre-commit 跳 fast、pre-push 跳 full）。
  彻底绕过只能 `--no-verify`，而那是 AGENTS.md §1 禁止的。

### full 档清单（21 项）

| 门禁 id | 拦什么 |
|---|---|
| `line endings` | 全仓库 LF；CRLF 或混用直接拦下（二进制放行） |
| `type check` | `mypy src`（strict） |
| `architecture contracts` | `lint-imports`：模块边界与分层方向（ADR-0006） |
| `legacy import guard` | 已删除的兼容门面不得复活 |
| `file size ratchet` | 后端软 800 / 硬 1200，前端 500（ADR-0007） |
| `architecture ratchet` | 模块图 / 深导入 / HTTP 归属 |
| `cohesion ratchet` | 公开符号 / 导入边 / 碎片文件 / 泛化命名 |
| `maintainability gate` | 结构 MI（注释不参与评分）与单类方法数，只允许上升 |
| `env read gate` | 业务模块不得直读 `os.environ` |
| `baseline duplicate gate` | 运行期基线不得复制代码默认值 |
| `config metadata gate` | 域模型 / 可编辑字段 / env 取值各只有一份出处 |
| `python standards gate` | `check_python_standards.py --strict`（python-architect 硬规则） |
| `complexity gate` | 圈复杂度（后端）+ 认知复杂度（前端），绝对上限 + 逐文件棘轮 |
| `affected tests` | 按导入图挑受影响测试并跑（挑不出就全量） |
| `openjudge suite validate` | 题库结构与覆盖率基线（不调模型） |
| `openjudge D-track smoke` | 离线输入管线真跑（不调模型） |
| `memory eval` | 确定性记忆评测（不调模型） |
| `prompt contract lint` | 提示词与能力矩阵自洽（P1–P4） |
| `gate plan consistency` | 清单 / CI step 名 / AGENTS.md 三处一致 |
| `web lint` | ESLint |
| `web typecheck` | `tsc -b --noEmit` |

`affected tests` 的常用形式：

```bash
python scripts/run_affected_tests.py                 # 对比 origin/main
python scripts/run_affected_tests.py --base HEAD      # 只看未提交改动
```

它按导入图挑测试，挑不出就全量；基准分支不存在也全量 —— 挑不出范围不等于不用跑。
内部调 `pytest -n auto`，需要 `pytest-xdist`；本机缺 xdist 会报
`unrecognized arguments: -n auto`（环境问题，不是代码缺陷）。

**手动跑 pytest 必须带 `PYTHONPATH=src`**（`local_gate.py` 会自动注入，直接敲命令不会）：
`pip install -e` 生成的 `.pth` 指向主仓库的 `src/`，不覆盖的话测的是主仓库源码，
不是 worktree 里的改动。

```bash
PYTHONPATH=src E:/CODE/Agent/devops-agent/.venv/Scripts/python.exe -m pytest \
  --cov=devops_agent --cov-report=term --cov-fail-under=80
```

CI 在 Ubuntu + Python 3.11 上跑，本地是 Windows + 3.12，**以 CI 结果为准**。

### 只在 CI 跑的 5 项

| 门禁 id | 为什么本地不跑 |
|---|---|
| `complexity gate (PR diff)` | 要拿 merge-base 与 PR 基准分支比较；清单里写的是 `origin/${{ github.base_ref }}`，只有 CI 有该上下文（本地等价命令是 `python scripts/check_complexity.py --base origin/main`） |
| `quality gates (config/gates.yaml)` | 覆盖率 + 死代码；全量 pytest 带覆盖率约 35 秒，放进 push 路径会让人 `--no-verify` |
| `dependency scan` | 要联网查公告库，pip-audit 解析依赖树约 40 秒 |
| `web test` | Vitest 覆盖率版本 |
| `web build` | 生产构建，慢 |

### 阈值（[config/gates.yaml](../../config/gates.yaml)）

```yaml
quality_gates:            # 后端
  coverage_fail_under: 80
  complexity_threshold: 10
  new_code_complexity_threshold: 8
  mutation_score: 70              # 手动门禁，不自动跑
  dead_code_min_confidence: 80
  soft_lines: 800
  hard_lines: 1200
  max_public_symbols_per_file: 8
  max_import_edges_per_file: 12
  max_module_public_api: 15
  maintainability_min: 20
  max_methods_per_class: 20
frontend_gates:           # web/
  coverage_fail_under: 65
  complexity_threshold: 10        # .ts 纯逻辑文件
  new_code_cognitive_complexity_threshold: 12   # .tsx 用认知复杂度
  max_lines: 500
```

`check_gates.py` 会把本次 checkout 的 `src` 插到 `sys.path` 最前，确保读到的是
本仓库的配置层而非 editable install 指向的副本。

## 4. CI：7 个 job（`.github/workflows/ci.yml`）

触发：push 到 `main` + 所有 `pull_request`；`permissions: contents: read`。

| job | 内容 | 超时 |
|---|---|---|
| `lint` | 18 步静态门禁（顺序见下） | 15 |
| `types` | `mypy src` 独占一个 job | 15 |
| `test` | `python scripts/check_gates.py --only coverage --only dead_code` | 20 |
| `eval` | 题库校验 → D 赛道 smoke → 记忆评测 → 提示词契约 lint | 15 |
| `quality` | **汇总 job**：`needs: [lint, types, test, eval]`、`if: always()`，任一非 success 即 `exit 1` | 5 |
| `dependencies` | 装 pip-audit + `npm ci`，跑 `check_dependencies.py` | 15 |
| `frontend` | `npm ci` → lint → typecheck → `test:coverage` → build | 20 |

分支保护要求的必需检查名是 **`quality`** —— 它是唯一的汇总点，子 job 的日志各自可查。

`lint` job 的步序（**step 名必须与 `gate-plan.yaml` 的 `id` 逐字一致**，
`scripts/check_gate_plan.py` 校验这一点）：

```
gate plan consistency → line endings → lint → format → architecture contracts →
legacy import guard → file size ratchet → architecture ratchet → cohesion ratchet →
maintainability gate → comment gate → env read gate → baseline duplicate gate →
config metadata gate → python standards gate → complexity gate →
complexity gate (PR diff, 仅 pull_request) → secret scan
```

两个易踩点：

- `complexity gate` 会调 ESLint 探前端认知复杂度，所以 `lint` job 要额外装
  `web/node_modules`（`npm ci`）—— 其余 Python job 不装。
- `checkout` 用 `fetch-depth: 0`：PR 级复杂度门禁靠 merge-base 找「本次改动触及的
  函数」，浅克隆会静默退化成「只看全局最大值」。

`test` job 只跑覆盖率与死代码：圈复杂度已由 `check_complexity.py` 负责，两边各跑一次
radon 是重复。

`dependencies` 的两侧各有坑：

- **pip-audit** 不带参数会扫整个环境，把 `pip` / `setuptools` 自身的漏洞算进来
  （实测 15 条全是这两个）；脚本只扫项目声明的依赖。
- **npm audit** 默认 registry 走 `npmmirror` 时该镜像不实现 audit API
  （返回 `NOT_IMPLEMENTED`），脚本显式指向 `registry.npmjs.org`。

基线里的已知漏洞放行，新增漏洞阻断。当前基线 4 条，全是 `react-router` 的 GHSA
（`GHSA-wrjc-x8rr-h8h6` / `GHSA-337j-9hxr-rhxg` / `GHSA-7m2v-44vx-v55w` /
`GHSA-x8j4-g9rr-8j87`），修复需 `react-router-dom` 6 → 7（semver major），单独排期；
条目修好后必须从基线删除，否则脚本会报 stale 并失败。

## 5. 两个 nightly（不改 PR 门禁）

### `nightly.yml`（`cron "17 3 * * *"`）

| job | 内容 |
|---|---|
| `architecture` | `check_architecture_evolution.py --commits 500 --top 20`：变更耦合 / 模块度，**只报告不拦截** |
| `mutation` | 对 `capability` / `execution` / `workspace` 三个核心域跑 `mutmut run` + `mutmut results`。**当前实际不可用**：命令行仍传 mutmut 3.x 已删除的 `--paths-to-mutate`，一跑就报 `No such option`；PR #274 计划删除该 job |

变异测试回答的是「测试是否真的有效」，覆盖率回答不了。路径配置在
`pyproject.toml` 的 `[tool.mutmut]` 段（`source_paths` / `also_copy`），**不在命令行**。
可用入口是手动 `python scripts/check_gates.py --with-mutation`。

### `openjudge-nightly.yml`（`cron "30 3 * * *"`，超时 90 分钟）

```
validate --strict
→ run --concurrency 4 --exit-on fail --out-dir workspace/evals/nightly
→ 上传 summary.json / report.md / traces.jsonl（if: always()）
→ 失败时 gh issue create / comment（if: failure()）
```

- 模型与裁判从 secrets 注入（`DEVOPS_AGENT_API_KEY` / `BASE_URL` / `MODEL` /
  `JUDGE_MODEL`），库路径显式设 `DEVOPS_AGENT_OPENJUDGE_DB_PATH`。
- **`--exit-on fail`**：`unvalidated` / `insufficient` 只告警，真 `fail` 才红。
  校准 `n≥100` 不可能自动满足，若用默认的「非 pass 即 1」，nightly 会永远红 ——
  那不是门禁，只是噪音。
- 失败自动开/更新 issue，不靠人盯 Actions 页面。

## 6. 提交与合并

```bash
git add -A
git commit -m "<type>: <一句话描述>"    # 例：docs: 依据当前代码重写 docs/wiki
git push -u origin docs/xxx
gh pr create --fill --base main
```

- 提交信息 `<type>: <描述>`，type 与分支前缀一致；一个 PR 只做一件事。
- 等 `quality` 为绿；红色就在 worktree 修，push 后 PR 自动更新。
- 合并用 squash，保持 main 历史线性：

```bash
gh pr merge <num> --squash --delete-branch
```

禁止 `git push --force` 到任何共享分支，禁止 `--no-verify` 绕过检查。

## 7. 清理

```bash
cd E:/code/devops-agent
git worktree remove workspace/worktrees/xxx
git fetch origin && git checkout main && git pull
```

## 8. 提交前自检

- [ ] `git rev-parse --show-toplevel` 指向 worktree，不是主仓库根
- [ ] 当前分支不是 `main`
- [ ] 本地门禁全部通过（`python scripts/local_gate.py full`）
- [ ] 新增代码有测试，覆盖率门槛没被放宽（后端 80 / 前端 65）
- [ ] 新增代码没有解释性注释 / docstring（`comment gate`）
- [ ] 提交信息符合 `<type>: <描述>`
- [ ] 没有 force push、没有 `--no-verify`
- [ ] CI `quality` 绿后才合并
- [ ] 合并后 worktree 已清理、主仓库 main 已更新

## 9. 架构约束（写代码时遵守）

1. **框架隔离按契约，不按白名单**：当前 27 个文件 import `agentscope`
   （`framework_files: 27` / `framework_import_sites: 55`，见
   `config/arch-baseline.json` 棘轮）。AGENTS.md §3.1 不再维护固定的「装配模块清单」，
   改由 `.importlinter` 的 20 条契约强制：`devtools.prompt_lint`、`permission.model`、
   `input`、`telemetry`、`workspace`、`model.settings`、
   `conversation.application`（还禁 FastAPI 与 adapters）、`conversation.ports`
   不得依赖框架。
2. **编排与执行分离**：`conversation/application/` 只做编排，
   `execution/boundary.py` 管执行面。
3. **过程态与源码分离**：运行态写 `workspace/`（gitignore），源码改动才进 git/PR。
4. **能力用内置**：权限、沙箱、记忆、Pipeline 一律用 AgentScope 2.x 内置类；
   新增能力先 introspect 真实签名，不要凭记忆猜 API。
5. **未知即占位**：缺参数或缺文件时用占位符并继续交付，不要停下来只提问。
6. **证据优先**：不编造哈希、偏移量、测试结果；未运行的步骤显式标 `NOT RUN` 并给复现命令。
7. **源码不写解释性注释与 docstring**（SPEC-0028 / SPEC-0029）。例外只有三类：
   `# noqa` / `# type: ignore` 等机器指令、FastAPI 路由函数 docstring（进 OpenAPI）、
   SQL / YAML 模板等运行时字符串。长「为什么」放 ADR / spec / commit message / 测试名。
8. **改 `web/**` 先读 modern-web-guidance skill**，改 `src/devops_agent/**` 先读
   `skills/.seed/python-architect/SKILL.md` 并跑 `check_python_standards.py --strict`。

## 10. 违规处理

发现改动直接在 `main` 上发生、或绕过 CI 合并：视为流程事故。
用 `git revert` 回滚（不要 rewrite 共享历史），在分支上以合规 PR 重做，
并在 PR 描述里说明原因。
