# ADR-0012：CI 关键路径——锁文件安装、改动分类与汇总覆盖

- 状态：Accepted
- 日期：2026-12-08
- 决策者：项目所有者
- 相关：`.github/workflows/ci.yml`、`uv.lock`、`scripts/check_gate_plan.py`、
  `scripts/check_dependencies.py`、`config/gate-plan.yaml`、ADR-0007（门禁口径）

## 背景

用 GitHub API 取最近 100 次 PR workflow run（2026-12-07 之前的 40 次完整 run、
240 个非汇总 job）做实测，瓶颈不在门禁本身：

| 观测项 | 实测值 | 说明 |
|---|---|---|
| 安装类 step 占 job 秒数 | 8126 / 14927 = **54.4%** | `setup-python` / `pip install -e` / `npm ci` / `setup-node` |
| `test` job 里 `pip install -e ".[dev,openjudge]"` | 47 s | 单步占该 job 总时长的 47% |
| `eval` job 里同一条安装 | 45 s | 之后四道评测门禁合计只有 10 s |
| 成功的 PR run 墙钟中位数 | 127 s（p90 210 s） | 六个重 job 并行，最慢的是 `test` |
| 单个 PR 的多轮 CI | 同一 PR 存在多次 run | 分支保护 `strict=true`，落后 main 就要重跑整套 |
| GitHub 分支保护 | `strict: true`，必需检查只有 `quality` | 主分支前进后所有在途 PR 都要再跑一遍 |

即：**每次 CI 有一半以上的 runner 时间花在重复安装上**，而门禁只有几十秒。
在依赖不变的前提下，这些安装的产物完全一致，属于纯重复。

同一次排查还发现两个正确性问题，与性能无关但更严重：

1. `frontend`、`dependencies` 两个 job **不在 `quality.needs` 里**。前端门禁全红、
   依赖出现新漏洞时 `quality` 依然绿，这两道门禁实际上拦不住合并。
2. `pip install -e .` 安装的是 `pyproject.toml` 里的版本区间，每次解析都可能得到
   不同版本；`pip-audit .` 扫的同样是区间解析的结果，**不是测试实际跑的那棵树**。
   「本地/CI 通过」与「扫到的版本」因此没有确定性关联。

## 决策

### 1. 依赖安装改为 `uv sync --frozen`，`uv.lock` 入库

```yaml
- uses: astral-sh/setup-uv@v7
  with:
    python-version: "3.11"
    enable-cache: true
    activate-environment: true
    cache-dependency-glob: uv.lock
- run: uv sync --frozen --extra dev
```

- `--frozen` 不解析依赖，只按锁文件下载；`setup-uv` 的 `enable-cache` 把 wheel
  缓存挂到 `uv.lock` 的哈希上，依赖不变时命中。
- 锁文件钉死具体版本，四个 Python job 装到同一棵树；「同一个 PR 两次跑出不同结果」
  的概率归零。
- 锁文件也是 `dependencies` job 的扫描输入（见第 4 条）。

代价：**改依赖必须 `uv lock` 并一起提交**，否则 `policy` job 的 `uv lock --check`
先红。这是有意的摩擦，比对不上锁文件的隐式漂移便宜。

### 2. 改动分类放 job 里，不放 workflow 触发层

`changes` job 用 `dorny/paths-filter@v3` 算出 `code` / `frontend` / `deps`，
下游用 `needs.changes.outputs.<x>` 取用。

- **不能**用 `on.pull_request.paths-ignore`：整条 workflow 被跳过时，必需检查
  `quality` 不会上报任何结论，PR 永远停在 pending。分类必须发生在 job 内部。
- 条件统一写成
  `if: "!cancelled() && (needs.changes.result != 'success' || needs.changes.outputs.x != 'false')"`。
  两个从句缺一不可：
  - `!= 'false'`：只有分类**明确给出 `false`** 才跳过，其余一切状态（job 失败、
    输出为空、键缺失）都照常跑。写成 `== 'true'` 会漏掉「成功但输出为空」。
  - `!cancelled()`：GitHub 对带 `needs` 的 job **隐式追加 `success()`**。不写这个
    从句，`changes` 一失败下游全部被跳过，fail-open 只是看起来成立。
  注意 YAML 标量用**双引号**：表达式里含 `'success'`，单引号包裹会被提前截断。
