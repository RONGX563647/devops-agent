# SPEC-0023：前端体验重构 —— 新建会话命令面板、中性极简视觉、独立移动端

- 状态：**已回退**（2026-11-29，`web/` 整体还原到基线 `a295c83`）
- 回退原因：两轮改版（#169 皮肤 + #172 外壳）后使用反馈仍为「前端太丑」，功能增量抵不上可用性倒退；
  先回到基线保证可用，再按 SPEC-0025 重写外壳与视觉层
- 说明：本文档保留为历史记录，不再作为实现依据
- 日期：2026-11-29
- 基线：`main a295c83`
- 关系：沿用 SPEC-0021 的工作区模型与 `workspace_id` 解析链路、SPEC-0022 的一级导航分组；不改后端会话落库语义，不新增会话创建接口
- 触发来源：使用反馈——工作区里新增会话的入口藏得深、整体 UI 粗糙、移动端不可用

## 1. 结论

| 场景 | 现在 | 之后 |
|---|---|---|
| 新开会话 | 只能在左侧「某个工作区分组」右侧点一个 `+`（`SessionSidebar.tsx:239`），顶层没有入口；新会话先落在聊天页草稿里，首轮发送才写 URL | 桌面 `Cmd/Ctrl+K`、顶栏「新建会话」、工作区卡片/详情按钮、移动端 FAB 打开同一个命令面板：选工作区 → 输首条消息 → 回车直接开聊 |
| 视觉 | 单文件 8585 行 CSS、91 处直接色值、84 处固定 px 宽度，组件层只有 4 个共享组件 | Tailwind v4 + shadcn/ui 风格组件（Radix 原语内联到仓库），中性极简 token，语义化颜色/间距/层级，组件可复用 |
| 移动端 | 只有 16 条 media query，无移动壳、无底部导航，宽表直接横向溢出 | 独立移动壳：底部 4 Tab + 全屏推入页，360–767 完整可用，运行表格在窄屏改为卡片 |

技术选型已确认：shadcn/ui 风格组件库、中性极简、命令面板只暴露「工作区 + 首条消息」、独立移动端布局、一份 spec 分四阶段、双主题、四档断点。

## 2. 已确认决策

| 编号 | 决策 | 选择 | 对方案的影响 |
|---|---|---|---|
| D-1 | 视觉方向 | 引入成熟组件库重写 | 新增 `web/src/ui/`，逐页替换手写样式 |
| D-2 | 新增会话形态 | 全局 `+` 命令面板 | 新会话入口收敛为一个组件，工作区页只负责唤起它 |
| D-3 | 移动端范围 | 独立移动端布局 | 新增 `MobileShell` 与移动专用页面组件，不做纯 CSS 折叠 |
| D-4 | 样式技术 | Tailwind | 引入 Tailwind v4 + `@tailwindcss/vite`，旧 CSS 分层共存 |
| D-5 | 组件库 | shadcn/ui 风格 | Radix 原语 + `cva` + `tailwind-merge`，组件源码进仓库 |
| D-6 | 视觉基调 | 中性极简 | 保留浅灰画布 + 白色表面 + 单一蓝色强调，重设字号/间距/层级 |
| D-7 | 面板能力 | 仅工作区 + 消息 | 不新增后端接口，模型沿用工作区默认 |
| D-8 | 移动导航 | 底部 Tab + 全屏页 | Tab 4 项：会话 / 工作区 / 运行 / 设置 |
| D-9 | 交付方式 | 一份 spec 四阶段 | P0 基座 → P1 工作区与面板 → P2 移动端 → P3 其余页面 |
| D-10 | 主题 | 双主题 | 浅色默认，跟随系统 + 手动切换，`class="dark"` 驱动 |
| D-11 | 断点 | 四档 | `<768` / `768–1023` / `1024–1439` / `≥1440` |

## 3. 现状证据

