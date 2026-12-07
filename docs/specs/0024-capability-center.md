# SPEC-0024：能力中心 —— Tool / MCP / Skill 的统一注册、启停与执行位置

- 状态：已实施（PR 见 §12）
- 日期：2026-11-29
- 基线：`main a295c83`
- 关系：SPEC-0010（权限单一事实源）、SPEC-0019（OpenSandbox 执行面）、SPEC-0021（工作区）、SPEC-0011/0012（联网与外部内容）、SPEC-0013（记忆）、ADR-0006（模块化单体）、ADR-0007（内聚与文件行数）
- 范围：新增 `src/devops_agent/capability/**`；改 `ports/`、`tooling/`、`conversation/runtime/`、`execution/`、`config/`、`storage/`、`app/main.py`、`config/architecture.yaml`、`web/src/workspace/**`、`web/src/pages/**`、`web/src/api/**`
- 触发来源：Agent 目前只有代码内置工具，没有 MCP / Skill 的注册、启停与执行位置选择；用户要求新增「能力」Tab，统一管理 tool / MCP / skill，并支持选择在 OpenSandbox 上运行，且**只有开启的能力才暴露给模型**。

## 1. 结论

新增一个**能力域**，把「有什么能力」「是否开启」「在哪里跑」拆成三张独立的事实，装配时再合并：

| 决策 | 内容 |
|---|---|
| D-1 | 新增 `capability` 模块（ring 2），拥有 `capabilities`、`capability_bindings`、`mcp_tools`、`capability_audit` 四张表；MCP / Skill 不再写进 `sandbox` 或 `tooling` 配置 |
| D-2 | 暴露给模型 = **三重闸门**：绑定开启 ∧ 探测就绪 ∧ 权限档位允许。任一不满足都不进工具清单、不进提示词 |
| D-3 | 执行位置是能力级属性：`local` / `opensandbox` / `auto`；`http/sse` 传输的 MCP 没有「跑在哪」的概念，UI 不展示该选项 |
| D-4 | Skill 复用 AgentScope 原生技能分区（`LocalWorkspace(skill_paths=...)`，`skills/.seed/` 约定），不另造一套提示词注入机制 |
| D-5 | MCP 通过 `CapabilityRunner` 端口接入：本地进程与沙箱进程是两个实现，能力域本身不 import agentscope / opensandbox |
| D-6 | 「开启」是一次事务：先探测（MCP `tools/list`、Skill 元数据校验），成功才落 `enabled=1`；失败保持关闭并回传错误码与原因 |
| D-7 | 前端在现有三组导航的「配置」组新增 `能力` tab，二级导航为 概览 / 工具 / MCP / 技能；会话内提供「本轮能力」浮层做会话级覆盖 |

生效判定（唯一公式，后端与前端共用）：

```
expose(capability, session) =
    binding.effective(session, capability) == on
    ∧ capability.health == "ready"
    ∧ permission_allows(capability, profile(session))
```

`binding.effective` 的优先级：`session` > `workspace`（P1）> `global`；缺省取 `global`。

## 2. 现状证据

| 编号 | 现象 | 位置 |
|---|---|---|
| E-1 | 源码中没有任何 MCP server 注册或 Skill 管理概念；`mcp` 只出现在 OpenSandbox 的 gateway 说明里 | `src/` 全局检索（`grep -rni "mcp" src`） |
| E-2 | 工具清单由代码常量与档位决定，端点只按 `profile` 过滤，没有「启停」维度 | `tooling/adapters/http.py:19`、`tooling/catalog.py` |
| E-3 | 工具集在装配期一次写死：只读四件套 + 写入两件套 | `conversation/runtime/assembly.py:263`、`contract/__init__.py:91` |
| E-4 | 权限档位是代码常量，且 `scope/net` 与工具集同源 | `permission/model.py:79-121` |
| E-5 | 本机执行面已支持 `skill_paths`，AgentScope 把 `<workdir>/skills` 当技能分区 | `execution/boundary.py:28-31`、`AGENTS.md:152-156` |
| E-6 | 执行目标只描述「六个内置工具用哪个 backend」，没有长驻进程/双向通道概念 | `execution/target.py:40-66`、`execution/manager.py` |
| E-7 | 沙箱配置只覆盖模式、镜像、网络与资源，没有能力放置字段 | `config/schema.py:235-277` |
| E-8 | 前端 tab 是固定七项，没有能力入口 | `web/src/workspace/Workspace.tsx:29-37` |
| E-9 | 配置中心有 8 个域，没有 capability 域 | `config/store/registry.py:57-124` |
| E-10 | README 已把「技能沉淀」列为未完成 Roadmap 第 5 项 | `README.md:660` |

结论：不是「缺一个页面」，而是缺一层**能力注册与解析**。页面只是这层事实的视图。

## 3. 目标与非目标

### 3.1 目标

1. 一个 Tab 内看清 Agent 当前「有哪些能力、是否开启、在哪里跑、为什么不可用」。
2. MCP server 可新增/编辑/删除/测试连接，发现其工具列表；支持 `stdio` 与 `http/sse`。
3. Skill 可导入、预览、启用/停用；指令型与带脚本型都支持，脚本始终经现有 Bash 工具执行。
4. 每个 MCP / Skill 可选择 `local` 或 `opensandbox`；选择沙箱后探测、文件落地、进程启动都在沙箱内完成。
5. **未开启的能力对模型完全不可见、不可调用**；关闭在下一轮装配生效，不中断进行中的轮次。
6. 会话级覆盖：同一个部署全局启用的能力，可以在单个会话里临时关掉（或反向打开，受全局上限约束）。
7. 所有增删改启停可审计；密钥只存引用，不出现在响应与日志中。

