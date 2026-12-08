# 质量门禁口径

本页承接从 `scripts/*.py` 删除的解释性注释与 docstring（SPEC-0029 Phase B2）：
规则、阈值与命令在 [config/gate-plan.yaml](../../config/gate-plan.yaml) 与
[config/gates.yaml](../../config/gates.yaml)，**这里只记录代码里读不出的「为什么」**。
脚本本身不再写注释，改口径请同时更新本页。

门禁的接入位置是三处一致的：`config/gate-plan.yaml` 的 `id`、CI workflow 的 step 名、
[AGENTS.md §2.2](../../AGENTS.md)。`scripts/check_gate_plan.py` 校验这三点。

---

## 门禁清单本身（`check_gate_plan.py` / `gate_plan.py` / `local_gate.py`）

**为什么清单要单独成文件.** 清单此前只写在 AGENTS.md 与 `ci.yml` 两处手写文档里。
实测漂移过一次：CI 加了三个 `scripts/check_*.py`，AGENTS.md 没跟上，严格按 AGENTS.md
执行的 Agent 本地全绿、推到 CI 才红，浪费一整轮 CI。现在清单是唯一事实来源，
`check_gate_plan.py` 校验「CI step 名 ⊆ 清单」「清单里 `ci: true` 的 ⊆ CI」
「AGENTS.md 提到每个 id」三条。

**比对的是门禁身份，不是命令字符串.** CI 里写 `ruff check .` 还是
`python -m ruff check .` 本来就允许不同，命令由各门禁脚本自己负责。

**`_NON_GATE_MARKERS` 为什么不算门禁.** `pip install` / `npm ci` / `actions/*` /
`上传产物` 是环境准备，不是检查代码；`汇总子门禁` 只合并子 job 结论。把它们算进门禁清单，
清单与实现就不再一一对应。

**两档本地拦截层.** `fast` 进 pre-commit（必须秒级）、`full` 进 pre-push；
`local` 缺省表示 CI 跑、本地不跑（覆盖率门槛两分半，本地跑会毁掉提交体验）。

**解释器解析顺序：主仓库 `.venv` → PATH.** worktree 里没有自己的 `.venv`（AGENTS.md 注 1）。
**找不到解释器必须明确报错并跳过（退出码 3），不能静默放行** —— 静默放行的门禁等于没有门禁。

**Windows 上工具名要 `which`.** `npm` / `npx` / `node` 走 `.CMD` 后缀。按字面名
`npm` 找文件会落空，`subprocess` 不带 `shell=True` 时也会 `WinError 2`；所以
`find_tool` 依次试 `Scripts/<name>.exe`、`.cmd`、`bin/<name>`，再落到 `shutil.which`。

**并发跑门禁.** 门禁之间没有依赖，墙钟应由最慢的一项决定。串行时 full 档约 40 秒
（最慢的是 memory eval），并发后接近 15 秒。报告顺序按清单顺序重排，日志不用在并发输出里找。

**暂存态只查已暂存文件.** pre-commit 跑 `ruff check <已暂存的 .py>` 而不是全仓：
全仓扫描要么慢，要么把未完成改动的错误算到这次提交头上。工具接受文件列表的
（ruff）追加文件参数；自己看暂存区的（`check_secrets.py --staged`）不追加。

**`PYTHONPATH=src` 必须显式加.** worktree 里 `pip install -e` 的 `.pth` 指向主仓库的
`src/`，不加的话跑的是主仓库源码而不是这次改动的（AGENTS.md 注 2）。

---

## 行尾（`check_line_endings.py`）

从 CI 的 bash + awk 片段搬成 Python：Windows 本地跑不了 shell，于是「提交前跑行尾检查」
此前只有 CI 有。判据与 `.gitattributes` 一致 —— `git ls-files --eol` 给出的索引态（`i/`）
与工作区态（`w/`）都必须是 `lf`；`none`（自动识别为二进制）与 `-text`（显式二进制）放行。

---

## 复杂度（`check_complexity.py`）

三条规则一起管，缺一条就漏一类退化：

1. **绝对上限**：任何函数不得越过阈值（后端圈复杂度、前端认知复杂度）。只看全局最大值，
   挡不住「一个 8 分函数慢慢长到 10 分」。
2. **逐文件棘轮**：每个文件的最高复杂度只允许比基线低，于是「本来 5 分的文件涨到 9 分」
   也会被拦下。
3. **PR 级 diff 判定**：本次改动触及的函数必须低于 `new_code_*` 阈值。存量再复杂的函数
   也不追责（改一行注释不该逼人重构整个函数），但新写的代码一开始就得干净。

