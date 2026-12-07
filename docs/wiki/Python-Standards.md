# Python 规范检测报告（python-architect）

- 依据：`skills/.seed/python-architect/SKILL.md`（ralvaskills `python-architect` v1.5.1）
- 检测工具：`scripts/check_python_standards.py`（AST 静态检查）
- 范围：`src/devops_agent/**`，**285 个文件**
- 本机：`E:/CODE/Agent/devops-agent/.venv` 为 Python 3.12（`python -V` 自查）；
  CI：Python 3.11（`requires-python = ">=3.11"`）；skill 面向 3.14，版本差异见 §4

## 1. 结论

| 级别 | 数量 | 含义 |
|---|---|---|
| error | **0** | 硬性违规，CI 门禁（`--strict`）会拦下 |
| warning | 10 | 值得改，但每处都需要判断上下文 |
| info | 41 | 建议项，多数是**有意偏离**（见 §3） |

硬性规则（旧式 typing、裸 `except`、可变默认值、异常未链式、`finally` 里
`return`/`break`/`continue`、`unittest`）**一条未犯**。

复跑：

```bash
python scripts/check_python_standards.py            # 报告
python scripts/check_python_standards.py --strict   # CI 用：有 error 即失败
python scripts/check_python_standards.py --rule PY006 --json
```

## 2. warning：10 处，逐条判定

### 2.1 PY006 `asyncio.gather` → `asyncio.TaskGroup`（3 处，**真实问题**）

| 位置 | 判定 |
|---|---|
| `evaluation/grade.py:441` | **真实问题**：4 个分组并发判分，首个异常抛出后其余 3 个任务既不被取消也不被等待 → 协程泄漏，且部分判分结果被丢弃 |
| `evaluation/run.py:91` | **真实问题**：并发 worker 池同理；一个 case 失败后其余 worker 继续跑并写 trace |
| `model/catalog/discover.py:227` | **真实问题**：多网关并发发现，一个网关抛异常会让其余发现任务悬空 |

改法：`asyncio.TaskGroup`（3.11+）会在首个异常时取消同组任务并抛
`ExceptionGroup`。注意**异常形状会变**（`ExceptionGroup` 而不是原始异常），
调用方需要 `except*` 或显式解包。

### 2.2 PY007 `os.path.*` → `pathlib`（7 处，3 处真实 / 4 处有意偏离）

| 位置 | 判定 |
|---|---|
| `workspace/git.py:259,261` | **真实问题**：`os.walk` 产出字符串路径，`os.path.join` 再拼一次；改成 `Path(dirpath) / name` 即可 |
| `tooling/guard.py:49` | **可改**：`os.path.realpath` 换成 `Path(...).resolve()`（注意 `resolve()` 对不存在路径的语义与 `realpath` 相同） |
| `permission/paths.py:71` | **有意偏离**：`os.path.expanduser` 展开用户传入的 `~`；该模块刻意在**字符串层**做归一化（手动把 `\` 换成 `/`，让 Windows 路径与容器内 POSIX 路径同一套逻辑），换成 `Path` 会丢掉这层手工归一化 |
| `permission/paths.py:82,112` | **有意偏离**：同上，`os.path.realpath` 之后继续走字符串归一化 |
| `workspace/paths.py:120` | **有意偏离**：容器内路径是 POSIX 形态，`os.path.normpath` 在 Windows 上会按 `\` 分隔，恰恰不能用 `Path` |

### 2.3 不再报的：PY006 的 `return_exceptions=True`

`asyncio.gather(..., return_exceptions=True)` 有两处
（`conversation/application/sse.py`、`model/catalog/aggregate.py`），是**刻意的
「收集全部失败」语义** —— TaskGroup 故意不支持它（永远抛 `ExceptionGroup`）。
因此检测规则已收紧为「只报不带 `return_exceptions=True` 的 gather」，
避免把正确写法判成违规。

## 3. info：41 处，绝大多数是有意偏离

### 3.1 PY011 dataclass 缺 `frozen` / `slots`（39 处）

本仓库的 dataclass 多数是**有状态的可变容器**（`AppState`、`SessionRegistry`、
`Snapshot`、`DbLayer`、能力模型…），`frozen=True` 会直接破坏它们。skill 的建议
针对的是「DTO 与值对象」，不是所有 dataclass —— 这是**规则适用范围**的差异，
不是代码缺陷。

真正值得看的只有「本该是值对象却没 frozen」的那几处（例如
`capability/models.py` 里表示一个能力描述的结构体）。逐个判断成本高于收益，
因此保持 info 级，不设门禁。

### 3.2 PY016 `type: ignore[override]`（2 处）

`security/middleware.py:173`、`tooling/guard.py:61` 覆盖了框架基类方法。skill
要求用 `@override`（`typing.override`，**3.12+**），而本仓库 CI 跑 3.11，该装饰器
尚不可用。升级到 3.12+ 后可替换，现阶段保持 info。

## 4. 版本前提

skill 面向 **Python 3.14**，本仓库 CI 跑 **3.11**。因此：

- **只作提示、不判违规**：PEP 649 延迟注解（`annotationlib`）、PEP 758 无括号
  `except`、PEP 765 `finally` 语义变更（该条本身仍作为 error 检查，因为它是
  「现在就该避免」的反模式）；
- **3.11 起可用即生效**：`StrEnum` / `IntEnum`（PY010）、`asyncio.TaskGroup`
  （PY006）、`X | None`（PY001）、`typing.override`（3.12，PY016 仅提示）。

## 5. 检测器自身的边界

诚实说明这套检查**看不到什么**：

- skill 里大量规则是判断题（DTO 该不该 frozen、依赖该不该注入、这个形状该不该用
  dataclass 而非 `dict[str, Any]`），静态检查判不了；
- PY012（覆盖方法缺 `@override`）只在**同文件内**有基类时命中；跨模块继承框架
  基类的情况由 PY016 的注释规则近似覆盖；
- 规则集是 skill 里**可机械判定**的子集，不是全部 16 节。

检测器自身有 22 条自检（`tests/unit/test_python_standards_checker.py`）：每条规则
至少一个「应该命中」的样例，外加一个「合规写法不命中」的样例 —— 否则它会变成
噪音源，久了没人看。