### 3.2 非目标

- 不做多用户 RBAC、组织级配额与 marketplace 计费。
- 不做 MCP server 的自动依赖安装（`npx` / `uvx` 由用户命令自行保证）。
- 不替换 AgentScope 的技能加载器，不自研 SKILL.md 解析协议。
- 不把内置六件套做成可删除；「工具」页对内置工具只读，只有 `web_search` 这类可选工具可启停。
- 不在本 SPEC 内做「按工具粒度逐次审批」；沿用现有档位 + 确认挂起。

## 4. 概念模型

### 4.1 实体

| 实体 | 关键字段 | 说明 |
|---|---|---|
| `Capability` | `id, kind(mcp\|skill), name, description, transport, placement, spec_json, enabled, health, last_error` | 一条注册记录；`spec_json` 只存非敏感配置 |
| `McpTool` | `capability_id, tool_name, description, input_schema, annotations` | 探测结果缓存；`annotations.readOnlyHint` 参与权限判定 |
| `CapabilityBinding` | `scope(global\|workspace\|session), scope_id, capability_id, enabled` | 覆盖关系；只存差异，不复制整条能力 |
| `CapabilityAudit` | `id, capability_id, action, actor, detail_json, at` | `create/update/probe/enable/disable/delete` |

`kind=mcp` 的 `transport` 取值：

- `stdio`：`command + args + env`，有进程，**有放置位置**。
- `http` / `sse`：`url + headers`，无进程，**放置位置固定为 `remote`**，UI 隐藏选择器。

`kind=skill` 的 `spec_json`：`entry`（默认 `SKILL.md`）、`source`（`upload` / `git` / `path`）、`file_manifest`、`required_tools`。

### 4.2 状态机

```
            enable + probe ok
[disabled] ───────────────────▶ [enabled / ready] ──disable──▶ [disabled]
    ▲                                   │
    │        enable + probe fail        │ probe fail（运行期）
    └────────────────────────────── [disabled / failed]
                                        ▼
                              [enabled / unhealthy]（仍不暴露）
```

- `enabled` 表示「用户意图开启」，`health` 表示「当下是否可用」；两者分开存，避免探测失败把用户意图抹掉。
- 只有 `enabled=1 ∧ health=ready` 才进入暴露集合。
- 删除是软删除（`deleted_at`），审计保留；存在绑定行时删除返回 409，要求先解绑。

### 4.3 不变量

| 编号 | 不变量 |
|---|---|
| I-1 | 未开启的能力不得出现在 `/tools/schema`、模型提示词、技能列表与任何发现接口中 |
| I-2 | 绕过清单直接调用未开启工具，必须返回 `403 capability_disabled`，而不是「工具不存在」的模糊错误 |
| I-3 | 开启前必须探测成功；探测失败不得落 `enabled=1` |
| I-4 | 关闭/删除在下一轮装配生效；已开始的 run 不中途移除工具 |
| I-5 | `placement=opensandbox` 且沙箱不可用时，能力保持不可用并回传 `capability_placement_unavailable`；**不静默回落到宿主**（`auto` 除外） |
| I-6 | 密钥只存 `vault://<name>` 引用，解析发生在 spawn 前一刻；响应、日志、审计只出现引用名 |
| I-7 | MCP 工具名必须命名空间化：`mcp__<server_slug>__<tool>`，冲突时拒绝注册而不是覆盖 |
| I-8 | 能力启用不越过权限档位：只读档看不到写型 MCP 工具，`auto` 档拒绝写型工具 |
| I-9 | 能力域不 import `agentscope` / `opensandbox` / `fastapi`（HTTP 适配器除外），执行细节走端口 |

## 5. 前端设计

### 5.1 信息架构

沿用 SPEC-0022 的三组导航，只加一项：

```
[对话] [轨迹]   |   [指标] [质量] [成本] [密钥]   |   [设置] [能力]
└──── 会话 ────┘       └──────── 观测 ────────┘       └── 配置 ──┘
```

`?tab=capabilities` 为深链；`Workspace.tsx` 的 `TABS` 增加 `{ key: 'capabilities', label: '能力', group: '配置' }`。

### 5.2 页面骨架

```
┌ 顶栏  [对话][轨迹] | [指标][质量][成本][密钥] | [设置][能力] ─────────────────┐
├───────────────┬────────────────────────────────┬───────────────────────────┤
│ 概览           │  [搜索…]            [+ 新增 MCP] │  详情：github-mcp          │
│ ● 工具  6      │ ┌────────────────────────────┐ │  状态  ● ready             │
│ ○ MCP   3      │ │ □ github-mcp               │ │  类型  stdio               │
│ ○ 技能  5      │ │   stdio · opensandbox      │ │  位置  opensandbox         │
│               │ │   ● ready · 12 个工具       │ │  工具  12（4 写 / 8 读）    │
│ 概览卡片       │ ├────────────────────────────┤ │  ─────────────────────    │
│ 启用 8 / 异常 2│ │ □ filesystem               │ │  [测试连接] [编辑] [删除]   │
│ 沙箱 3 / 本机 5│ │   stdio · local · ● ready  │ │  最近探测 2 分钟前          │
│               │ ├────────────────────────────┤ │  错误   —                  │
│               │ │ ○ sentry                   │ │  ─────────────────────    │
│               │ │   http · remote · failed   │ │  绑定：全局开 / 本会话关    │
│               │ └────────────────────────────┘ │  审计（最近 5 条）          │
└───────────────┴────────────────────────────────┴───────────────────────────┘
```