**前端为什么用 `sonarjs/cognitive-complexity` 而不是 ESLint 自带的 `complexity`**：
后者把 JSX 里线性罗列的 `&&` / 三元按分支计分，「按状态渲染几种界面」这种最正常的写法
反而超标；前者按**嵌套深度**计分，线性罗列不加分 —— 正是要拦的形态。

**前端基线按文件、后端按函数.** sonarjs 的消息里只有行号没有函数名，用行号当标识时
上游动一行就会让整份基线失效；后端有 radon 的函数名，可以精确到函数。

**探测用的 ESLint 配置必须带 typescript-eslint 的 parser**：默认 espree 解析不了 TS 标注，
整批文件会变成解析错误、结果全空。脚本运行时写临时配置、`finally` 删除。

---

## 可维护性指数（`check_maintainability.py` / `maintainability.py`）

结构 MI 用 `mi_compute(volume, complexity, sloc, comments=0)`：注释计 0 分。
radon 默认的注释加分最高 +50 分（注释占比约 11% 时），把 18 分的文件托到 29 分，
掩盖「文件太大」这个真实问题。口径与拆分判据见
[SPEC-0029](../specs/0029-maintainability-index-and-hard-comment-removal.md)。

两处由 CI 实测倒逼的细节：

- **浮点漂移容忍 0.1**：radon 的 Halstead / MI 在 Linux 与 Windows 上给出微小差异，
  不留容忍会出跨平台假阳性。
- **写盘显式 `newline="\n"`**：`Path.write_text` 在 Windows 默认 CRLF，会把基线文件
  写坏 `check_line_endings.py`。

**单类方法数只报告、存量豁免.** `method_limit_exempt` 只登记尚未拆完的 2 个类
（`WorkspaceService` 29、`RunRecorder` 26），新增类超过 20 直接失败；存量类拆分后
必须从豁免里删。`CapabilityService` 已由 SPEC-0029 Phase D1 从 45 个方法降到 21 个
（门面 + `store` / `spec` / `probe` / `catalog` / `lifecycle` / `installer` 六个协作者），
`SandboxManager` 已由 D2 从 41 个方法降到 13 个（门面 + `resolver` / `creation` /
`pool` / `status` / `failures` / `probes` 六个协作者），两者的豁免项均已删除。

---

## 非契约注释（`check_comments.py` / `web_comments.cjs`）

按**存量棘轮**接入：Phase B2 / B3 尚未删完，首日零容忍会让 CI 从接入那刻起就红。
新文件必须零命中，存量只能减少，`--write-baseline` 下调。口径见 SPEC-0028 / SPEC-0029。

实现细节：

- **Python**：`ast` 取 docstring（FastAPI 路由函数的 docstring 例外，会进 OpenAPI），
  `tokenize` 取 `#`（`noqa` / `type: ignore` / `pragma` 与 shebang 例外）。
  运行时字符串里的 `#` 不是 token，天然不计。
- **TypeScript**：`ts.createScanner` 逐 token 判定，避免正则把字符串与 JSX 文本里的
  `//` 算进去；导出声明上的 `/** */` 视为契约，但**只豁免 `/**` 开头的块** ——
  `// 解释` 紧贴 export 时也算 leading comment，按节点豁免会漏放。
- 指令先剥注释符再比对（`// @vitest-environment` 的 token 文本含 `//`）。
- 缺 `web/node_modules/typescript` 时：全仓扫描（CI）失败，暂存态（pre-commit）降级为 skip
  并打印提示 —— 秒级钩子不该因为没装前端依赖而拦提交。

---

## 架构（`check_architecture.py` / `check_cohesion.py` / `arch_metrics.py`）

**阈值有两份、职责不同**：`config/architecture.yaml` 的 `limits` 是**最终目标**（迁移期
可能尚未达到）；`config/arch-baseline.json` 是**当前基线**，只允许向目标方向变化（棘轮）。
因此每个迁移 PR 都能通过，但任何让指标变差的改动都会失败；`--write-baseline` 在迁移完成后
手动下调。

**`arch_metrics` 只读源码，不 import、不执行业务代码**，所以任意阶段可跑。两条共享
`check_architecture` 与 `check_cohesion`，保证同一指标只有一份算法。口径：