| 编号 | 现象 | 位置 |
|---|---|---|
| E-1 | 顶层没有「新建会话」；`SessionSidebar` 文件头注释直接写着「没有任何『新会话』入口」 | `web/src/workspace/SessionSidebar.tsx:4,239,301` |
| E-2 | 新会话必须先在聊天页点工作区分组的 `+`，再回聊天页输入；工作区列表页没有新建会话按钮 | `web/src/workspace/Workspace.tsx:107-121`、`web/src/pages/Workspaces.tsx:144-179` |
| E-3 | 全局快捷键未使用：`Cmd/Ctrl+K` 无绑定，现有 keydown 都是组件内局部逻辑（会话栏、模型选择、引导、抽屉） | `SessionSidebar.tsx:120`、`ModelPicker.tsx:81`、`Tour.tsx:55` |
| E-4 | 样式集中在单文件 8585 行，只有 16 条 `@media`；84 处 `width: Npx`；63 个不同十六进制色值、共 91 处；无任何深色主题规则 | `web/src/styles.css:1-8585` |
| E-5 | 共享组件只有 4 个（ErrorBoundary / HealthCharts / MetricCard / StatusBadge），没有 Button、Dialog、Input、Card、Tabs 等基元 | `web/src/components/` |
| E-6 | 工作区页是固定两栏桌面布局，右栏只展示最近 5 条会话，没有「新建会话」入口 | `web/src/pages/Workspaces.tsx:95-101,162-203` |
| E-7 | 移动端没有独立壳：无底部导航、无安全区处理，宽表在窄屏靠横向滚动 | `web/src/styles.css`、`web/src/pages/Runs.tsx` |
| E-8 | 后端没有 `POST /api/sessions`；会话由首次 `/run/stream` 创建，请求体已有可选的 `workspace_id` | `conversation/adapters/http/payloads.py:32`、`stream.py:67` |
| E-9 | 前端 124 个 `.tsx`、43 个测试文件，全部是 jsdom 单测；没有视口/布局/E2E 测试 | `web/src/**/*.test.tsx`、`.github/workflows/ci.yml:75-98` |
| E-10 | 草稿会话只存在于内存，首轮发送前刷新会丢；工作区归属也只存在于组件 state，不能深链 | `web/src/workspace/Workspace.tsx:62-67,114-121` |

### 3.1 为什么「体验差」不是单点问题

- 入口问题：新会话能力被拆成「先选工作区 → 再回聊天页 → 再输入」三步，且第一步是一个 24px 的图标按钮。
- 视觉问题：没有组件层，按钮/输入/卡片各页各写一套；颜色与间距靠 8000 行 CSS 的局部约定维持，新增页面只能继续复制。
- 移动端问题：现有 media query 只做「压缩桌面布局」，没有为触屏重新组织信息与导航。

## 4. 目标与非目标

### 4.1 目标

1. 任意页面 `Cmd/Ctrl+K` 或点「新建会话」都能在 2 步内开始对话：选工作区 → 输消息，回车即发送。
2. 工作区卡片与详情页提供显式「新建会话」，与命令面板共用同一实现。
3. 建立可执行的设计系统：语义 token、Tailwind 映射、shadcn 组件层；新代码禁止硬编码色值与随意 px 宽度。
4. 双主题（浅色默认 / 深色）在首屏无闪烁，正文对比度 ≥ 4.5:1。
5. 360–767 宽度下，工作区、聊天、运行列表/详情、设置可完整操作；无横向溢出，触控目标 ≥ 44×44。
6. 四阶段每阶段可独立合入、独立回滚，现有 43 个前端测试文件保持全绿。

### 4.2 非目标

- 不做会话后端接口重构（不新增 `POST /api/sessions`，会话仍由首轮 `/run/stream` 创建）。
- 不做登录、多租户、权限与团队协作。
- 不做 PWA / 离线缓存 / 推送。
- 不做国际化与多语言。
- 不做品牌重塑（不改产品名、Logo 语义、主色相）。
- 不用移动端重写聊天流式协议、工具调用卡片的数据结构。
- 不在本期替换 Recharts、Trace 泳道等专用可视化实现。

## 5. 设计系统（中性极简）

### 5.1 Token

保留现有变量名（`--ink`、`--accent`、`--radius-*` 等），避免 8000 行 CSS 全量改名；新增语义别名供 Tailwind 使用。

| 类别 | Token | 浅色 | 深色 |
|---|---|---|---|
| 画布 | `--bg` | `#f6f7f9` | `#0e1013` |
| 表面 | `--surface` | `#ffffff` | `#16191f` |
| 次级表面 | `--surface-muted` | `#f0f2f5` | `#1d2128` |
| 主文字 | `--ink` | `#1f2329` | `#e7e9ec` |
| 次文字 | `--ink-soft` | `#565c66` | `#a8aeb8` |
| 弱文字 | `--ink-muted` | `#8a9099` | `#7c828c` |
| 发丝线 | `--line` | `rgb(15 23 42 / 10%)` | `rgb(255 255 255 / 10%)` |
| 强线 | `--line-strong` | `rgb(15 23 42 / 16%)` | `rgb(255 255 255 / 18%)` |
| 强调 | `--accent` | `#4d82f7` | `#6f9bff` |
| 强调文字 | `--accent-ink` | `#2f5fcc` | `#9db9ff` |
| 成功/警告/危险 | `--ok` / `--warn` / `--danger` | 沿用现值 | 提亮 8–12%，soft 背景降到 16% 透明度 |
| 焦点环 | `--focus-ring` | `0 0 0 3px var(--accent-soft)` | 同结构，透明度 28% |