- 左栏是二级导航 + 概览计数，不做第三层菜单。
- 中栏是统一列表，行内只放「名称 / 传输 / 位置 / 健康 / 工具数」，点击进右栏详情。
- 右栏常驻详情，避免抽屉遮住列表；窄屏（<1100px）退化为列表 + 全屏详情。
- 「工具」页复用同一骨架，列表为内置工具，右栏显示档位矩阵与依赖状态（`rg` / `git`），没有新增/删除按钮。

### 5.3 新增 / 编辑 MCP

表单按传输条件渲染：

```
名称       [github-mcp            ]   (仅小写字母/数字/-，唯一)
描述       [GitHub 只读查询        ]
传输       (● stdio  ○ http  ○ sse)
── stdio 时 ───────────────────────────────
命令       [npx                  ]
参数       [ -y, @modelcontextprotocol/server-github ]  (chips，可增删)
环境变量   [ GITHUB_TOKEN = vault://github-token   ] [+]
执行位置   (● local  ○ opensandbox  ○ auto)
── http/sse 时 ────────────────────────────
URL        [https://mcp.example.com/sse]
请求头     [ Authorization = vault://sentry-token ]
────────────────────────────────────────────
[测试连接]   ← 探测中禁用保存；成功展示发现到的工具清单
[取消] [保存并启用]
```

交互规则：

1. 保存前必须「测试连接」成功；失败展示错误码与首行原因，不关闭表单。
2. `placement=opensandbox` 时，探测请求体带 `placement`，后端在沙箱内执行并回传 `sandbox_id` 与耗时。
3. `env` / `headers` 的值只接受明文或 `vault://`；检测到疑似密钥（`sk-`、`ghp_` 等）时提示改用保险箱。
4. `stdio` 且 `placement=local` 时，首次保存弹二次确认，明确「将在宿主启动该命令」。
5. 编辑已启用项时，保存后自动重新探测；探测失败保持旧的可用版本（乐观并发：`updated_at` 版本号）。

### 5.4 技能导入

- 三种来源：上传 zip、Git 仓库、服务器本地路径（受 `capability.allowed_skill_roots` 白名单限制，默认空 = 禁用路径导入）。
- 导入后先「预览」：名称、描述、`required_tools`、文件数、是否含可执行脚本；不自动启用。
- 含脚本的技能在启用前必须勾选「我理解脚本会以当前权限档位执行」。
- 文件清单与哈希展示在详情页；重新导入同 id 视为升级，旧版本保留在审计里。

### 5.5 会话内「本轮能力」

对话输入栏的权限选择器旁新增「能力」按钮，浮层列出：

```
本轮能力                         [管理全部 →]
☑ github-mcp     12 工具   沙箱
☑ code-review    技能      沙箱
☐ sentry         未开启     —
```

- 只展示当前会话「可用 + 被会话覆盖关闭」的项；全局关闭的不出现在这里。
- 切换写 `session` 绑定，**下一轮生效**；浮层顶部固定提示「下一轮生效」。
- 浮层不提供新增/编辑，避免把配置操作塞进对话流。

#### 5.5.1 实现记录（2026-12-06）：会话页「能力」视图

落地形态改为**会话页顶栏的第三个视图**（对话 / 轨迹 / 能力），不是对话输入栏的浮层：

- 浮层一行只放得下「开关 + 工具数」，回答不了「Grep 为什么一用就报错」「这个技能是谁导入的」。
  这两类问题恰恰是「我这一轮到底有什么」的核心，需要可展开的列表。
- ~~**只读**：启停 / 探测 / 导入仍归能力中心~~ —— 能力中心页面（`web/src/pages/Capabilities.tsx`）尚未实现，
  写接口在 API 层就绪却没有任何入口；只读视图因此只解决了一半问题（「少了什么」看得见，「怎么补上」没地方点）。
  2026-12-06 第二版补上了增删启停，见 §5.5.2。

数据源（四个 GET，均不写状态）：

| 区块 | 端点 | 为什么用它 |
|---|---|---|
| 工具 | `/api/tools/schema?profile=&session_id=` | 带 session 时后端已合并就绪的 MCP 工具，前端不再二次去重 |
| 依赖就绪 | `/api/tools/preflight` | 按工具名小写对齐；缺二进制标黄并给安装提示，解释「声明存在但一用就 127」 |
| 技能 / MCP | `/api/capabilities?session_id=` | 每项多一个 `effective`（本会话是否打开），与全局开关分开 |
| 未生效原因 | `/api/capabilities/effective?session_id=&profile=` | `hidden[].reason`：`disabled` / `unhealthy` / `permission`，翻成人话展示 |

实现文件：`web/src/types/capability.ts`、`web/src/api/capabilities.ts`、`web/src/workspace/CapabilityTab.tsx`；
`fetchToolSchemas` 增加可选 `session` 参数（既有调用点不动）。

降级：能力中心未装配（`capability_service_factory` 缺失 → 503）时，技能与 MCP 段显示「能力中心不可用」，
工具段照常可读 —— 内置工具不依赖能力域。

#### 5.5.2 实现记录（2026-12-06）：会话页的增删启停

第一版只读，用户能看到「这一轮没有 X」却无处可改。能力中心页面没有实现，写接口全在
API 层空转，于是把写操作落在同一个视图里——**改的入口挨着看的结论**，避免用户在两个
页面之间来回对照。

**添加（三段，对应三个端点，不合成一个万能表单）**

