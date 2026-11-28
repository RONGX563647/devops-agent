"""telemetry 模块 —— 运行记录、span、健康分与只读观测 API。

职责（不变量）：

- 拥有 `runs` / `spans` / `input_stages` / `eval_scores` 四张表，是它们唯一的写入方；
- 通过 `ports.RunTracker` 向 conversation 提供同步的运行生命周期，
  conversation 只依赖端口，不 import 本模块的适配器；
- 只依赖共享内核（`contract` / `records` / `ports` / `config`），不依赖业务模块。

目录与导航：

- `domain/`：纯计算（健康分 scoring、单价 pricing、失败聚类 failures）；
- `application/`：用例（成本报表 cost、悬挂 run 回收 recovery）；
- `adapters/sqlite/`：SQLite 仓储与事件记录器；
- `adapters/http.py`：`/api/runs`、`/api/metrics/*`、`/api/feedback/*` 只读端点。

公共面（`__all__`）：装配根需要构造 `RunRecorder` / `PendingStore` 并用
`repository` 读取；其余模块在 Phase 4 前暂按 `repository` 门面读取，之后改走端口。

明确不做：会话编排、HTTP 请求校验、模型调用。
"""

from __future__ import annotations

# 先接入适配器：application 层的读取依赖 sqlite.repository，顺序保持稳定。
from devops_agent.telemetry.adapters.sqlite import (
    MAX_SPAN_TEXT as MAX_SPAN_TEXT,
)
from devops_agent.telemetry.adapters.sqlite import (
    PendingStore as PendingStore,
)
from devops_agent.telemetry.adapters.sqlite import (
    RunRecorder as RunRecorder,
)
from devops_agent.telemetry.adapters.sqlite import (
    connect as connect,
)
from devops_agent.telemetry.adapters.sqlite import (
    default_db_path as default_db_path,
)
from devops_agent.telemetry.adapters.sqlite import (
    init_db as init_db,
)
from devops_agent.telemetry.adapters.sqlite import (
    repository as repository,
)
from devops_agent.telemetry.adapters.sqlite import (
    utc_now as utc_now,
)
from devops_agent.telemetry.application import (
    ORPHAN_AFTER_SECONDS as ORPHAN_AFTER_SECONDS,
)
from devops_agent.telemetry.application import (
    ORPHAN_REASON as ORPHAN_REASON,
)
from devops_agent.telemetry.application import (
    cost_payload as cost_payload,
)
from devops_agent.telemetry.application import (
    reap_orphan_runs as reap_orphan_runs,
)

__all__ = [
    "MAX_SPAN_TEXT",
    "ORPHAN_AFTER_SECONDS",
    "ORPHAN_REASON",
    "PendingStore",
    "RunRecorder",
    "connect",
    "cost_payload",
    "default_db_path",
    "init_db",
    "reap_orphan_runs",
    "repository",
    "utc_now",
]
