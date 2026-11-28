"""telemetry 领域层 —— 纯计算，不碰 sqlite、不 import HTTP / 框架。

这一层只吃数据模型（`records`）与配置策略，输出可解释的分数与聚类：

- `scoring/`：健康分（执行 / 效率 / 质量 / 安全四维 + 覆盖率与置信度）；
- `pricing.py`：模型单价表与成本换算（单价来自 `config/model_prices.yaml`）；
- `failures.py`：把 run 级异常与逐次调用报错聚成同一个失败榜。

边界（不变量）：

- 禁止 import `devops_agent.telemetry.adapters`：领域计算不能反向依赖存储；
  API 适配器读库后把 `RunRecord` / `SpanRecord` 传进来；
- 禁止 import `fastapi` / `agentscope`：这一层要能在无框架环境里单测；
- 只导出纯函数与值对象，公共面控制在 15 个以内。

明确不做：SQL、连接管理、路由、日志落库。
"""

from __future__ import annotations

from devops_agent.telemetry.domain.failures import (
    MAX_REASON_TEXT as MAX_REASON_TEXT,
)
from devops_agent.telemetry.domain.failures import (
    failure_clusters as failure_clusters,
)
from devops_agent.telemetry.domain.failures import (
    reason_line as reason_line,
)
from devops_agent.telemetry.domain.pricing import (
    PriceRule as PriceRule,
)
from devops_agent.telemetry.domain.pricing import (
    PriceTable as PriceTable,
)
from devops_agent.telemetry.domain.pricing import (
    load_prices as load_prices,
)
from devops_agent.telemetry.domain.scoring import (
    SCORING_VERSION as SCORING_VERSION,
)
from devops_agent.telemetry.domain.scoring import (
    HealthReport as HealthReport,
)
from devops_agent.telemetry.domain.scoring import (
    aggregate as aggregate,
)
from devops_agent.telemetry.domain.scoring import (
    deficits as deficits,
)
from devops_agent.telemetry.domain.scoring import (
    dimension_averages as dimension_averages,
)
from devops_agent.telemetry.domain.scoring import (
    distribution as distribution,
)
from devops_agent.telemetry.domain.scoring import (
    grade_counts as grade_counts,
)
from devops_agent.telemetry.domain.scoring import (
    latency_budget as latency_budget,
)
from devops_agent.telemetry.domain.scoring import (
    percentile as percentile,
)
from devops_agent.telemetry.domain.scoring import (
    report_run as report_run,
)

__all__ = [
    "MAX_REASON_TEXT",
    "SCORING_VERSION",
    "HealthReport",
    "PriceRule",
    "PriceTable",
    "aggregate",
    "deficits",
    "dimension_averages",
    "distribution",
    "failure_clusters",
    "grade_counts",
    "latency_budget",
    "load_prices",
    "percentile",
    "reason_line",
    "report_run",
]
