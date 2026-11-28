"""telemetry 适配器层 —— 对外部世界的实现：SQLite 读写与 HTTP 只读端点。

分层约定：

- `sqlite/`：唯一可写 `runs` / `spans` / `input_stages` / `eval_scores` 的地方；
  `repository` 管 SQL 与连接，`recorder` 把事件流聚合成 run + spans；
- `http.py`：只读查询与人工反馈端点，由装配根 `include_router` 挂载。

为什么适配器集中在一处：SQL 与 HTTP 形状是「最容易随外部变化的东西」，
把它们和领域计算分开，领域才能在无数据库、无框架环境里单测。

拥有的表：`runs`、`spans`、`input_stages`、`eval_scores`。其他模块只能读，
不能写（D7 表所有权）；单 SQLite 文件可以共享，但 SQL 不跨模块表。

发布事件：本层不发布领域事件；`recorder` 只消费 runtime 已转译的事件 dict。

并发约定：sqlite3 连接默认绑定创建线程，而「挂起 → 确认」跨两个请求 / 线程，
因此每次操作都开短连接，绝不复用长连接（复用会直接抛 thread 归属错误）。

允许依赖：`devops_agent.contract` / `records` / `ports` / `config`、`domain`、
`application`。禁止依赖 `gateway` / `memory` / `workspace` 等业务模块；
`http.py` 只在装配根被 import，不被任何用例反向依赖。

测试约定：适配器测试直接构造临时库（`DEVOPS_AGENT_DB_PATH` 指向 tmp），
不需要起整个 FastAPI 应用；HTTP 端点用 TestClient 覆盖，不连真实网络。

依赖方向：`application` → `adapters` 是单向的；`adapters` 不得 import
`application`，避免用例与 IO 互相纠缠。

明确不做：业务规则、健康分算法、成本换算、HTTP 请求校验（那些在
`domain/` 与 `application/`）。
"""

from __future__ import annotations

from devops_agent.telemetry.adapters.sqlite import PendingStore as PendingStore
from devops_agent.telemetry.adapters.sqlite import RunRecorder as RunRecorder
from devops_agent.telemetry.adapters.sqlite import (
    connect as connect,
)
from devops_agent.telemetry.adapters.sqlite import (
    default_db_path as default_db_path,
)
from devops_agent.telemetry.adapters.sqlite import (
    init_db as init_db,
)
from devops_agent.telemetry.adapters.sqlite import repository as repository
from devops_agent.telemetry.adapters.sqlite import (
    utc_now as utc_now,
)

__all__ = [
    "PendingStore",
    "RunRecorder",
    "connect",
    "default_db_path",
    "init_db",
    "repository",
    "utc_now",
]