- `permissions` 因此需要 `pull-requests: read`（读 PR 改动文件列表）。
- 两条规则都由 `check_gate_plan.py` 校验：`_aggregation_problems`（每个 job 都被
  `quality.needs` 覆盖）、`_gating_problems`（条件必须是 `!= 'false'` 形式）与
  `_output_problems`（`changes.outputs` 与 paths-filter 的分类键一一对应，`if` 不得
  引用未声明的分类——未声明的输出恒为空，`!= 'false'` 会退化成「永远跑」，看起来
  fail-open 实际是分配失效）。

效果（估算，以合并后的实际 run 为准）：只改 `docs/`、`README.md` 的 PR 只跑
`changes` + `policy`，不再付出 Ruff / mypy / 全量 pytest / npm ci 的分钟数；
但锁文件新鲜度、行尾、凭据扫描这些与代码内容无关的门禁**仍然每条 PR 都跑**。

### 3. `policy` 单独承载廉价、与代码无关的门禁

`uv lock --check`、`gate plan consistency`、`line endings`、`secret scan` 从原
`lint` job 移到 `policy`。它们合计不到 10 s，却是「文档 PR 也不该失守」的那部分；
分成独立 job 后，分类跳过 `lint` 不会连带跳过它们。

### 4. `dependencies` 扫锁文件，而不是现场解析

```bash
uv export --frozen --no-emit-project --no-hashes --extra dev --extra openjudge \
  -o "$TMP/requirements.txt"
pip-audit --no-deps --disable-pip -r "$TMP/requirements.txt"
```

- `uv export` 从锁文件导出的清单**已经包含全部传递依赖且逐个钉版本**，扫描对象与
  `uv sync` 装出来的树同源。
- `--no-deps` 关掉 pip-audit 自己起临时环境重装依赖的行为（那一步既慢又受网络
  影响，且会把区间解析的结果扫进来）；`--disable-pip` 让它在没有 `pip` 的 venv 里
  也能跑，扫描器因此可以装进一个精简的 `.audit-venv`。
- 不再 `npm ci`：`npm audit` 只读 `package-lock.json`，空 `node_modules` 下结果一致
  （实测：在只含 `package.json` + `package-lock.json` 的空目录里跑 `npm audit --json`
  能正常返回漏洞列表）。

本地实测（Windows + uv 0.12.9，锁文件 173 个钉版本依赖）：`uv export` 0.1 s、
`pip-audit --no-deps` 2.1 s，整条 `check_dependencies.py`（含 npm audit）9 s。
不再有「起临时环境重解析」那一步。
为避免「npm 不在 PATH 时被当成分支正常跳过」，`scan_npm` 显式用 `shutil.which`
解析并报错；`test_scan_npm_*` 两条用例钉住这个行为。

### 5. `quality` 汇总**每一个** CI job

`needs` 覆盖 `changes` / `policy` / `lint` / `types` / `test` / `eval` /
`dependencies` / `frontend`。判定规则：

| 子 job | 通过条件 |
|---|---|
| `changes`、`policy` | 必须 `success`（分类或廉价门禁不可信时宁可不放行） |
| 其余 | `success` 或 `skipped`（被分类判定为「不需要跑」） |

这条规则**由 `scripts/check_gate_plan.py` 校验**：`_aggregation_problems` 比对
`ci.yml` 的 job 集合与 `quality.needs`，任何一个 job 没被汇总就失败，`needs` 指向
不存在的 job 也失败。否则「新增 job 忘了加进 needs」会静默复发——`frontend`
和 `dependencies` 就是这样失效的。

### 6. PR 上并发取消

```yaml
concurrency:
  group: ci-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
```

同一个 PR 连续 push 时，旧 run 的结论已经没有意义，取消它省下整套 runner 时间。
`main` 上不取消：合并后的验证必须完整跑完。

## 未采纳