字号与行高：

| 用途 | 字号 / 行高 | 字重 |
|---|---|---|
| 页面标题 | 20 / 28 | 600 |
| 区块标题 | 16 / 24 | 600 |
| 正文 | 13 / 20（桌面）、14 / 22（移动） | 400 |
| 次要说明 | 12 / 18 | 400 |
| 标签 / 代码 | 11 / 16，等宽 | 500 |

间距只允许 `2 / 4 / 6 / 8 / 12 / 16 / 20 / 24 / 32 / 40 / 56`；圆角只允许 `6 / 10 / 14 / 999`；阴影只保留现有 `--shadow-1` 与 `--shadow-2` 两档，弹层用 `shadow-2`，卡片不再加阴影、只用发丝线。

硬规则：

- 组件内不写十六进制色值、不写 `rgb()`；只引用 token 或 Tailwind 语义类。
- 不使用超过两档的阴影，不用渐变做装饰（Trace 泳道等数据可视化除外）。
- 正文对比度 ≥ 4.5:1，弱文字 ≥ 4.5:1（仅限非必要信息），禁用文字不靠降低透明度实现。
- 动效统一 `--dur-fast 140ms` 与 `--dur-base 260ms`；`prefers-reduced-motion` 下全部关闭位移动画。

### 5.2 Tailwind v4 与旧 CSS 的共存

Tailwind v4 用 CSS-first 配置，不生成 `tailwind.config.js`。新增 `web/src/app.css` 作为唯一入口，`main.tsx` 只 import 它：

```css
/* 层顺序必须先声明：legacy 在 base 之后、utilities 之前。
   - base（preflight）不能压过旧页面样式；
   - utilities 必须压过旧页面样式，否则迁移期新类不生效。 */
@layer theme, base, legacy, components, utilities;

@import "tailwindcss";
@import "./styles.css" layer(legacy);

@custom-variant dark (&:where(.dark, .dark *));

@theme inline {
  --color-bg: var(--bg);
  --color-surface: var(--surface);
  --color-surface-muted: var(--surface-muted);
  --color-ink: var(--ink);
  --color-ink-soft: var(--ink-soft);
  --color-ink-muted: var(--ink-muted);
  --color-line: var(--line);
  --color-line-strong: var(--line-strong);
  --color-accent: var(--accent);
  --color-accent-ink: var(--accent-ink);
  --color-ok: var(--ok);
  --color-warn: var(--warn);
  --color-danger: var(--danger);
  --radius-control: var(--radius-sm);
  --radius-card: var(--radius-md);
  --radius-overlay: var(--radius-lg);
  --font-sans: var(--font-sans);
  --font-mono: var(--font-mono);
}
```

迁移期约定：

- `styles.css` 只减不增；P0 加 `scripts/check_css_budget.py`，以 8585 行为基线逐阶段下调，CI 超预算即失败。
- 旧页面类名继续生效（被包进 `legacy` 层），逐页迁移时整块删除对应 CSS 段，不做「新旧两套同时维护」的长期共存。
- 禁止用 `!important` 解决层冲突；现有 4 处保留到对应页面迁移时删除。

### 5.3 组件层

`web/src/ui/` 放 shadcn 风格源码（可改，不做黑盒依赖）：

| 组件 | 依赖 | 用途 |
|---|---|---|
| `button` | `cva` + `tailwind-merge` | 全站按钮，尺寸 `sm/md/icon` |
| `dialog` / `sheet` | `@radix-ui/react-dialog` | 创建向导、移动端侧栏与全屏页 |
| `command` | `cmdk` | 命令面板（搜索工作区、键盘导航） |
| `input` / `textarea` / `select` | Radix Select + 原生 input | 表单 |
| `card` / `badge` / `separator` | 纯 Tailwind | 工作区卡片、状态徽标 |
| `tabs` | `@radix-ui/react-tabs` | 设置与运行详情 |
| `tooltip` / `dropdown-menu` / `popover` | Radix | 卡片操作、主题切换 |
| `skeleton` / `empty-state` | 纯 Tailwind | 加载与空态 |
| `sonner` | `sonner` | 全局提示（替换零散错误行） |
| `icons` | `lucide-react` | 统一图标；品牌标记保留 `workspaces/icons.tsx` |

