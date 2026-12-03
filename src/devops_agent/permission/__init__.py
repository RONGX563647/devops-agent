"""权限模块：档位声明、风险分级、确认规则与路径守卫。

职责与不变量：

- `model` / `presets` / `paths` / `risk` / `rules` / `shell` 均为纯数据或纯函数，
  不 import agentscope，可在无框架环境单测；
- `compile` 是唯一的框架适配点（把档位编译成 AgentScope `PermissionContext`），
  故意**不在本文件 import**：`prompt_lint` 等「不得依赖框架」的层会 import 本包，
  提前 import compile 会把 agentscope 拖进它们的依赖闭包；
- `decide` 是离线判定，同样依赖框架，只给题库 lint 用。

因此跨模块消费者从包根取纯数据符号；需要框架编译时显式
`from devops_agent.permission import compile`（子模块，不经过本文件的 import）。
"""

from __future__ import annotations

from devops_agent.permission import paths as paths
from devops_agent.permission.confirm import (
    ConfirmDecision as ConfirmDecision,
)
from devops_agent.permission.confirm import (
    PendingCall as PendingCall,
)
from devops_agent.permission.confirm import (
    classify as classify,
)
from devops_agent.permission.confirm import (
    effective_scope as effective_scope,
)
from devops_agent.permission.confirm import (
    parse_decisions as parse_decisions,
)
from devops_agent.permission.confirm import (
    pending_call as pending_call,
)
from devops_agent.permission.confirm import (
    rule_content_for as rule_content_for,
)
from devops_agent.permission.decision import (
    ALLOW as ALLOW,
)
from devops_agent.permission.decision import (
    ASK as ASK,
)
from devops_agent.permission.decision import (
    DENY as DENY,
)
from devops_agent.permission.decision import (
    LAYER_ENGINE as LAYER_ENGINE,
)
from devops_agent.permission.decision import (
    LAYER_GUARD as LAYER_GUARD,
)
from devops_agent.permission.decision import (
    LAYER_PROFILE as LAYER_PROFILE,
)
from devops_agent.permission.decision import (
    Decision as Decision,
)
from devops_agent.permission.decision import (
    DecisionBuffer as DecisionBuffer,
)
from devops_agent.permission.model import (
    ALLOW_PREFIXES as ALLOW_PREFIXES,
)
from devops_agent.permission.model import (
    PROFILES as PROFILES,
)
from devops_agent.permission.model import (
    PermissionProfile as PermissionProfile,
)
from devops_agent.permission.presets import (
    UnknownProfile as UnknownProfile,
)
from devops_agent.permission.presets import (
    available as available,
)
from devops_agent.permission.presets import (
    default_profile as default_profile,
)
from devops_agent.permission.presets import (
    resolve as resolve,
)
from devops_agent.permission.risk import command_of as command_of
from devops_agent.permission.risk import display_input as display_input
from devops_agent.permission.risk import display_limit as display_limit

__all__ = [
    "ALLOW",
    "ALLOW_PREFIXES",
    "ASK",
    "ConfirmDecision",
    "DENY",
    "Decision",
    "DecisionBuffer",
    "LAYER_ENGINE",
    "LAYER_GUARD",
    "LAYER_PROFILE",
    "PROFILES",
    "PendingCall",
    "PermissionProfile",
    "UnknownProfile",
    "available",
    "classify",
    "command_of",
    "display_input",
    "display_limit",
    "compile",
    "decide",
    "default_profile",
    "effective_scope",
    "parse_decisions",
    "paths",
    "pending_call",
    "resolve",
    "rule_content_for",
]
