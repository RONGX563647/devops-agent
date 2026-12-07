# 测试口径与失败矩阵

本页承接从 `tests/**` 删除的 docstring 与行内注释（SPEC-0029 Phase B2）：
用例测试什么、为什么存在、对应哪次真实事故。**测试文件本身不再写注释** ——
用例名负责「事实 + 条件」，断言的意图靠名字与夹具表达，长论证留在这里。

约定：`test_<事实>_<条件>`；一个用例只钉一条不变量；替身类以 `_` 开头。
`tests/unit` 不连真实模型与远端，`tests/integration` 需显式配置才跑（未跑即 **NOT RUN**，
不是 PASS 也不失败）。

---

## 1. 按模块：每个文件钉住什么

| 文件 | 钉住的不变量 |
|---|---|
| `unit/test_app_container.py` | `install` 共用：app.state 是强类型状态；构造期即 ready（`TestClient` 不跑 lifespan）；`sandbox_pending` 字段名保留但底层只有一份 Readiness |
| `unit/test_app_entry.py` | 三条入口契约在**同一个**子进程里验证（每个子进程重新 import 应用约 4 秒，三者验的是同一份入口语义）；`import` 不构造应用，`app` 惰性且唯一 |
| `unit/test_app_lifecycle.py` | 远端晚起/被重启/被回收由后台恢复，不要求人点重试；重试要连 `sandbox_error` 一起清；关闭阶段能取消阻塞中的后台 task |
| `unit/test_app_routes.py` | 同一 path+method 只注册一次；`_included` 按 FastAPI 包装对象的列表位置取注册顺序 |
| `unit/test_arch_metrics.py` | 架构度量脚本的口径（子包扇出 / 框架表面 / 仓储写表解析），用临时源码树验证 —— 门禁脚本自己错了不能一直绿灯 |
| `unit/test_attachments.py` | 文件名归一、正文抽取、落盘与过期清理；不可信输入（zip bomb、坏 OOXML）降级而不抛 |
| `unit/test_capability_*.py` | 能力域：三重闸门、绑定优先级、探测失败、数量上限（SPEC-0024 §9）；MCP 工具命名空间与读写标注；技能导入 frontmatter / zip-slip / 落盘（§5.4）；链接导入 SSRF 拦截 |
| `unit/test_catalog_backend.py` | 工具 backend 注入与 `tool_cwd` 透传；远端 backend 必须用容器路径与容器内解释器 |
| `unit/test_check_comments.py` | 注释门禁自身：指令放行、解释性注释失败、路由 docstring 例外、棘轮增长/下降、TS 扫描器与 JSX 文本 |
| `unit/test_check_gates.py` | 门禁执行器：阈值读取、变异得分向下取整、失败文案、超时处理；`_repo_root` 用「既有 scripts/ 又有 src/」的祖先（mutmut 会把源码复制到 `mutants/`，`parents[2]` 在那里没有 scripts/） |
| `unit/test_check_maintainability.py` | 结构 MI 口径（comments=0）、0.1 浮点容忍、基线只能上升、方法数豁免 |
| `unit/test_check_secrets.py` | 凭据形状：真凭据被抓、占位形态放行、暂存态只看新增行。门禁价值全在「不误杀」—— 与运行时同一套规则 |
| `unit/test_compression.py` | 压缩可观测性：START 带压缩前 token、END 带压缩后 token 与摘要长度；未达阈值时 `compressed=False`（前端据此不画空记录） |
| `unit/test_config.py` | 配置加载：默认值、env 覆盖、按域 `max_iters`、非法值校验；policy.yaml 只剩 confirm 段 |
| `unit/test_config_api.py` / `test_config_doctor_api.py` | 配置中心端点：域清单、快照、增量写、409、只读域、导出、审计；doctor / tree / env / resolved |
| `unit/test_config_environment.py` | env Broker：统一解析、声明完备、非法值可见、密钥脱敏；`env:NAME` 动态名只能走 Broker |
| `unit/test_config_registry.py` | 每个键都能回答「值 / 来源 / 存储 / 生效时机 / 谁能写」；注册表叶子集合必须等于存储层键集合 |
| `unit/test_config_runtime_hardening.py` | 坏库不拦启动、写事务版本单调、失败可见、边界清理 —— 六条都对应实测故障，见 §3 |
| `unit/test_config_store.py` | 四层合流：只存差异、env 压过库、写失败/越界/拼错键必须报错；dict 子键合法、热加载即时生效 |
| `unit/test_config_default_paths.py` | 默认配置库与配置目录落在仓库根（`parents[3]` 重构成 `config/store/` 时偏过一位） |
| `unit/test_confirm_protocol.py` | 确认协议：挂起载荷写读闭环、脏数据容忍、无 `model_dump` 的事件也不丢 `tool_calls` |
| `unit/test_context_api.py` | 上下文接口：轨迹第 0 步是模型动手前手里真正有的东西；注册清单 ⊆ 声明清单；token 估算与实测同量级 |
| `unit/test_event_contract.py` | 投影满足 `contract.events` 字段组：golden 形状、`contract_error`、前端 handler 的 type ⊆ `EVENT_TYPES` |
| `unit/test_events_recorder.py` | 事件落库：annotation 透传、原生 pydantic 序列化、确认事件带工具名、一轮多次模型调用逐条落、span 配对与 seq、TTFT 与工具失败原因、REPLY_END 错误成为 run.error |
| `unit/test_execution_target.py` | local / docker / opensandbox 的路径与 shell 映射；后两者不是子类关系，必须单独分派 |
| `unit/test_gate_plan.py` | 门禁清单不悄悄失真：id 不重复、`local` 档位合法、暂存态真的只看已暂存文件；解释器优先主仓库 venv |
| `unit/test_gateway_contract.py` | 错误码有状态码且不重复；`RUN_DONE` 带齐四个用量字段；400/403/404/409 语义不混 |
| `unit/test_gateway_ending.py` | `decide_ending` 纯函数表驱动；计数不可得时的策略显式（默认 reject，可改 park） |
| `unit/test_gateway_input_prep.py` | 输入准备失败即退化：附件读不到、保险箱锁着、解析管线炸了都不让本轮对话失败 —— 每条降级分支都有用例 |
| `unit/test_gateway_ports.py` | 缺能力时的语义：Echo / 只实现 stream 的替身返回空列表、None、空 dict，不抛 AttributeError |
| `unit/test_gateway_settings.py` | 基线缺失时回落、env 在请求时读、policy.yaml 与 ConfirmPolicy 逐项相等 |
| `unit/test_governance_memory_eval.py` | 记忆/评测工厂传参（monkeypatch Mem0Middleware，不依赖异步客户端） |
| `unit/test_health*.py` | 健康分 v2 规则（扣分上限、步数预算、幂律衰减、先验收缩、缺证据置信度）；会话并发自述多 worker 可见 |
| `unit/test_input_pipeline.py` | 长中文段落线性时间（CPU 时间，阈值 5s）；远程抓取关闭是「没尝试」不是「失败」；够用即停；缺口写进 `PreparedInput.fallback` |
| `unit/test_input_sanitize.py` | 外部内容安全裁剪：script/注释不进材料、零宽与控制字符归零、注入只标记不删除、保头保尾、缺依赖降级 |
| `unit/test_memory_*.py` | 记忆各层：短期裁剪、预算五阶段、前缀缓存、快照、BM25 召回、写入候选、echo 去重、失败事件可见、policy 契约、token 精度。口径见 SPEC-0013/0016/0019 与 §3 的失败条目 |
| `unit/test_model_aggregate.py` | 跨网关聚合：并发取数、逐项降级、全部失败才报错 |
| `unit/test_model_catalog_*.py` | 能力发现/合并/注册：协议族、缓存、失败矩阵、四源优先级、模型名匹配、校准表、换模型跟随、URL 校验、零配置等价（A35 是硬约束） |
| `unit/test_model_config_*.py` | 模型参数端点与文件：三层覆盖、热替换、deferred、乐观并发、`model.local.yaml` 在 DB 之下、老 settings 首次读取迁移 |
| `unit/test_model_plan.py` | 参数、压缩比例与迭代/重试上限来自同一份 `ModelParams` |
| `unit/test_model_settings.py` | 优先级（会话 > 部署 > yaml > env > 框架默认）、来源标注、派生值只在后端算 |
| `unit/test_observability*, test_web_access_audit.py` | 存储层与 API：tmp_path 隔离；`runs.web_access` JSON 形状回答「这轮联网没有、为什么没抓」 |
| `unit/test_openjudge_*.py` | 题库/沙箱/规则/汇总全离线；判决语义（没跑裁判 ≠ 样本不足）；配置校验函数齐备；在线任务槽位与生命周期 |
| `unit/test_permission_*.py` | 权限：统一决策形状、档位→上下文/工具集映射、敏感路径三层防线、挂起与确认幂等、pending 归属、容器路径形状 |
| `unit/test_prompt_lint.py` | 四条规则各对应一个已证实缺陷；CLI 退出码；提示词与档位不漂移 |
| `unit/test_provider_*.py` | 网关写入口与密钥落地：校验、乐观锁、原子写、热加载、密钥只落 `.env`、形状判断与写入语义 |
| `unit/test_run_end_sync.py` | 回灌调度：远端沙箱 + 已绑定会话才调度；local/docker 不碰；断连也走 finally |
| `unit/test_runtime.py` | 编排工厂：提示词/工具/联网开关装配，全部用 MagicMock，不发真实模型请求 |
| `unit/test_sandbox_*.py` | 执行面：管理器的缓存/并发/降级/关闭/TTL；诊断三态；资产脚本与 Dockerfile 一致；未装配 manager 的兜底 |
| `unit/test_secret_*.py` / `test_secrets.py` | 凭据链路：输出侧捕获、注入穿透嵌套结构、回抹、保险箱加密落库、占位符回填 |
| `unit/test_select_tests.py` | 测试挑选器：导入图、相对 import、失败回退 —— 挑错会漏跑，比跑慢危险 |
| `unit/test_session_registry.py` | 会话隔离：实例复用、档位切换、DB 快照重建、LRU 回收；省略联网字段 = 部署默认 |
| `unit/test_stream_*.py` | SSE：禁缓冲头、心跳注释帧、帧顺序、上游异常冒泡、断连收尾 |
| `unit/test_subprocess_compat.py` | SelectorEventLoop 下 shell/glob/grep 可用；线程回落返回值带 `ok()`；进程级 patch 必须复原 |
| `unit/test_tool_preflight.py` / `test_tool_selection.py` | 工具外部依赖预检把 exit 127 翻译成「缺哪个可执行文件」；可用性清单是装配与尾部说明的唯一事实来源 |
| `unit/test_tools_boundary.py` | 六个工具的 backend 都锚定在 workdir；只读工具集不含写工具；shell 的 cwd 锁在传入目录 |
| `unit/test_turn_boundary_single_source.py` | 轮次边界只有一处实现，裁剪与召回共用 |
| `unit/test_web_fallback_note.py` | 降级文案：有缺口才提示，下一步取决于本轮是否授予 `web_search` |
| `unit/test_workspace_*.py` | 工作区：服务验收、CLI、网关、沙箱绑定/运行期/seed/回灌、工作树、会话看板、记忆。口径见 SPEC-0021/0026 与 §3 |
| `conftest.py` | 把本机运行态挡在测试之外：config.db 与 openjudge 库/覆盖层都指到 tmp |
| `unit/token_anchor.py` | token 基线按平台记录；线上锚点只在锚点平台可比 |
| `unit/sandbox_kit.py` | 本机替身沙箱：`exec_shell` 跑本机 `sh`，git/split/head 都是真的 |