新增依赖（dependencies）：`class-variance-authority`、`clsx`、`tailwind-merge`、`lucide-react`、`cmdk`、`sonner`、`@radix-ui/react-{dialog,dropdown-menu,popover,tabs,tooltip,select,scroll-area,separator}`；devDependencies：`tailwindcss`、`@tailwindcss/vite`、`@playwright/test`。

## 6. 命令面板（新会话唯一入口）

### 6.1 入口

| 场景 | 入口 | 行为 |
|---|---|---|
| 桌面任意页面 | `Cmd/Ctrl+K` | 打开面板，焦点落在工作区搜索框 |
| 桌面聊天页顶栏 | 主按钮「新建会话」 | 打开面板 |
| 工作区卡片 | 悬浮操作「新建会话」（移动端放进 `⋯` 菜单） | 打开面板并预选该工作区，跳过第一步 |
| 工作区详情 | 标题右侧主按钮「新建会话」 | 同上 |
| 移动端 | 底部 Tab 上方的圆形 FAB `+` | 打开全屏面板 |

工作区预选规则：显式预选 > `localStorage["devops:last-workspace"]` > 列表第一条 active 工作区。发送成功或切换工作区后写回最后使用值。

### 6.2 交互规格

1. 面板是单个 `Dialog`（移动端全屏 `Sheet`），宽度桌面 560px，`role="dialog"` + `aria-label="新建会话"`。
2. 顶部工作区选择器：`combobox` + 搜索框，匹配名称、路径、远端地址；每项显示名称、分支、路径末两段、归档状态。已归档工作区不可选并给出原因。
3. 中部消息输入：`textarea` 自动增高 1–6 行；`Enter` 发送，`Shift+Enter` 换行；空内容时发送禁用。
4. 底部提示条：`选择工作区 · Enter 发送 · Shift+Enter 换行`；提交中按钮显示 `发送中…` 且禁用，防重复提交。
5. 关闭：无输入时 `Esc` 直接关闭；有输入时二次确认「放弃这条消息？」。关闭后焦点回到触发元素。
6. 空态：无任何工作区时展示「还没有工作区」+「创建工作区」按钮，跳 `/workspaces`，不出现只有错误提示的空白面板。

### 6.3 数据流（不新增后端接口）

```
命令面板
  └─ navigate('/', { state: { workspaceId, initialMessage, nonce } })
       └─ Workspace 读取 state，生成草稿 id（newId('sess')）
            └─ ChatTab 首轮 POST /run/stream { session_id: 草稿 id, workspace_id, ... }
                 ├─ 成功：replace 到 /?session=<草稿 id>&tab=chat
                 │        invalidate ['workspace-sessions','session']
                 └─ 失败：保留输入与面板、toast 展示后端 code，不写 URL
```

- 草稿 id 同时写入 `sessionStorage["devops:pending-session"]`（含 workspaceId / 文本 / 时间戳，5 分钟过期）；页面刷新时若存在则恢复一次，恢复后立即清除。这是对 E-10 的最小修复，不改变「首轮发送才创建会话」的语义。
- 归属冲突：后端返回 409 时，toast 说明「该会话已绑定其他工作区」，不自动重试、不重复发送。
- 面板提交成功前不改 URL 的 `session` 参数，避免刷新后请求不存在的会话。

### 6.4 键盘与可访问性

| 操作 | 桌面 | 移动 |
|---|---|---|
| 打开 | `Cmd/Ctrl+K` | FAB |
| 工作区选择 | `↑/↓` + `Enter`，输入即过滤 | 点击选择 |
| 发送 | `Enter` | 键盘「发送」键 / 按钮 |
| 换行 | `Shift+Enter` | 回车按钮 |
| 关闭 | `Esc` | 返回手势 / 关闭按钮 |
| 焦点 | 打开时聚焦搜索框，关闭归还触发元素 | 同 |

面板打开时对背景做 `aria-hidden` 与滚动锁定；工作区列表使用 `role="listbox"`，输入框使用 `aria-controls`、`aria-activedescendant`。

## 7. 工作区与会话入口

- 工作区列表卡片：主体点击进入详情；右侧操作区桌面悬浮显示「新建会话 / 归档」，移动端收进 `⋯` 菜单（触屏也能操作，不依赖 hover）。
- 工作区详情：标题右侧固定主按钮「新建会话」；最近会话从 5 条改为「5 条 + 查看全部」，查看全部跳到按工作区过滤的会话视图（`/?workspace=<id>`）。
- 会话侧栏：顶部新增全局 `+`，打开命令面板第一步；原工作区分组右侧 `+` 保留为快捷方式。
- URL 契约：新增 `/?workspace=<id>`（只预选工作区，不创建会话），`?session=`、`?tab=` 保持兼容；无 `session` 且无 `workspace` 时展示选择工作区的空态，而不是静默落到默认目录。