| 入口 | 端点 | 何时用 |
|---|---|---|
| MCP 表单 | `POST /api/capabilities` | stdio 起进程（command + args + env）或 http/sse（url + headers）；探测失败仍 201，卡片带 `last_error` 供改完重试 |
| 技能包 | `POST /api/capabilities/skills/import` | zip 上传（`source=upload`）或服务器路径（`source=path`，受 `allow_path_import` + `skill_roots` 白名单双重限制） |
| 链接安装 | `POST /api/capabilities/links/import` | `skill+https://…zip` / `mcp+https://…json`；MCP 配置可含多项，逐项回执，单项失败不冒充整体成功 |

MCP 表单只收结构性字段：`args` 一行一个不加引号，`env` / `headers` 是 `KEY=VALUE` 行
（值里可以有 `=`，按第一个切）。表单只做「必然失败」的预校验（名字为空 / stdio 缺命令 /
http 缺地址），配置对不对交给探测——前端猜不出一个 MCP 服务能不能起来。

**启停（两层，语义不同）**

- **全局开关**：卡片右上角 `role="switch"`，走 `POST /{id}/enable|disable`（`scope=global`）。
  `enable` 先探测、成功才落 `enabled=1`，因此是**悲观更新**：请求返回前 `aria-checked`
  不变，失败只 toast，不回滚出假状态。
- **会话覆盖**：卡片展开后「仅本会话关闭 / 打开」，走 `PUT /{id}/binding`
  （`scope=session, scope_id=<session>`），只改本会话，不动全局意图；
  已有覆盖时换成「恢复跟随全局」，走新增的 `DELETE /{id}/binding?scope=&scope_id=`。

**删除**：二次确认；先 `disable`（若还在启用）再 `DELETE`，用户不必自己记顺序。
内置能力没有删除入口（`capability_invalid`），只能停用。

**后端配套的两处修正**

1. 新增 `CapabilityService.clear_binding` + `DELETE /api/capabilities/{id}/binding`。
   此前只有 `set_binding(false)`，它 upsert 一条 `enabled=0` 而不删行，会话覆盖永远无法撤销。
2. `delete` 的「还在用」判定从**绑定行数**改为**活跃绑定**（全局 `enabled=1` 或任一
   `enabled=1` 的覆盖），并在删除前 `purge_bindings` 清掉 `enabled=0` 的残留。
   旧逻辑下，凡是被会话关过一次的能力都会永久 409，而用户没有任何接口能解开。

**文件与可访问性**

- `web/src/workspace/capabilities/CapabilityCard.tsx`（卡片 + 开关 + 删除）、
  `AddCapability.tsx`（三段表单）、`hooks.ts`（统一失效三组 key）、`errors.ts`（错误码 → 人话）。
- 折叠改成「展开按钮 + `aria-controls` 区域」，不再用 `<details>/<summary>`：`summary`
  里塞开关/按钮会让焦点与朗读都乱掉。
- 开关用 `aria-checked` + 可见 on/off 文案，`disabled` 期间 `cursor: progress`；
  表单每个输入都有 `<label for>`，提示用 `aria-describedby` 关联。

#### 5.5.3 实现记录（2026-12-06）：详情里放具体信息

第三版补齐「具体信息」。此前卡片展开只有描述、传输、工具数与最近探测——这些回答的是
「它是什么状态」，回答不了「它到底装了什么」：

- 技能：装在哪、有几个文件、SKILL.md 写了什么，全都看不见，报错时无从下手；
- MCP：只知道有 2 个工具，不知道启动命令是什么、要哪些环境变量、工具收什么参数。

**为什么不是把字段堆进列表**：`SKILL.md` 正文要读磁盘，列表端点每次启停都带着它没有道理。
新增 `CapabilityService.describe`，只有 `GET /api/capabilities/{id}` 走它；`get` 保持轻量，
启停 / 绑定这些写接口仍然复用它回包。

**详情形状**（在列表形状之上）：

| 字段 | 技能 | MCP |
|---|---|---|
| `detail.local_path` | 宿主目录（同时进 `spec`，前端不必两处取） | — |
| `detail.entry` / `content` / `content_truncated` | `SKILL.md` 原文，超 24 KB 截断并标记 | — |
| `detail.files[]` | `path` / `sha256` / `size`（`size` 读盘，读不到是 `null` 不是 0） | — |
| `detail.required_tools` / `has_scripts` / `source` | 导入时记下的依赖、脚本标记与来源 | — |
| `detail.command` / `args` / `url` | — | 启动方式（`url` 与 `command` 互斥） |
| `detail.env_keys` / `header_keys` | — | 只要过哪些变量与请求头，**值永远不出现** |
| `tools[].input_schema` | — | 工具入参（列表不返回，省体积） |

**两个边界**：

1. `entry` 来自 `spec`，可能被旧数据写坏。读之前 `resolve()` 并校验落在 `local_path` 内，
   越界一律返回空串——详情宁可显示「读不到」，也不能顺着 `../` 读到工作区之外。
2. 内置技能的 `file_manifest` 是空的（注册时没有 payload），此时现扫目录（上限 200 个文件、
   跳过符号链接），否则内置技能永远显示「0 个文件」。

**前端的取数时机**：卡片展开才 `useQuery(['capability-detail', id], enabled: open)`，
`staleTime` 交给默认值；写操作会把 `capability-detail` 一起失效，探测出新工具后详情不漏行。
详情请求失败时只降级这一块（给「详情读取失败 + 原因」），基础信息与探测/删除按钮照旧可用。

**可访问性**：文件清单是带 `scope="col"` 的表格 + `role="region"` 名称；`SKILL.md` 原文放在
`<pre>` 里保留换行，限高滚动而不是把整页撑开；凭据键带 `title` 说明「值保存在密钥库，界面不回显」，
避免用户以为界面把密钥吞了。