---

## 2. 失败矩阵：每条用例背后的真实事故

| 现象 | 根因 | 钉在哪 |
|---|---|---|
| 沙箱建出空仓、`HEAD is not a commit` | bundle 只有 `refs/heads/<branch>` 没有 HEAD；老 git 退回 `master` | `test_seed_git_clone_pins_branch`：clone 必须带 `-b` |
| run 永远停在 running | 客户端断连时 `GeneratorExit` 不是 `Exception`，`except` 抓不到 | `test_stream_endpoint::test_client_disconnect_marks_run_finished`、`test_permission_endpoints::test_confirm_disconnect_marks_run_finished`：finally 兜底写终态；终态用 failed + 文案（`runs.status` 的 CHECK 不允许新值） |
| 「Grep 不传 path 就搜错地方」 | 漏传 backend 时框架新建 `LocalBackend(workdir=None)`，回落到部署目录 | `test_tools_boundary::test_every_tool_backend_is_anchored_at_workdir` |
| 提交时钩子突然不跑 | `git worktree add` 是链接工作树，`git -C <dest> config` 写的是源仓库共享的 `.git/config` | `test_workspace_worktree::test_worktree_does_not_disable_hooks_in_the_source_repo` |
| 召回注入一堆无关长条目 | overlap 的 `min(1, ·)` 在 4–5 次匹配处饱和，没有区分度 | `test_memory_bm25_recall::test_threshold_operating_point_beats_overlap`（两者 nDCG 都是 1.000，差别只在 precision） |
| 第 51 条以后永不召回（E-1） | `ORDER BY id DESC LIMIT 50` | `test_first_entry_survives_sixty_writes` |
| 阈值调参「改了没效果」 | SPEC 写 0.30 时 precision ≥0.8，本语料实测 0.727，0.35 才到 0.80 | `test_threshold_sweep_keeps_precision_high`：默认仍 0.30（召回优先），断言按实测写 |
| 联网按钮点了对模型输入毫无影响 | 只发 `enable_search` 只是授权，模型可以不用；prompt_tokens 3150 与不开时相同 | `test_runtime::test_build_chat_model_search_enabled`：必须同发 `forced_search`（4436 tokens） |
| `dir .github` 四档全被拒 | deny pattern 是裸子串 `" .git"` / `" .env"` | `test_engine_does_not_deny_names_that_only_start_with_a_sensitive_one` |
| 调度器在 mutmut 下收集失败 | 变异测试把源码复制进 `mutants/`，`parents[2]` 里没有 `scripts/` | `test_check_gates::_repo_root` 找同时含 scripts/ 与 src/ 的祖先 |
| 「选了可写还要问」 | workdir 没进 `working_directories`，框架按 `os.getcwd()` 判定 | `test_permission_profiles::test_workdir_is_registered_so_writes_count_as_in_workspace` |
| 40KB 中文要 20 秒（ADR-0011） | 检测是 O(n²) | `test_detect_on_long_chinese_input_is_linear`：用 CPU 时间而非墙钟（并行时墙钟会随机翻车），阈值 5s（线性约 0.07s） |
| 服务端没起却提示「检查镜像入口」 | SDK 把 httpx 连接错误包成 network error，未单独识别 | `test_sandbox_manager::test_opensandbox_unreachable_server_classified` |
| 只读档切出去前缀缓存失效被当成 bug | 只读档工具集本来就不含写工具，前缀必然不同 | `test_context_api::test_fingerprint_survives_profile_switch`：可写档之间一致，只读档不同 |
| 容器路径随进程启动盘符漂移 | `Path("/workspace").resolve()` 在 Windows 绑到当前盘根 | `test_permission_paths::test_container_workdir_keeps_its_shape` |
| Bash/Glob 报 `'ExecResult' object has no attribute 'ok'` | 手搓同形 dataclass 缺 `ok()` | `test_subprocess_compat::test_thread_fallback_returns_framework_exec_result` |
| 测试读完本机 openjudge 库后一批断言变红 | 健康分读最新评测批次；默认库在 `workspace/evals/openjudge.db` | `conftest::_isolate_openjudge_db` 与 `_isolate_config_db`：库与覆盖层都指 tmp |
| 框架升级后镜像构建期 ModuleNotFoundError | 镜像 `--no-deps` 装 agentscope，依赖清单是手抄的 | `test_sandbox_assets::test_gateway_requirements_matches_framework_base`：逐项等于已安装框架 |
| 给 pydantic 加 `extra="forbid"` 反而打坏老配置 | 存量 config.db 里残留键会让整份配置失效 | `test_memory_policy_contract::test_trigger_turns_is_gone` 用结构断言 |
| 远端 Glob 找不到文件 | `Glob` 按 `isinstance(backend, LocalBackend)` 选解释器与脚本路径 | `test_catalog_backend::_RemoteBackend` 必须不是 LocalBackend |
| 结清挂起后框架抛 `received no event` | `Agent._check_incoming_event` 数着未结调用 | `test_permission_endpoints::StuckRuntime` 照着抛，否则删掉结清代码测试也发现不了 |
| nightly C 赛道红、tool budget 被烧穿 | `auto` 档文案说能执行，但 `dont_ask` 把 ASK 转 DENY | `test_prompt_lint::test_execution_claims_match_the_engine` |
| 源码里的 `def` 被改成占位符 | 高熵兜底把标识符当凭据 | `test_redaction_repo_scan`、`test_secret_middleware::test_read_tool_source_code_is_byte_identical`（SPEC-0015 §3） |
| 配置库落到 `src/workspace/config.db` | `config_store/` 重构成 `config/store/` 后 `parents[3]` 偏一位 | `test_config_default_paths` |
| 存档会话「绑定后从未运行」被隐藏 | 会话看板时间取最近运行，未跑的应回落 `bound_at` | `test_workspace_session_board` |