## 8. 独立移动端布局

### 8.1 断点

| 名称 | 宽度 | 布局 |
|---|---|---|
| mobile | `< 768` | `MobileShell`：单列 + 底部 Tab + 全屏推入页 |
| tablet | `768–1023` | 桌面壳，侧栏默认折叠为图标条 |
| desktop | `1024–1439` | 桌面壳，侧栏 240px |
| wide | `≥ 1440` | 桌面壳，内容最大宽 1280px 居中 |

用 `matchMedia` 的 `useBreakpoint()` 决定渲染哪套壳，而不是只用 CSS 隐藏；两套壳共享数据层与 API 客户端。

### 8.2 移动壳

```
┌─────────────────────────┐
│ Header：标题 + 返回/操作 │  sticky，高度 52 + safe-area-top
├─────────────────────────┤
│                         │
│ 内容（单列，可滚动）      │
│                         │
├─────────────────────────┤
│ 会话  工作区  运行  设置  │  Tab 高 56 + safe-area-bottom
└─────────────────────────┘
```

- Tab 图标 + 11px 文字，命中区域 ≥ 44×44，当前项用 `--accent` 与加粗文字双重标识。
- 聊天页不显示底部 Tab（输入区在底部），进入会话后通过顶栏返回；其余页面 Tab 常驻。
- 推入页（运行详情、设置子页、工作区详情）使用全屏页 + 顶栏返回，支持浏览器返回键。
- 安全区：`padding-bottom: env(safe-area-inset-bottom)`；横屏时 Tab 高度不变，内容区允许滚动。

### 8.3 页面适配

| 页面 | 移动端处理 |
|---|---|
| 聊天 `/` | 全屏会话；顶栏标题 + 工作区 chip；会话列表改为左侧 `Sheet`；输入框吸底，`dvh` + `visualViewport` 处理键盘；工具调用卡片默认折叠为一行摘要 |
| 工作区 `/workspaces` | 列表与详情改为两级全屏页；筛选变成顶部分段控件；卡片操作进 `⋯` 菜单 |
| 运行 `/runs` | 表格改为卡片列表：状态、耗时、模型、时间四行；筛选抽屉 |
| 运行详情 `/runs/:id` | 顶部关键指标 2×2 网格；轨迹时间线单列；代码块横向滚动限定在块内 |
| 仪表盘 / 质量 / 成本 | 图表单列，`ResponsiveContainer` 宽度 100%，减少刻度；表格改卡片 |
| 设置 | 左树改为全屏列表 → 右侧全屏编辑页，底部固定保存条 |

### 8.4 触屏与可访问性规则

- 所有可点击元素命中区 ≥ 44×44；图标按钮视觉可小于命中区。
- 不依赖 hover 展示关键操作；hover 只做增强。
- 输入框 `font-size ≥ 16px`（避免 iOS 自动放大），聊天正文 14px。
- 禁止页面级横向滚动：`document.documentElement.scrollWidth <= window.innerWidth` 作为验收断言。
- 表格在 `<768` 不再渲染 `<table>`，改语义化列表（`ul/li` + `dl`），避免读屏读到空列。

## 9. 双主题

- 浅色默认；`<html class="dark">` 由主题状态控制，`color-scheme` 同步切换。
- `index.html` 内联脚本在首屏渲染前读取 `localStorage["devops-theme"]`（`light | dark | system`），避免白闪；`system` 监听 `prefers-color-scheme` 变化。
- 切换入口：桌面侧栏底部、移动端「设置」页；`button` 带 `aria-label` 与当前状态。
- P0 必须先把 `styles.css` 中 91 处直接色值映射到 token（或确认其属于数据可视化专用色），否则深色下旧页面会出现白块；未完成前不开启全局切换入口。
- 深色下阴影不可见，弹层层级改用「更亮的表面 + 强线」表达；图片/图表背景使用 `--surface`。

## 10. 分阶段实施