**文件**：后端 `capability/detail.py`（读盘、脱敏、截断，约 130 行）与 `service.describe` 分开——
`service.py` 的其余部分只跟数据库打交道，而这些函数要碰磁盘，且该文件已接近规模硬线；
前端 `workspace/capabilities/CapabilityDetail.tsx`（`SkillPanel` / `McpPanel` / `ToolList`），
`CapabilityCard` 只负责展开与拉取。

### 5.6 状态与反馈

| 状态 | 列表表现 | 详情表现 |
|---|---|---|
| `disabled` | 灰点、无工具数 | 「未启用」+ 启用按钮 |
| `enabled/ready` | 绿点、工具数 | 工具清单、最近探测、绑定 |
| `enabled/unhealthy` | 黄点、错误摘要 | 错误码 + 重试探测 + 最近一次成功时间 |

详情面板（§5.5.3）在三种状态之上补「具体信息」：技能的宿主目录 / 文件清单 / SKILL.md 原文，
MCP 的启动命令 / 凭据名 / 工具入参。
| `disabled/failed` | 灰点 + 红字原因 | 失败原因、编辑配置、重新探测 |
| 探测中 | 行内 spinner，禁用开关 | 按钮 loading，禁止重复提交 |

- 开关采用**悲观更新**：点击后进入 `pending`，探测成功才翻转；失败回滚并 toast。
- 所有异步请求用 TanStack Query，key：`['capabilities', kind]`、`['capability', id]`、`['capabilities','effective',sessionId]`。
- 空状态给出两条动作：「新增 MCP」与「导入技能」，不放大段说明。
- 可访问性：开关用 `role="switch"` + `aria-checked`，表单错误用 `aria-describedby` 关联；键盘可完成新增/启停。

### 5.7 组件与文件

```
web/src/pages/Capabilities.tsx              容器 + 二级导航 + query
web/src/workspace/capabilities/
  Overview.tsx        计数与分布
  ToolInventory.tsx   内置工具只读表
  McpList.tsx         列表 + 搜索
  McpForm.tsx         条件表单 + 探测
  SkillList.tsx       列表 + 导入入口
  SkillImport.tsx     上传/预览/确认
  CapabilityDetail.tsx 详情 + 绑定 + 审计
  PlacementBadge.tsx  local/opensandbox/auto/remote
  ProbeStatus.tsx     health + 原因
  SessionCapabilityMenu.tsx 对话浮层
web/src/api/capabilities.ts  请求与类型
web/src/types/capability.ts
```

`web/**` 单文件上限 500 行；实现前按 `AGENTS.md §3.8` 先走 modern-web-guidance 检索流程。

## 6. 后端设计

### 6.1 模块与依赖

```
capability/                 ring 2
  models.py                 实体与状态枚举（纯数据）
  store.py                  SQLite 读写（只经 storage 门面）
  service.py                CRUD + 绑定解析 + 暴露判定
  probe.py                  MCP / Skill 探测（依赖 runner 端口）
  placement.py              local/opensandbox/auto 解析
  adapters/http.py          路由（只由 app 挂载）
ports/
  capability_runner.py      spawn_stdio / materialize_skill / exec_check
execution/adapters/
  capability_runner.py      LocalRunner / SandboxRunner 两个实现
```

依赖方向：

- `capability` → `contract, config, ports, storage, security`（不依赖 `execution` / `tooling` / `conversation`）。
- `tooling` 增加对 `capability` 的依赖，用于合并工具 schema。
- `conversation` 增加对 `capability` 的依赖，用于装配 MCP 工具适配器与 `skill_paths`。
- `app` 按当前 `ExecutionTarget` 注入具体 `CapabilityRunner`；这是组合根唯一职责，不新增反向依赖。

`config/architecture.yaml` 同步登记模块、ring、表归属与 `max_module_deps` 基线；`.importlinter` 增加「capability 不依赖框架」规则。

### 6.2 端口

```python
class CapabilityRunner(Protocol):
    async def spawn_stdio(self, spec: StdioSpec) -> McpChannel: ...
    async def materialize_skill(self, skill: SkillFiles) -> MaterializedSkill: ...
    async def exec_check(self, argv: list[str], cwd: str) -> ProbeResult: ...
```

- `LocalRunner`：`asyncio.create_subprocess_exec`（`shell=False`），`cwd=workspace`，env 由保险箱解析后注入；进程组随会话关闭。
- `SandboxRunner`：经 `ExecutionTarget.backend` 在沙箱内落地文件与执行检查；`spawn_stdio` 依赖 O-2 的通道能力，未通过时抛 `capability_transport_unsupported`。
- 能力域只拿到「当前会话的 runner」，不接触 `SandboxManager`。

### 6.3 暴露解析

```python
def effective(session_id, profile) -> EffectiveCapabilities:
    rows = store.list_enabled_candidates()  # enabled=1 且未删除
    out = []
    for cap in rows:
        if not binding_on(cap.id, session_id):  # session > workspace > global
            continue
        if cap.health != "ready":
            continue
        if not permission_allows(cap, profile):  # 见 6.4
            continue
        out.append(cap)
    return EffectiveCapabilities(
        mcp_servers=[c for c in out if c.kind == "mcp"],
        skill_paths=[c.local_path for c in out if c.kind == "skill" and c.placement == "local"],
        sandbox_skills=[c for c in out if c.kind == "skill" and c.placement == "opensandbox"],
    )
```

装配点：

- `assembly.py` 把 `effective.mcp_servers` 交给 tooling 生成 `mcp__*` 工具适配器；
- `LocalWorkspace(skill_paths=effective.skill_paths)`；
- 沙箱会话在首轮前调用 `materialize_skill`，把文件写到 `<tool_workdir>/skills/<name>/`。

