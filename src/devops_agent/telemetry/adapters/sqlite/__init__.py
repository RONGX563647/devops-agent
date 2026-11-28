"""telemetry 的 SQLite 适配器 —— 唯一读写运行数据的实现。

拆成两半，各管一件事：

- `repository/`：连接管理、建表、SQL 读写；业务代码不直接写 SQL；
- `recorder/`：消费事件 dict 流，把 START / END 配对成 span 并回填 run 汇总。

设计约束（ADR-0001）：

- 只用 stdlib sqlite3，零新依赖；
- 数据库路径由 `DEVOPS_AGENT_DB_PATH` 覆盖，默认落在已 gitignore 的 `workspace/`；
- 表间外键 ON DELETE CASCADE，删除 run 时 spans / eval_scores 一并清理；
- 连接默认绑定线程，挂起→确认跨请求，因此每次操作都开短连接、不复用长连接。

公开面：

- `RunRecorder`：`ports.RunTracker` 的同步实现，由装配根注入 conversation；
- `PendingStore`：`ports.PendingRunStore` 的同步实现；
- `repository`：按需取用的读写门面（Phase 4 会把能力模块的读取改走端口）。

拥有的表：`runs`、`spans`、`input_stages`、`eval_scores`。写只发生在这里，
读取方不得跨模块直接拼 SQL。

允许依赖：`devops_agent.contract` / `records` / `ports` / `config`。禁止依赖
`gateway` / `fastapi` / 任何业务模块；`recorder` 只消费普通 dict 事件，
不 import agentscope。

测试约定：每个用例用临时 DB 文件，避免共享连接与线程归属问题。

事件：`recorder` 消费的是 runtime 已转译的普通 dict，不认识 agentscope 事件类型；
事件缺失或未知都静默跳过，不影响会话。

迁移注记：Phase 4 起能力模块不再直接读 `repository`，改走各自端口；本层保留
`repository` 门面作为过渡，直到端口覆盖全部读路径。明确不做：健康分、成本换算、SSE 帧拼装。
"""

from __future__ import annotations

# 先绑定 repository：recorder 与 pending_store 都依赖这个属性，顺序不能反。
from devops_agent.telemetry.adapters.sqlite import repository as repository
from devops_agent.telemetry.adapters.sqlite.pending_store import PendingStore as PendingStore
from devops_agent.telemetry.adapters.sqlite.recorder import MAX_SPAN_TEXT as MAX_SPAN_TEXT
from devops_agent.telemetry.adapters.sqlite.recorder import RunRecorder as RunRecorder
from devops_agent.telemetry.adapters.sqlite.recorder import utc_now as utc_now
from devops_agent.telemetry.adapters.sqlite.repository import connect as connect
from devops_agent.telemetry.adapters.sqlite.repository import (
    default_db_path as default_db_path,
)
from devops_agent.telemetry.adapters.sqlite.repository import init_db as init_db

__all__ = [
    "MAX_SPAN_TEXT",
    "PendingStore",
    "RunRecorder",
    "connect",
    "default_db_path",
    "init_db",
    "repository",
    "utc_now",
]
