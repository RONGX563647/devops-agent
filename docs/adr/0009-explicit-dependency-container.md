# ADR-0009：显式依赖容器与强类型应用状态

- 状态：Accepted
- 日期：2026-12-06
- 决策者：项目所有者
- 相关：ADR-0004（网关职责拆分）、ADR-0006（模块化单体）、ADR-0007（内聚优先）

## 背景

`app/main.py` 是唯一的组合根，但它把三类东西混在一起：

1. **依赖装配**：把运行时、设置、记录器、挂起态、工作区服务、能力工厂逐个写进
   `app.state`，共 13 个字符串键；
2. **状态机**：执行面就绪与否被拆成 `execution`、`sandbox_pending`、`sandbox_error`
   三个字段，`/ready` 与 `sandbox_ready()` 各自重新拼装；
3. **生命周期**：lifespan 里直接 `ensure()`、起后台任务、装子进程补丁、收尾。

消费方（`conversation` / `capability` / `workspace` / `telemetry`）只能
`getattr(app.state, key, default)`，拼错键名不会在装配期报错；测试想注入替身也只能
直接写 `app.state.xxx`。ADR-0004 当时写「不引入 DI 容器」，理由是注入点只有 3 个；
现在键已增加到 13 个、消费方 7 个，那个前提不再成立。

## 决策

引入**显式依赖容器**，但不引入第三方 DI 框架：

### 1. 强类型 `AppState` 就是 `app.state`

`app/container.py` 定义 `AppState` 数据类，`create_app()` 把它直接装到 `app.state`。
字段名与旧键保持一致，因此：

- 既有测试/嵌入式入口的 `app.state.runtime = ...` 仍然有效，写入的就是容器读到的
  同一份对象，不需要双写，也不会出现「两套真相」；
- 消费方按属性访问，不再需要 `getattr(..., default)` 的静默降级。

### 2. 容器只做「按类型取已注册实现」

`ApplicationContainer` 维护一张 `类型 → provider` 表：

- `resolve(type)`：必需服务，缺失抛 `ServiceMissing`；
- `resolve_optional(type)`：可选服务（例如尚未初始化的沙箱）；
- provider 每次现读 `AppState`，生命周期替换 runtime 后解析立即生效；
- 没有反射、没有装饰器注入、没有自动构造——「谁提供了什么」在
  `_providers()` 一张表里全部可见。

### 3. 跨环消费走 `ports` 的只读协议

`app` 是 ring 5，`conversation` / `capability` / `workspace` / `telemetry` 在更低环，
按 D1 不能 import 组合根。因此 `ports/container.py` 定义：

- `Container`：解析协议；
- `AppStatus`：就绪 / 沙箱错误 / 执行面的只读快照；
- `Readiness`：`initializing | ready | failed`，替代三个字段的拼装；
- `QualitySamples` / `CapabilityHealth`：旁路供应者，避免 telemetry/conversation
  反向依赖 evaluation/capability；
- `container_of(host)`：duck typing 从 `request.app.state` 取容器，不 import FastAPI。

### 4. 就绪状态收敛

`AppState.readiness` 是唯一事实源；`sandbox_pending` 保留为派生属性（旧测试兼容），
真正的迁移只发生在 `ExecutionLifecycle`（后续提交）里。

## 影响

受益：

| 指标 | 之前 | 之后 |
|---|---|---|
| `app.state` 字符串键散落 | 7 个模块 / 13 键 | 1 个容器 + 1 个状态类 |
| 就绪判定实现 | 2 处各拼 3 字段 | `Readiness` + `AppStatus` |
| 缺失装配的报错时机 | 请求期 `RuntimeError` | 解析期 `ServiceMissing` |
| 单文件最大导入边 | 20（`app/main.py`） | 16（`app/routes.py`） |

代价：

- 消费方多一行 `container_of(request)`，并需要给局部变量写类型注解（mypy
  `type-abstract` 不允许把 Protocol 类当 `type[T]` 的实参）；
- `ApplicationContainer.install()` 会把 `app.state` 换成 `AppState`，第三方中间件若
  依赖 Starlette `State` 的私有 `_state` 需要显式迁移（仓库内无此用法）；
- 新增一个 ADR 与一张 provider 表，阅读成本换来了显式化。

## 不做什么

- **不引入 dependency-injector / punq 等第三方容器**：依赖图小，显式表更易审；
- **不做自动扫描注册**：路由、服务都必须显式列出，禁止「看起来没有注册点」；
- **不替换 FastAPI 的 `Depends`**：请求级依赖仍由 FastAPI 负责，容器只管理进程级
  单例；
- **不为了 DI 拆小文件**：`AppState` 与容器放在同一个模块，按变更原因而非行数切分。