### 6.4 权限交叉

MCP 工具用服务端注解判定读写：

| `readOnlyHint` | readonly | workspace / execute | unrestricted | auto |
|---|---|---|---|---|
| `true` | 暴露 | 暴露 | 暴露 | 暴露 |
| `false` / 缺失 | 隐藏 | 暴露但逐次确认 | 暴露（deny_rules 兜底） | 拒绝 |

- 缺失注解按「写」处理，遵循默认拒绝。
- 工具级规则仍由现有 `permission/compile.py` 生成；这里只决定「是否进入候选集」，不重复实现判定引擎。
- Skill 不增加工具，脚本经 Bash 执行，天然受档位约束；Skill 的 `required_tools` 在探测期检查，缺工具则 `health=unhealthy`。

### 6.5 生命周期

| 动作 | 流程 | 失败语义 |
|---|---|---|
| 新增 | 校验名称/传输/位置 → 存 `enabled=0, health=unknown` → 探测 | 探测失败仍保存，返回 201 + `health=failed`；不启用 |
| 启用 | 加 per-id 锁 → 探测 → 成功写 `enabled=1, health=ready` + 工具表；失败写 `enabled=0, last_error` | 409 `capability_probe_failed` |
| 停用 | 写 `enabled=0`；关闭 runner 进程/释放沙箱内资源 | 幂等 |
| 重新探测 | 有锁、超时 `probe_timeout_seconds`；成功刷新工具表 | 失败保留旧工具表，健康置 `unhealthy` |
| 沙箱 resume | 检查文件清单哈希；缺失则重新 materialize；stdio 进程按需重启 | 失败置 `unhealthy`，不回落到宿主 |
| 删除 | 有绑定 → 409；否则软删除 + 审计 | — |

探测内容：

- MCP：初始化握手 → `tools/list`（上限 64 个/服务）→ 缓存 schema；总工具数上限 128，超出拒绝启用。
- Skill：解析 `SKILL.md` frontmatter（`name`、`description`、`required_tools`）→ 校验文件清单与 zip 路径穿越 → 检查目标环境里 `required_tools` 是否存在。
- 探测**不执行**技能脚本，也不调用 MCP 工具。

### 6.6 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/capabilities?kind=&q=&scope=&scope_id=` | 列表，合并生效状态与计数 |
| POST | `/api/capabilities` | 新增（`kind=mcp`；技能走 import） |
| GET | `/api/capabilities/{id}` | 详情（含工具、绑定、最近审计） |
| PUT | `/api/capabilities/{id}` | 编辑；`If-Match: updated_at` 乐观并发 |
| DELETE | `/api/capabilities/{id}` | 软删除；仍在启用（全局或某范围覆盖开着）409，删除前清掉 `enabled=0` 的残留绑定 |
| POST | `/api/capabilities/{id}/probe` | 同步探测（超时 8s），返回工具清单 |
| POST | `/api/capabilities/{id}/enable` | body `{scope, scope_id}`；探测成功才启用 |
| POST | `/api/capabilities/{id}/disable` | 幂等 |
| PUT | `/api/capabilities/{id}/binding` | `{scope, scope_id, enabled}`，只影响该范围 |
| DELETE | `/api/capabilities/{id}/binding?scope=&scope_id=` | 撤销覆盖，回落到全局（幂等） |
| GET | `/api/capabilities/{id}/tools` | 已发现工具（含读写标注） |
| GET | `/api/capabilities/effective?session_id=` | 本轮真正暴露的工具/技能 + 被隐藏原因 |
| POST | `/api/capabilities/skills/import` | multipart：zip 上传 / 服务器路径 |
| GET | `/api/capabilities/health` | `/health.capabilities` 的数据源 |
| GET | `/api/capabilities/{id}/audit?limit=` | 审计 |

示例：

```json
POST /api/capabilities
{
  "kind": "mcp",
  "name": "github-mcp",
  "description": "GitHub 只读查询",
  "transport": "stdio",
  "placement": "opensandbox",
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-github"],
  "env": {"GITHUB_TOKEN": "vault://github-token"}
}
→ 201 {"id":"cap_01...","enabled":false,"health":"unknown","placement":"opensandbox"}
```

```json
GET /api/capabilities/effective?session_id=sess_123
{
  "tools": [{"name":"mcp__github_mcp__search_repos","read_only":true,"source":"cap_01..."}],
  "skills": [{"id":"cap_02...","name":"code-review","placement":"opensandbox"}],
  "hidden": [{"id":"cap_03...","reason":"disabled"}]
}
```

`GET /api/tools/schema?session_id=sess_123` 复用同一解析，未带 `session_id` 时保持旧行为（仅内置工具），避免破坏现有调用。

### 6.7 数据模型

