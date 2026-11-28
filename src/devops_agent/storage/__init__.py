"""共享持久化层：进程内唯一 SQLite 连接、建表与读写门面。

为什么独立成模块：runs/spans/memory/workspace/settings 共用同一个库文件，
连接与表结构必须只有一份。把它放在 `telemetry` 会让能力模块为了读自己的表
反向依赖观测模块；放在共享内核的适配层，依赖方向变成
`能力模块 / telemetry → storage → contract/records`，没有环。

职责：

- `repository`：按域拆分的读写函数（runs / spans / memory / workspaces / settings）；
- `connect` / `default_db_path` / `init_db`：连接与建表；
- 业务模块不写 SQL，只调用这里按域导出的函数。

明确不做：健康分、成本换算、HTTP。
"""

from __future__ import annotations

from devops_agent.storage import repository as repository
from devops_agent.storage.repository import connect as connect
from devops_agent.storage.repository import default_db_path as default_db_path
from devops_agent.storage.repository import init_db as init_db

__all__ = [
    "connect",
    "default_db_path",
    "init_db",
    "repository",
]