- 顶级模块 = `src/devops_agent/<name>`；深导入 = 跨顶级模块且路径深度 ≥3 的绝对 import；
- 公共符号 = 文件顶层不以 `_` 开头的 def / class / 赋值目标；
- 碎片文件 = 物理行数 <60 的非 `__init__` `.py`（`__init__.py` 是包结构，另看公共面）；
- 模块直接依赖数排除组合根（`gateway` / `app`）—— 它们本就依赖全部模块，纳入后
  `max_module_deps ≤ 8` 永远无法满足。

**两条方向相反的棘轮.** `max_module_deps` / 深导入 / 框架表面 / Store 收口是「越低越好」，
当前值大于基线即失败；公共面覆盖率是「越高越好」，当前值小于基线即失败。子包扇出是
可配置键集，不能写死在 `_LOWER_IS_BETTER` 里。

**表归属只认写语句**：门禁关心「谁改这张表」，读没有归属问题；仓储自身是表的实现方，
不是业务写方。跨模块写表且未登记例外的调用失败，**例外不再命中时必须删掉**，否则例外
清单会永久漂移。

**组合根不参与 D3**：它需要 import 各模块的内部适配器来装配，跨模块 import 命中
`__all__` 的规则只约束业务模块之间。

**`__init__.py` / `__main__.py` 不计碎片**：包结构与进程入口不是可合并的碎片
（见 SPEC-0028）。拥有持久化适配器的模块（storage / telemetry）本身是 Store，
不纳入「一个模块一个入口」的棘轮，否则指标只会惩罚适配器层。

**T arjan 用迭代版**：避免深目录触发递归上限。「只有 import / `__all__` / 空 docstring
的文件」视为纯转发，`--show-suggestions` 时建议合并。

---

## 文件行数（`check_file_size.py`）

阈值唯一来源 `config/gates.yaml`：软线 800 只提示；硬线 1200 超过即失败，除非在
`config/size-baseline.json` 登记豁免（登记即上限，只能下降）；前端 `max_lines: 500`。
允许 800–1200 行的内聚文件是 ADR-0007 对「500 行硬限」的替代：质量由公开符号 / 导入边
门禁把关，而不是按行数机械拆分。

---

## 配置单一来源（`check_config_metadata.py` / `check_baseline_duplicates.py`）

**`check_config_metadata`**：SPEC-0027 把配置收敛成一张注册表后仍有三处「同一件事写两遍」
的历史残留 —— 注册表的 `MODELS` 与 `model_cls`、`bounds.py` 的 `EDITABLE` 与 `BOUNDS`、
「在某处声明、别处抄走」的孤儿常量。它们不会立刻出错，但新增配置键时漏改一处，就会出现
「面板列了但不校验」或「能改但界面没有」这类难查的不一致。只检查当前仓库真实存在的重复，
不做泛化静态分析：门禁必须几秒跑完，失败信息直接指向要改的那一行。

**`check_baseline_duplicates`**：ADR-0005 §2 规定「默认值只在代码里」，但历史上只删了
health/input/memory/gateway 四份同值 yaml，`workspaces.yaml` 与 `capability.yaml` 的同值项
一直留着 —— 代码改了默认值、yaml 没改，同一键就有两个值。`policy.yaml` 是例外（安全域
知识，必须可评审、可 diff）；`model.yaml` 也不参与：它是**部署基线**，里面的 `null` 是
「交给供应商默认」的显式意图声明，而窗口、tokenizer 族这些值本就是部署者刻意选定的。
门禁只报告**运行期**域的同值项。

---

## 环境变量（`check_env_reads.py`）

做成 AST 门禁而不是 Code Review 约定：`os.environ.get` 写起来太顺手，一次「先读一下」
就会绕过声明、类型解析、非法值统计与脱敏。除 `devops_agent/config/`（Broker 必须读
`os.environ`）外，出现 `os.environ` / `os.getenv` 即失败。动态名（provider 的 `env:NAME`）
走 Broker 的 `env_dynamic`，不构成例外。

---

## Python 规范（`check_python_standards.py`）

把 `skills/.seed/python-architect` 里**机械可判定**的规则落成检查：判断题（DTO 该不该
frozen、依赖该不该注入）仍靠人工评审。检测范围是 `src/devops_agent/**`；`tests/`
不查 —— skill 自己说测试目录要放宽（ANN / D / S101 / PLR2004 / SLF001），对测试套用
业务规范只会刷噪音。

**版本前提**：CI 跑 Python 3.11，skill 面向 3.14。3.14 独有写法（PEP 649 延迟注解、
PEP 758 无括号 except）只作提示；3.11 起可用的（`StrEnum` / `TaskGroup` / `X | None`）
才是硬规则。`@override` 在 3.12+ 才可用，所以「有 `type: ignore[override]` 但没
`@override`」只作提示；升级后可替换。