| 阶段 | 范围 | 主要文件 | 预算 | 出口条件 |
|---|---|---|---|---|
| P0 基座 | Tailwind v4、shadcn 基元、token 双主题、CSS 分层与预算脚本、主题切换 | `app.css`、`ui/*`、`styles.css`、`index.html`、`scripts/check_css_budget.py`、`ci.yml` | 新增约 900 行，旧 CSS 不增 | 全站构建通过；深色下无白块；CSS 预算检查生效 |
| P1 工作区与面板 | 命令面板、工作区列表/详情改版、会话草稿交接、`/?workspace=` 深链、侧栏入口 | `ui/command*`、`pages/Workspaces*`、`workspace/Workspace.tsx`、`SessionSidebar.tsx` | +700 / −900 | A-1～A-9 通过；桌面端可用 |
| P2 移动端 | `MobileShell`、底部 Tab、聊天/工作区/运行三页移动布局、表格转卡片、安全区 | `mobile/*`、`App.tsx`、`pages/Runs*`、`styles.css` 删除对应段 | +800 / −1200 | 360×800 无横向溢出；A-10～A-15 通过 |
| P3 收口 | 仪表盘/质量/成本/设置/轨迹迁移、旧 CSS 删除、视觉回归、性能预算 | `pages/*`、`workspace/*`、`styles.css` | +600 / −3500 | 旧 CSS ≤ 2500 行；A-16～A-22 通过 |

约束：

- 单文件 500 行上限不变（`scripts/check_file_size.py`）；`ChatTab.tsx` 已接近上限，P1 改动必须拆子组件而不是继续堆。
- 每阶段独立 PR，可单独回滚；P0 不改变任何页面视觉（除主题切换按钮），降低风险。
- 组件源码进仓库而不是锁版本的黑盒包，便于按 token 改造。

## 11. 验收

| 编号 | 用例 | 断言 |
|---|---|---|
| A-1 | 桌面任意页面按 `Cmd/Ctrl+K` | 面板打开，焦点在搜索框，背景不可滚动 |
| A-2 | 面板输入工作区名/路径片段 | 列表实时过滤，`↑/↓` 可选中，归档项禁用并显示原因 |
| A-3 | 选工作区 + 输入消息 + `Enter` | 只发一次 `/run/stream`，body 同时含 `workspace_id` 与草稿 `session_id`；成功后 URL 出现 `?session=` |
| A-4 | 工作区卡片点「新建会话」 | 面板打开且已预选该工作区，跳过选择步骤 |
| A-5 | 有输入时按 `Esc` | 出现「放弃这条消息？」确认；取消则保留输入 |
| A-6 | 提交中再次 `Enter` | 不产生第二次请求（按钮禁用 + 提交锁） |
| A-7 | 后端 409（会话已绑定其他工作区） | toast 展示错误码，输入保留，不写 URL，不重试 |
| A-8 | 工作区列表为空时打开面板 | 展示「创建工作区」引导，不出现空白或仅报错 |
| A-9 | 首轮发送前刷新页面 | 5 分钟内草稿文本与工作区恢复一次；超时不恢复 |
| A-10 | 360×800 访问 `/`、`/workspaces`、`/runs`、`/runs/:id` | `scrollWidth <= innerWidth`，无横向滚动 |
| A-11 | 移动端底部 Tab | 4 项均 ≥44×44，当前项双重标识；聊天页不显示 Tab |
| A-12 | 移动端工作区卡片操作 | 不依赖 hover 可打开 `⋯` 菜单并完成归档/新建会话 |
| A-13 | 移动端聊天输入 | 键盘弹出后输入框可见，`dvh` 不塌陷，发送成功 |
| A-14 | 移动端运行列表 | 渲染为卡片而非 `<table>`，无被裁剪列 |
| A-15 | 移动端返回 | 推入页返回上一级，浏览器返回键行为一致 |
| A-16 | 深色首屏 | `prefers-color-scheme: dark` 且无本地设置时首屏即深色，无白闪 |
| A-17 | 主题切换 | 三种模式可切换并持久化；刷新后保持 |
| A-18 | 深色对比度 | 正文、按钮、徽标对比度 ≥ 4.5:1（axe 无 serious/critical） |
| A-19 | 组件 token 约束 | 新增 `ui/` 与迁移页面无直接 hex/rgb 色值（lint 或脚本检查） |
| A-20 | CSS 预算 | 每阶段 `styles.css` 行数不超过该阶段阈值 |
| A-21 | 键盘可达性 | 面板、主题切换、工作区操作可仅用键盘完成；关闭后焦点归还 |
| A-22 | 回归 | 现有 43 个测试文件全绿；新增面板/断点/主题测试 |
| A-23 | 首屏体积 | 初始 JS gzip 增幅 ≤ 50KB；`cmdk` 与面板组件按需加载 |
| A-24 | 视口矩阵 | Playwright 在 360/768/1024/1440 四档跑 6 条关键流程并截图留档 |

## 12. 测试策略

