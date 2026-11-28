"""telemetry 应用层 —— 用例编排：读库、调用领域计算、组装只读报表。

这一层介于端口与领域之间：

- `cost.py`：按模型聚合 token 与耗时，再用 `domain.pricing` 的单价换算成本；
- `recovery.py`：启动期回收上次进程留下的悬挂 run。

不变量与边界：

- 只依赖 `domain` 与 `adapters.sqlite.repository` 的读接口，不直接写 HTTP；
- HTTP 形状（Pydantic 模型、状态码）留在 `adapters/http.py`；
- 业务失败原因、口径版本等「为什么」写在函数 docstring 里，不在函数中间堆注释。

为什么需要用例层：路由只该做「取参数 → 调用例 → 渲染」，而成本换算、悬挂回收
这类跨多张表的编排既不属于纯领域，也不该塞进路由；放在这里可以脱离 HTTP 单测。

拥有的表：只读 `runs` / `spans`（回收会更新 `runs.status`，是唯一例外）。
发布事件：不发布；启动回收是同步副作用。

允许依赖：`devops_agent.config`（口径 / 单价）、`devops_agent.records`（记录模型）、
`domain.scoring`、`domain.pricing`、`adapters.sqlite.repository`。禁止依赖
`gateway` / `fastapi`：用例要能在没有请求上下文时单测。

幂等性：`reap_orphan_runs` 可重复调用，只会把「已超时且仍在跑」的 run 标记为
`orphaned`；`cost_payload` 是纯读，不产生副作用。

错误处理：读库失败直接冒泡给 HTTP 适配器（由它映射成 5xx），这里不吞异常，
否则报表会静默变成空数据，比报错更难排查。

调用示例（启动期回收）：
    from devops_agent.telemetry.application import (
        ORPHAN_AFTER_SECONDS,
        reap_orphan_runs,
    )
    reaped = reap_orphan_runs(grace_seconds=ORPHAN_AFTER_SECONDS)

明确不做：路由注册、请求校验、前端字段拼装、领域公式。
"""

from __future__ import annotations

from devops_agent.telemetry.application.cost import cost_payload as cost_payload
from devops_agent.telemetry.application.recovery import (
    ORPHAN_AFTER_SECONDS as ORPHAN_AFTER_SECONDS,
)
from devops_agent.telemetry.application.recovery import (
    ORPHAN_REASON as ORPHAN_REASON,
)
from devops_agent.telemetry.application.recovery import (
    reap_orphan_runs as reap_orphan_runs,
)

# 应用层对外只暴露两个用例与回收常量；其余内部辅助函数保持私有，
# 避免适配器绕开用例直接拼报表。
__all__ = [
    "ORPHAN_AFTER_SECONDS",
    "ORPHAN_REASON",
    "cost_payload",
    "reap_orphan_runs",
]