**两处刻意不报**：`asyncio.gather(..., return_exceptions=True)` 是「收集全部失败」的语义
（TaskGroup 故意不支持它，永远抛 `ExceptionGroup`）；不带它的 gather 才是反模式 ——
首个异常抛出后其余任务既不被取消也不被等待，协程泄漏。位置参数默认值只对应尾部一段，
`zip(strict=False)` 长度不等是正常的。

---

## 凭据（`check_secrets.py`）

**为什么复用 `devops_agent.security.redaction`**：运行时认为「这是凭据」的东西，提交时
也会被拦下；第三方扫描器用另一套规则，会出现「CI 说没事、运行时却脱敏了」的分家。

三个刻意的取舍：只扫已跟踪文件（`workspace/`、`.env` 不在版本控制里）；熵兜底不算凭据
（`PROFILE_INPUT` 的熵启发式会把 `vault.PLACEHOLDER` 这类标识符当凭据，全仓 78 处噪声），
只认形状明确的规则；`tests/`、`eval/`、`docs/`、`skills/`、`.github/` 放行 ——
那里的 CANARY / EXAMPLE 是脱敏规则的测试用例，不是泄漏。

**暂存态只看新增行**（`--unified=0` 的 `+` 行）：存量行进入版本控制时已被上一次提交检查过，
重复报只会让门禁变成噪音。

---

## 依赖漏洞（`check_dependencies.py`）

**为什么用基线而不是零容忍**：依赖漏洞不是「零容忍」的事故 —— 有些没有修复版本，有些
修复要跨大版本。现在两侧都有已知漏洞，一刀切「有洞就红」会让 CI 永远红，于是没人看。
规则：基线里的放行，基线外的新增阻断；基线每条写明「为什么现在不能修」。

两侧的坑：`pip-audit` 不带参数会扫整个环境，把 `pip`/`setuptools` 自身漏洞算进来
（实测 15 条全是这两个），所以脚本只喂它从 `uv.lock` 导出的依赖清单
（`uv export --frozen --no-emit-project --no-hashes`）；`--no-deps` 关掉
pip-audit 自己起临时环境重解析，`--disable-pip` 让扫描器可以装在精简的 `.audit-venv`。
`npm audit` 在 npmmirror 镜像上返回 `NOT_IMPLEMENTED`，所以显式指向 `registry.npmjs.org`。

**工具没跑成 ≠ 没有漏洞**：工具缺失 / 输出不可解析必须抛错而不是返回空列表，
否则漏装 pip-audit 的机器会一直绿（`npm` 不在 PATH 时同理，脚本用 `shutil.which`
显式报错）。`pip-audit` 找不到漏洞时也返回非零且输出为空 ——
那是「通过」。stdout 与 stderr 必须分开：两者都会在 stderr 里写提示，拼在一起 JSON 就解析不了。
`via` 里字符串是「指向另一个包」，真正的公告在那个包名下，只有带 `url` 的对象才是公告本身。

---

## 遗留门面（`check_legacy_imports.py`）

门面删除后 import 会自然失败，但同名文件仍可能被重新加回。扫描真正参与构建的目录，
历史文档不在范围内。匹配的是**旧门面 import 的结尾片段**：新路径不会命中
（例如 `store/state`、`traceData/*`），所以需要把 `../api/stream` 归一化成 `api/stream`
再按尾部匹配。

---

## 门禁执行器（`check_gates.py`）

**超时**：工具挂死时宁可失败也不要被平台强杀 —— 强杀的日志只有一句「job 超时」，
看不出是哪个工具卡住。静态工具 120s 足够；pytest 与 mutmut 要跑多轮，单独放宽到 300s。
超时走与「不达标」相同的失败路径（打印门禁名并返回 1），不向上抛栈：CI 日志里一行诊断
比 traceback 更好定位。`TimeoutExpired` 自带信息只有命令行，转成带 label 的异常。

**百分比截断而非四舍五入**：四舍五入会把 79.96% 印成 `80.0% < 80%`，读起来像门禁算错；
截断后显示值永远不高于真实值，与「宁严勿松」一致。**变异得分向下取整**同理：round 的
银行家舍入会把 71.5 变成 72，让本该卡住的分数通过。

**比较式的方向要和门禁语义一致**：「不低于阈值」失败行写 `<`，「不超过阈值」写 `>`，
否则日志看起来自相矛盾。