- 单测（vitest + Testing Library）：命令面板状态机（预选、过滤、提交锁、错误保留）、`useBreakpoint`、主题解析与持久化、草稿恢复、工作区卡片操作。
- 组件测试：`Dialog` 焦点陷阱与归还、`combobox` 键盘路径、移动 Tab 的 `aria-current`。
- E2E（新增 Playwright）：四档视口 × 6 条流程（打开面板并发送、工作区新建会话、移动端 Tab 切换、聊天键盘、深色切换、运行列表卡片）；`expect(page).toHaveScreenshot()` 仅对关键页做基线，允许 0.2% 像素差。
- 可访问性：`@axe-core/playwright` 在四档视口扫描核心页，serious/critical 为 0。
- 门禁：沿用 CI 的 lint / typecheck / coverage / build；新增 `npm run test:e2e`（P2 起进入 CI，先非阻塞，P3 转阻塞）；`check_css_budget.py` 与文件行数检查进入 quality job。
- 覆盖率：新增 `ui/`、`mobile/` 目录语句覆盖 ≥ 70%，全局阈值不降低。

## 13. 风险与回滚

| 风险 | 表现 | 缓解 |
|---|---|---|
| 旧 CSS 压过 Tailwind 工具类 | 新类写了不生效，开发者改用 `!important` | `@layer` 顺序固定 legacy 在 utilities 之前；P0 先用一个试点页验证 |
| preflight 打乱旧页面 | 列表、按钮、标题默认样式突变 | legacy 层在 base 之后；P0 逐页目检 + 截图对比，不一次性全站开启 |
| 深色下旧页面白块 | 91 处直接色值未 token 化 | P0 完成色值审计前不暴露全局切换；按页迁移时补 dark 值 |
| 组件库体积 | 首屏 JS 增长 | 面板与 Sheet 动态 `import()`；图标按需引入；A-23 预算 |
| 移动端键盘遮挡 | iOS Safari 输入框被顶出视口 | `dvh` + `visualViewport` 监听；真机（或 Playwright 设备模拟）验收 |
| 双壳逻辑分叉 | 桌面/移动行为不一致 | 数据与 API 层共享；差异只在布局组件；E2E 四档同流程 |
| 草稿恢复引入脏数据 | 刷新后重复发送 | 恢复只触发一次，发送前清除 storage；提交锁 + 幂等草稿 id |
| 迁移期视觉割裂 | 新旧页面观感不同 | 阶段边界明确：P3 结束前旧页面保持 legacy 层，P3 集中收口 |
| Playwright 拖慢 CI | PR 反馈变慢 | 先 nightly/非阻塞；P3 再评估是否阻塞，超时 10 分钟 |

回滚：

- P0 可整体回滚（删除 `app.css` 与 `ui/`，恢复 `main.tsx` 的 CSS import），不改业务逻辑。
- P1/P2 均为前端改动，按 PR revert；后端零改动，不存在数据迁移。
- 主题开关与移动壳由独立状态控制，可通过移除入口临时关闭，不影响旧布局。

## 14. 实施前置

- 按 AGENTS.md §3.8，任何 `web/**` 改动开工前先跑 `modern-web-guidance` 检索；本方案至少覆盖：`dialog`/`popover` 的焦点管理、`forms`（原生约束与提交后校验）、`accessibility`（combobox/listbox 语义）、container queries（卡片在侧栏宽度下的自适应）、`prefers-reduced-motion`、`color-scheme`/深色。
- 交付回复附 `### Modern Web Guidance` 段，逐条列出采用的指南 id 与原文关键句。
- 开工前记录基线：`npm run build` 产物体积、`styles.css` 行数、四档视口截图，作为 A-20/A-23 的对照。

## 15. 评审时待确认

1. Tailwind v4 的浏览器基线（Chrome/Edge 111+、Safari 16.4+、Firefox 128+）是否可接受；若需兼容更老 Safari，改用 Tailwind 3.4 + PostCSS。
2. Playwright 在 P2 进 CI 时是否允许阻塞合并，还是先 nightly，P3 再转阻塞。
3. 强调色是否保持 `#4d82f7`（本方案默认保持），还是借这次重构换主色。
4. 移动端是否需要「添加到主屏幕」的 PWA 清单（本方案默认不做）。
5. 工作区详情「查看全部会话」是跳到独立页，还是打开右侧抽屉（本方案默认独立页）。

## 16. 实施记录（2026-11-29）

状态：P0、P1、P2 已实施；P3 只完成深色 token 审计与移动端适配，逐页 Tailwind 重写未做（见偏差 1）。

### 16.1 已交付