| 方案 | 为什么不 |
|---|---|
| 把 `strict` 改成 `false` | 分支保护是共享设置，改它属于仓库治理决策而非 CI 改动；且 `strict=true` 保证「合进来的组合确实一起跑过」。缓解应靠减少安装时间（本 ADR 第 1 条）与取消旧 run（第 6 条），不是放宽保护 |
| `actions/cache` 手工缓存 `.venv` | 缓存 venv 会带上绝对路径与平台差异，恢复后常在奇怪的地方失败；缓存 wheel（`setup-uv` 已在做）更稳且不受 Python patch 版本影响 |
| 把 `test` 拆成多个并行 job | 覆盖率要合并、死代码扫描要全量 AST，拆分会引入 `coverage combine` 的复杂度，收益远小于安装优化 |
| 把 `comment gate` 与复杂度门禁的前端部分挪进 `frontend`，省掉 `lint` 的 `npm ci` | 两个门禁都是「一个 id 一个 step 名」，`check_gate_plan.py` 要求 step 名与 `gate-plan.yaml` 逐字对应；一个门禁拆到两个 job 会破坏这个契约。且 `complexity gate` 的后端部分必须在只改 Python 时也跑，移走等于把 PR 级复杂度判定挪出 Python 路径。省下的约 30 s 不值 |
| 只在 `main` push 上跑全量、PR 上跑子集 | 会让 PR 通过的门禁与合并时不同，等于把风险推迟到合并后 |
| `paths-ignore` 触发层跳过文档 PR | 必需检查不上报，PR 卡死在 pending（见第 2 条） |

## 影响与复核

- 改动依赖的步骤多了一道：`uv lock`。忘记时 `policy` 的 `lockfile freshness` 失败并指名。
- 新增 CI job 必须同步 `quality.needs`，否则 `gate plan consistency` 失败；新增改动分类
  必须在 `changes.outputs` 暴露才可用，`_output_problems` 会拦下「`if` 引用未声明分类」。
## 落地复核（2026-12-08）

ADR 合并为 `307f337`（PR #298）。取合并前后同在 `main` 上的 push run，按 job 与
step 的实际起止时间统计（`gh api .../actions/runs/<id>/jobs`）。统计口径：
`toolchain` = `setup-python` / `setup-node` / `setup uv`；`deps` = `pip install` /
`install` / `install scanners` / `install frontend deps`；两者相加为 `install`，
余下为门禁本身。只计未跳过的 job。

| run | 提交 | 事件 | job 秒 | toolchain | deps | install 合计 | 门禁 | 墙钟 |
|---|---|---|---|---|---|---|---|---|
| 47993617589 | `a08c533` | push | 401 | 22 | 186 | **208** | 193 | 115 s |
| 47998438482 | `3eee328` | push | 410 | 17 | 193 | **210** | 200 | 132 s |
| 48002694186 | `307f337` | push | 195 | 13 | 20 | **33** | 162 | 82 s |
| 48004005564 | `72a6419` | push | 178 | 17 | 19 | **36** | 142 | 82 s |
| 48001329619 | `ce46108` | PR | 175 | 14 | 20 | **34** | 141 | 88 s |

结论：

- **依赖安装合计从 ~209 s 降到 ~34 s**（-84%）。降幅来自 `uv sync --frozen`
  直接取锁文件 wheel：`test` job 的安装 step 从 49 s 降到 4 s，`eval` 从 56 s 降到 4 s。
- **job 秒合计从 ~405 s 降到 ~180 s**（-55%），墙钟从 115–132 s 降到 82 s（-30%）。
  墙钟降幅小于 job 秒，因为门禁本身的绝对时长没变（`quality gates` 仍是 55 s 左右），
  而它是关键路径上最长的 job。
- 门禁秒数同步下降（193→142）是预期外的正收益：`types` 的 `pip install` 曾把它推到
  64 s，安装变快后同类 job 的排队与 setup 开销也一并缩短；不作为主要论证。

即前提「安装占一半以上」与决策「锁文件安装能吃掉这部分」都得到实际 run 支持。
`test` job 现在是关键路径（67 s 中门禁占 55 s），后续优化空间在覆盖率跑法而不是安装。

