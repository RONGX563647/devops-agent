"""密钥域：输入里认出的凭据在这里加密存放，并在工具边界按需注入。

对外只暴露四件事——写、取、列、删，以及一个给工具中间件用的解析函数；
加密细节与密钥来源都收在 `vault` 里，调用方不需要知道。
"""

from devops_agent.security.capture import (
    Captured,
    capture_output,
    find_secrets,
)
from devops_agent.security.vault import (
    PLACEHOLDER_RE,
    SecretMeta,
    SecretVault,
    get_vault,
    inject,
    mask,
    placeholder,
    reset_vault,
    resolver,
)

# `middleware` 依赖 agentscope，故意不在包初始化时 import：
# `input` 等无框架层会 import 本包取 redaction/vault，提前 import 会把框架拖进来。
# 需要时显式 `from devops_agent.security import middleware`。

__all__ = [
    "PLACEHOLDER_RE",
    "Captured",
    "SecretMeta",
    "SecretVault",
    "capture_output",
    "find_secrets",
    "get_vault",
    "inject",
    "mask",
    "middleware",
    "placeholder",
    "redaction",
    "reset_vault",
    "resolver",
]