```sql
CREATE TABLE capabilities (
  id            TEXT PRIMARY KEY,
  kind          TEXT NOT NULL CHECK (kind IN ('mcp','skill')),
  name          TEXT NOT NULL,
  description   TEXT NOT NULL DEFAULT '',
  transport     TEXT,                 -- mcp: stdio|http|sse；skill: NULL
  placement     TEXT NOT NULL DEFAULT 'local',
  spec_json     TEXT NOT NULL DEFAULT '{}',
  enabled       INTEGER NOT NULL DEFAULT 0,
  health        TEXT NOT NULL DEFAULT 'unknown',
  last_error    TEXT NOT NULL DEFAULT '',
  last_probe_at TEXT,
  deleted_at    TEXT,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL,
  UNIQUE (name, deleted_at)
);

CREATE TABLE capability_bindings (
  scope         TEXT NOT NULL CHECK (scope IN ('global','workspace','session')),
  scope_id      TEXT NOT NULL DEFAULT '',
  capability_id TEXT NOT NULL REFERENCES capabilities(id),
  enabled       INTEGER NOT NULL,
  updated_at    TEXT NOT NULL,
  PRIMARY KEY (scope, scope_id, capability_id)
);

CREATE TABLE mcp_tools (
  capability_id TEXT NOT NULL REFERENCES capabilities(id),
  tool_name     TEXT NOT NULL,
  description   TEXT NOT NULL DEFAULT '',
  input_schema  TEXT NOT NULL DEFAULT '{}',
  read_only     INTEGER NOT NULL DEFAULT 0,
  discovered_at TEXT NOT NULL,
  PRIMARY KEY (capability_id, tool_name)
);

CREATE TABLE capability_audit (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  capability_id TEXT NOT NULL,
  action        TEXT NOT NULL,
  actor         TEXT NOT NULL DEFAULT 'local',
  detail_json   TEXT NOT NULL DEFAULT '{}',
  at            TEXT NOT NULL
);
```

- 表归属登记到 `config/architecture.yaml` 的 `tables.capability`；只允许 capability 模块写。
- 技能文件不入库，落在 `workspace/capabilities/skills/<id>/`（运行态，已 gitignore）；库内只存清单与哈希。
- SQLite 迁移走 `storage` 现有建表机制；老库无这四张表时按空能力集启动。

### 6.8 错误码

| 码 | HTTP | 触发 |
|---|---|---|
| `capability_not_found` | 404 | id 不存在或已删除 |
| `capability_name_conflict` | 409 | 名称重复 |
| `capability_disabled` | 403 | 调用未开启的工具 |
| `capability_probe_failed` | 409 | 探测失败，附原因首行 |
| `capability_probe_timeout` | 409 | 超时 |
| `capability_transport_unsupported` | 409 | 沙箱不支持该传输 |
| `capability_placement_unavailable` | 409 | 声明 opensandbox 但无沙箱 |
| `capability_skill_invalid` | 422 | SKILL.md 缺失/字段非法/路径穿越 |
| `capability_secret_missing` | 422 | 引用的保险箱条目不存在 |
| `capability_binding_conflict` | 409 | 删除仍有绑定的能力 |
| `capability_limit_exceeded` | 422 | 数量/工具数超上限 |

### 6.9 配置

新增 `config/capability.yaml` 与配置域：

```yaml
capability:
  enabled: true
  allow_local_exec: false        # 宿主启动 stdio MCP 的总开关，默认关
  allow_path_import: false       # 从服务器本地路径导入技能
  probe_timeout_seconds: 8
  max_servers: 20
  max_skills: 50
  max_tools_per_server: 64
  max_tools_total: 128
  max_skill_bytes: 5000000
  skill_roots: []                # 允许导入的本地路径白名单
```

- 配置域 `hot=restart`（与 sandbox 一致）；启停本身是 DB 写，下一轮生效，不重启。
- env 覆盖沿用 `config/env.py`：`DEVOPS_AGENT_CAPABILITY_ALLOW_LOCAL_EXEC=1` 等。
- 默认 `allow_local_exec=false` 时，UI 的「local stdio」选项禁用并说明原因；沙箱放置不受影响。

### 6.10 可观测

- `/health.capabilities`：`{total, enabled, ready, unhealthy, by_placement}`，与记忆/沙箱并列。
- 审计：每次 create/update/probe/enable/disable/delete 写一行，含耗时与结果码；不写密钥值。
- 日志：探测与启停带 `capability_id`、`placement`、`sandbox_id`（若有）、`duration_ms`。

## 7. 安全

1. **stdio MCP 是任意命令执行**：`allow_local_exec` 默认关；开启需部署显式配置。保存时展示完整 argv 并要求确认；`shell=False`，不接受管道/重定向语法。
2. **Skill 是提示词注入与脚本执行的双重入口**：导入不自动启用；含脚本必须二次确认；文件路径做 zip-slip 校验；只允许相对路径。
3. **密钥**：`vault://` 引用在 spawn 前解析，子进程 env 只在内存；错误信息与审计只出现引用名；HTTP 头同理。
4. **出网**：远程 MCP 走 `httpx`，只允许 `http/https`；默认拒绝环回与云元数据地址（`169.254.169.254` 等）；沙箱内能力受 `opensandbox.network_policy` 约束。
5. **沙箱放置不回退**：显式 `opensandbox` 失败即不可用，避免用户以为隔离生效但实际跑在宿主。
6. **权限不绕过**：能力启用不改变档位；写型 MCP 工具在只读档不可见，`auto` 档拒绝。
7. **审计不可静默**：删除只做软删除；审计保留 `capability_id` 与动作，不随删除消失。

## 8. 分阶段落地

| 阶段 | 内容 | 出口条件 |
|---|---|---|
| P0-a 后端 | capability 域、四张表、CRUD/绑定/解析、Skill 导入与本地执行、MCP `http/sse` + 本地 `stdio`、工具 schema 合并、审计、`/health` | 单测覆盖解析矩阵；假 MCP server 端到端通过 |
| P0-b 前端 | 「能力」tab、概览/工具/MCP/技能、探测与启停、会话浮层 | vitest 覆盖表单校验、失败回滚、隐藏逻辑 |
| P1 沙箱放置 | Skill 文件 materialize 到 OpenSandbox；MCP stdio 沙箱通道按 O-2 结论决定 | 沙箱内技能可执行；宿主无残留文件 |
| P2 增强 | workspace 级绑定、使用统计、依赖自动安装、市场导入 | 按需单独立项 |