---

## 3. 测试基础设施

- **隔离**：`conftest.py` 把 config.db、openjudge 库与用例覆盖层指到 `tmp_path`；
  需要真库的用例自己 `monkeypatch.setenv` 覆盖（如 `test_openjudge_online.py`）。
  不隔离时「我昨天跑过一次评测」会让断言变红，且报错指不到原因。
- **替身**：`sandbox_kit.py` 用本机 `sh` 当沙箱，git/split/head 都是真的 ——
  测的是真实分块拼接与分支行为，代价是依赖 PATH 里的 POSIX 工具。
  `token_anchor.py` 的基线按平台记录：系统提示词随平台变，线上锚点只在锚点平台可比。
- **async**：仓库未装异步测试插件，统一 `asyncio.run` 驱动。
- **SSE / 断连**：直接驱动生成器，`aclose()` 触发 `GeneratorExit`（只有 finally 能兜住）。
- **HTTP**：`TestClient` + 只挂被测路由的极小 app，不装配运行时 ——
  这些端点不该依赖模型凭据或会话注册表。
- **不连真实上游**：`httpx.MockTransport` 验「上游怎么说，我们怎么归类」；
  真实镜像/沙箱在 `tests/integration`，未配置即 skip。

---

## 4. SPEC 锚点（按测试文件）