**pytest 并行**：全量 1500+ 用例串行要两分半，`pytest-xdist` 分发后墙钟降到 1/3 以内。
用例只共享 `tmp_path` 级别的隔离（`tests/conftest.py` 把配置库与评测库指到 tmp），
没有写仓库固定路径的用例，按进程分发是安全的。`DEVOPS_GATE_PYTEST_WORKERS` 可指定
进程数（`0` = 串行，便于排查并行问题）。

**变异测试的坑**：mutmut 3.x 删掉了 `--paths-to-mutate`，路径改从 `pyproject.toml` 的
`[tool.mutmut]` 读；旧写法在 3.x 上直接报 `No such option`，这条门禁此前根本跑不起来。
也因此在 CI/nightly 里默认不跑（全量以小时计，超出夜间预算）。

---

## 测试挑选（`select_tests.py` / `run_affected_tests.py`）

**为什么挑子集**：全量 pytest 两分半，放进 pre-push 会让每次推送都付这个成本 ——
那等于没有门禁（人会开始 `--no-verify`）。挑子集把常态压到几秒，只有「改了什么会影响
全局」时才回退全量。

**判据是文件级导入图而不是模块名**：一个测试如果（直接或间接）import 了被改的文件，
它就可能失效。文件级比模块级精确得多 —— 改 `input/pipeline/detect.py` 只会命中真正
import 它的测试，而不是整个 `input` 包的下游。

**三档回退，宁可多跑不可漏跑**：改动落在 `src/**` → 导入图命中的测试；落在 `tests/**`
→ 被改的测试文件本身；其它 → 若可能影响 Python 行为就全量，否则跳过。「可能影响」的
口径写死在 `AFFECTS_PYTHON`：`pyproject.toml`、CI 配置、门禁脚本的影响面无法从导入图
推出，必须全量。`config/` 里的**门禁基线**（阈值与豁免表）产品代码不读，改了不必全量。

**相对 import 必须解析**：`input/pipeline/__init__.py` 逐个 re-export 子模块，不解析
`from . import x` 的话导入图就断了，改 `detect.py` 会一个测试都命中不了。

**`ALWAYS_RUN`**：这些用例扫全仓源码树，断言的是「仓库整体性质」，不依赖任何单个模块 ——
导入图看不见它们，改任何文件都得过。

**门禁脚本的测试映射靠命名**：测试用 `importlib` 按路径加载脚本，导入图看不见这层关系；
脚本名加 `test_` 前缀就是它的测试。

**「挑不出」必须显式表达成 `all`**：当成「不用跑」会让门禁静默放行；基准分支不存在时
没法判断改动范围，必须全量。

---

## 本地钩子（`install_hooks.py`）

钩子在仓库内的 `.githooks/`，但 git 默认只看 `.git/hooks/`；改 `core.hooksPath` 是
**仓库级**设置（不是全局），每个克隆都要执行一次 —— 让每个 Agent / 开发者手敲一遍
`git config` 是漏装的最好方法。脚本同时检查钩子脚本状态；Windows 上 git 按内容判断
可执行位缺失（Git for Windows 会报 permission denied），所以不做 chmod 判断，交给钩子里的
`sh` 调用。

---

## 架构演化观测（`check_architecture_evolution.py`）

静态依赖图回答「现在长什么样」，**变更耦合**回答「哪些模块总是一起动」：总是同时被改的
两个模块，实际上是一个模块被切成了两半。**模块度**用 Louvain 在真实 import 图上划分社区，
与声明的 ring 对照 —— 不一致说明 ring 声明跟不上代码演化。

这个脚本**只报告、不拦 CI**：数字本身不说明「该改什么」，硬拦会稀释门禁信号强度。
进夜间任务。Louvain 局部移动的轮数有上限：模块度增益可能让两个节点来回换社区（震荡），
加上限保证脚本一定终止 —— 一次性体检脚本不值得冒挂死的风险。增益判据是标准形式
「连到社区的边占比 − 社区的度占比」，只并入净增益为正的社区。

---

## 误报密钥审计（`audit_false_secrets.py`）

旧的高熵兜底把 Python 标识符当成凭据登记进保险箱（`source=output`），同一批规则还把
它们替换进了模型上下文。规则已修（SPEC-0015 §3），但库里已躺着这些条目 —— 它们会让
占位符注入把标识符当明文回填。判定：解密后按现行形状闸复核，`source=output` 且不再像
凭据的条目即为可疑。删除不可逆，所以默认 dry-run；`--purge` 也要求逐条键入 `y` 确认，
输入 `all` 才批量删除。