P0 不包含「沙箱内长驻 stdio MCP」；若 O-2 的 spike 通过，再并入 P1，不阻塞主链路。

## 9. 验收标准

1. `GET /api/tools/schema?session_id=` 在能力关闭时**不包含**任何 `mcp__*`，提示词中也没有对应技能条目。
2. 启用一个假 stdio MCP（`echo` 工具）后，下一轮 schema 出现 `mcp__<name>__echo`，调用返回预期结果；停用后下一轮消失。
3. 探测失败时接口返回 409，DB 中 `enabled=0`，前端展示错误码与原因，不出现「已启用」。
4. 会话 A 关闭 `github-mcp` 后，A 的 schema 不含该工具，会话 B 仍包含；全局绑定不变。
5. 只读档下，`readOnlyHint=false` 的 MCP 工具不出现在 schema；`readOnlyHint=true` 的出现。
6. 启用带脚本的技能后，提示词出现技能描述，脚本经 Bash 在目标目录执行；停用后下一轮移除。
7. `placement=opensandbox` 的技能启用后，文件出现在沙箱 `/workspace/skills/<name>/`，宿主工作区无副本；`sandbox_id` 可在详情与审计中看到。
8. 沙箱不可用时启用 `placement=opensandbox` 返回 `capability_placement_unavailable`，不回落宿主。
9. 响应、日志、审计中不出现 `vault://` 背后的明文；删除仍被绑定的能力返回 409。
10. `/health.capabilities` 计数与实际列表一致；审计包含 create/enable/disable/delete 四类动作。

## 10. 测试计划

- **单元**：绑定优先级（session/workspace/global）、三重闸门真值表、权限交叉表、名称冲突、工具数上限、`vault://` 解析与脱敏、zip-slip 拒绝、超时。
- **集成**：本地假 MCP stdio server（Python 脚本，提供 `echo` 与 `write_file` 两个工具）跑「新增→探测→启用→装配→调用→停用」；假 runner 验证沙箱 materialize 路径。
- **前端**：表单条件渲染、探测中禁用保存、失败回滚、会话浮层只显示可覆盖项、`aria-checked` 与键盘操作。
- **门禁**：`lint-imports`（capability 不依赖框架）、`check_file_size.py`、`check_cohesion.py`、覆盖率不低于 80%。
- 沙箱相关用例在无 daemon/无 SDK 时 skip，并输出跳过原因；不伪造通过。

## 11. 风险与开放问题

| 编号 | 问题 | 处理 |
|---|---|---|
| O-1 | AgentScope 2.0.10 是否自带可用的 MCP 客户端（toolkit） | 实施首日验证；无则引入官方 `mcp` SDK 并在 `conversation/runtime` 内适配，能力域仍只依赖端口 |
| O-2 | OpenSandbox 是否支持长驻进程的双向 stdio | 时间盒 spike：优先 `exec` + stdin 通道；不行则沙箱内跑 `mcp-proxy` 暴露 SSE + 端口映射；仍不行则 P1 只支持 Skill 放置，stdio MCP 明确报 `capability_transport_unsupported` |
| O-3 | Skill frontmatter 字段与 AgentScope 版本绑定 | 以钉死的 AgentScope 2.0.10 加载器为准，PRD 不自定义解析 |
| O-4 | SQLite 老库迁移失败 | 建表使用 `IF NOT EXISTS`；启动时缺失表按空能力集运行，不让平台起不来 |
| O-5 | 长驻 MCP 进程泄漏 | 会话关闭/进程退出统一 `terminate → kill`；启动期回收孤儿进程记录 |
| O-6 | 工具 schema 膨胀 token | 单服务 64、总量 128 上限；超限拒绝启用并提示拆分服务 |
| O-7 | 远程 MCP 的 SSRF | 拒绝环回/链路本地/元数据地址；域名白名单作为 P2 增强 |

## 12. 实施记录

- 代码：`src/devops_agent/capability/**`、`execution/adapters/capability_runner.py`、
  `tooling/mcp_tools.py`、四张表与 `config/capability.yaml`，前端「能力」tab。
- 已落地：能力 CRUD / 绑定 / 三重闸门 / 审计 / 技能 zip 导入 / MCP stdio+http 探测与调用 /
  会话级覆盖 / `/health.capabilities` / `/api/tools/schema?session_id=` 合并。
- 偏差：
  - 沙箱内 stdio MCP 双向通道按 O-2 结论显式返回 `capability_transport_unsupported`，
    不回落宿主；Skill 文件可 materialize 到沙箱。
  - `workspace` 级绑定保留表结构与接口，解析顺序当前为 session > global（P2 接工作区）。
  - `sse` 复用 AgentScope 的 `HttpMCPConfig`（streamable HTTP），未单独实现旧版 SSE 传输。
- `NOT RUN`：真实 npx MCP server 的端到端联调（环境无网络/无 npx 服务）、
  OpenSandbox 真实沙箱 materialize（本环境无 daemon/SDK）；对应单测使用假 runner 覆盖分支。
- 复现：
  - `PYTHONPATH=src .venv/bin/python -m pytest --cov=devops_agent --cov-fail-under=80`
  - `cd web && npm run lint && npm run typecheck && npm run test:coverage && npm run build`

## 13. 内置能力清单（原 `capability/builtin.py` 模块 docstring）

> 内置能力清单随仓库发布、默认开启、不可删除。内置技能直接指向
> `skills/.seed/<name>`：AgentScope 的技能分区以 `.seed` 为模板根，指向这里
> 不会被运行期搬移；用户停用后只改数据库，不回写仓库。找不到目录时
> `builtin_skill_path()` 返回 `None`，由服务层跳过登记，而不是写一条坏路径。