docstring 里原有的 SPEC / 验收项编号在这里集中登记，便于从规格反查用例：

| 文件 | 锚点 |
|---|---|
| `tests/integration/test_opensandbox_contract.py` | SPEC-0026 |
| `tests/unit/test_capability_builtin.py` | SPEC-0025 |
| `tests/unit/test_capability_links.py` | SPEC-0025 |
| `tests/unit/test_capability_manager_tools.py` | SPEC-0025 |
| `tests/unit/test_capability_service.py` | SPEC-0024 |
| `tests/unit/test_capability_skills.py` | SPEC-0024 |
| `tests/unit/test_capability_tools.py` | SPEC-0024 |
| `tests/unit/test_input_sanitize.py` | SPEC-0012 |
| `tests/unit/test_memory_api.py` | SPEC-0013 |
| `tests/unit/test_memory_bm25_recall.py` | SPEC-0016；验收项 A29, A30, A31 |
| `tests/unit/test_memory_budget.py` | SPEC-0013 |
| `tests/unit/test_memory_budget_execution.py` | SPEC-0016；验收项 A25, A26, A28, A34 |
| `tests/unit/test_memory_candidate.py` | SPEC-0013 SPEC-0019；验收项 A23 |
| `tests/unit/test_memory_eval_harness.py` | SPEC-0014 |
| `tests/unit/test_memory_eval_metrics_gates.py` | SPEC-0014 |
| `tests/unit/test_memory_eval_runner_api.py` | SPEC-0014 |
| `tests/unit/test_memory_eval_suite.py` | SPEC-0014 |
| `tests/unit/test_memory_event_contract.py` | SPEC-0016；验收项 A34 |
| `tests/unit/test_memory_failure_events.py` | SPEC-0015 |
| `tests/unit/test_memory_middleware.py` | SPEC-0013；验收项 A18, A21, A22 |
| `tests/unit/test_memory_policy_contract.py` | SPEC-0013；验收项 A16, A17 |
| `tests/unit/test_memory_prefix_cache.py` | SPEC-0016；验收项 A27, A28 |
| `tests/unit/test_memory_short_term.py` | SPEC-0013 SPEC-0019 |
| `tests/unit/test_memory_snapshot.py` | SPEC-0013；验收项 A19, A20 |
| `tests/unit/test_memory_store.py` | SPEC-0013；验收项 A16 |
| `tests/unit/test_memory_summarize_write.py` | SPEC-0016；验收项 A32, A33 |
| `tests/unit/test_memory_token_precision.py` | SPEC-0016；验收项 A24 |
| `tests/unit/test_memory_tokens_calibration.py` | SPEC-0015 |
| `tests/unit/test_model_aggregate.py` | SPEC-0022 |
| `tests/unit/test_model_catalog_api.py` | 验收项 A39, A41, A46, A47 |
| `tests/unit/test_model_catalog_discover.py` | SPEC-0018；验收项 A36, A37, A43, A47 |
| `tests/unit/test_model_catalog_merge.py` | SPEC-0018；验收项 A35, A38, A39, A45 |
| `tests/unit/test_model_catalog_registry.py` | SPEC-0018；验收项 A35, A41, A42, A47 |
| `tests/unit/test_model_config_file.py` | SPEC-0027 |
| `tests/unit/test_openjudge_verdict.py` | SPEC-0008 |
| `tests/unit/test_opensandbox_contract.py` | SPEC-0026 |
| `tests/unit/test_provider_admin.py` | SPEC-0022 |
| `tests/unit/test_redaction_repo_scan.py` | SPEC-0015 |
| `tests/unit/test_run_end_sync.py` | SPEC-0026 |
| `tests/unit/test_secret_middleware.py` | SPEC-0015 |
| `tests/unit/test_turn_boundary_single_source.py` | SPEC-0015 |
| `tests/unit/test_web_access_audit.py` | SPEC-0012 |
| `tests/unit/test_web_fallback_note.py` | SPEC-0012 |
| `tests/unit/test_web_search_tool.py` | SPEC-0011 |
| `tests/unit/test_workspace_artifacts.py` | SPEC-0026 |
| `tests/unit/test_workspace_cli.py` | SPEC-0021 |
| `tests/unit/test_workspace_config.py` | SPEC-0021；验收项 A13 |
| `tests/unit/test_workspace_gateway.py` | SPEC-0021；验收项 A1, A2, A4, A5, A13, A14 |
| `tests/unit/test_workspace_git.py` | SPEC-0021；验收项 A3, A11 |
| `tests/unit/test_workspace_memory.py` | SPEC-0021；验收项 A7, A8, A9, A15 |
| `tests/unit/test_workspace_sandbox.py` | SPEC-0026 |
| `tests/unit/test_workspace_sandbox_api.py` | SPEC-0026 |
| `tests/unit/test_workspace_sandbox_runtime.py` | SPEC-0026 |
| `tests/unit/test_workspace_sandbox_seed.py` | SPEC-0026 |
| `tests/unit/test_workspace_service.py` | SPEC-0021；验收项 A1, A2, A4, A5, A11, A12, A14 |
| `tests/unit/test_workspace_session_board.py` | SPEC-0021 |
| `tests/unit/test_workspace_sessions.py` | SPEC-0021；验收项 A6 |