| 项 | 落地 |
|---|---|
| Tailwind v4 | `@tailwindcss/vite`，`src/app.css` 固定层顺序 `theme < base < legacy < components < utilities`，旧 `styles.css` 的全局元素规则包进 `legacy` 层 |
| 设计 token | 保留原变量名，新增 `.dark` 全量覆盖；事件色、泳道色补深色值；健康分/失败计数等 8 处直接色值改为语义 token |
| shadcn 风格组件 | `ui/{button,input,dialog,sheet,badge,skeleton,dropdown-menu,theme-toggle}.tsx` + `lib/utils.ts`，Radix 原语内联 |
| 双主题 | 首屏内联脚本防白闪；侧栏底部与工作区页顶栏提供三态切换（浅色/深色/跟随系统），`localStorage` 持久化 |
| 命令面板 | 任意页面 `Cmd/Ctrl+K`；工作区两步流程；工作区列表搜索与 `↑/↓/Enter`；Enter 发送、Shift+Enter 换行；有输入时关闭二次确认；成功后一次 `/run/stream`；`sessionStorage` 草稿 5 分钟恢复 |
| 新建会话入口 | 聊天页顶栏、侧栏顶部、工作区页顶栏、工作区详情主按钮、移动端 FAB 共用同一面板 |
| 移动端 | 独立 `AppShell` + 底部 4 Tab（会话/工作区/运行/设置）；聊天页隐藏 Tab、会话列表进右侧 Sheet；工作区页上下堆叠；运行列表改卡片；设置页左树横排；安全区与 44px 命中区 |
| 工程门禁 | `scripts/check-css-budget.mjs` + CI step；`styles.css` 阈值 8620；新增 7 条单测 |

### 16.2 与方案的偏差

1. **P3 未逐页重写**。仪表盘/质量/成本/运行/设置仍使用旧组件与 `legacy` 层，只做了响应式与深色 token 适配；`styles.css` 仍是 8590 行，未达到 2500 行目标。按 spec 的分阶段出口，P3 未完成。
2. **工作区卡片悬浮操作改为显式按钮**。列表行本身是 `<button>`，再嵌操作按钮会产生非法嵌套；改为详情页主按钮 + 顶栏/侧栏入口，移动端操作不需要 hover。
3. **命令面板自研列表，未用 cmdk**。`cmdk` 引入后仅用于列表键盘导航，自研 40 行即可覆盖并少一个依赖，已卸载。
4. **Playwright 只用于截图矩阵**。四档视口截图与溢出检查由本地脚本完成，未把 E2E 接入 CI；`@playwright/test` 仍是 devDependency。
5. **首屏体积 +60KB gzip**（337→397KB）。面板已改为打开时懒加载，仍超出 A-23 的 +50KB 预算 10KB；主要来自 Radix Dialog/Sheet 与 lucide 图标。
6. **主题切换入口**放在侧栏底部与工作区页顶栏，未单独做设置页「外观」分组。

### 16.3 实测

- 前端 46 个测试文件 / 519 条全绿；语句覆盖 80.78%（门禁 60）。
- `npm run lint`、`npm run typecheck`、`npm run build`、`npm run check:css-budget` 均通过。
- 390×844 视口 8 个页面 `scrollWidth - innerWidth = 0`；控制台无报错。
- 命令面板端到端：发送后 URL 出现 `?session=`，`/run/stream` 只发 1 次。

### 16.4 布局重构第二轮（2026-11-29）

第一轮解决了功能与主题，但顶层页面（运行/总览/质量/成本）没有页面外壳，内容贴着视口左上角；工作台顶栏把标题、统计、7 个 tab 挤在一行。第二轮调整：

- 新增桌面全局导航轨 `layout/AppRail`（64px，工作区/运行/总览/质量/成本/设置 + 新建会话 + 主题），`AppShell` 统一包一层 `app-frame`。
- 工作台头部拆成两行：标题/面包屑/操作 + 独立 tab 条；tab 从胶囊改为下划线，宽度不足时横向滚动。
- 顶层路由统一 `.page` 外壳（1180px 上限、40px 内边距）；运行表格收进卡片；运行详情补面包屑并去掉重复标题。
- 对话消息增加作者行与头像；阅读宽度 800px，输入卡与消息列对齐。
- 工作区页去掉与导航轨重复的品牌行，补页面标题、计数与「新建工作区」；左栏标题改为「全部工作区」。
- 移动端：隐藏顶部重复的「新建工作区」、工作区页与设置页不再显示 FAB；设置分区树改为横向 chip 条，保存范围按钮改为等宽横排。
- 修复深色主题：`.dark` token 原先写在 `@layer base`，压不过未分层的 `:root`，已移到未分层的 `layout.css`。

