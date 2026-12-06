"""能力域（SPEC-0024）—— Tool / MCP / Skill 的注册、启停与执行位置。

不 import agentscope / opensandbox / fastapi；探测与调用走 `ports.CapabilityRunner`。
"""

from devops_agent.capability.models import (
    Capability as Capability,
)
from devops_agent.capability.models import (
    CapabilityError as CapabilityError,
)
from devops_agent.capability.models import (
    CapabilityTool as CapabilityTool,
)
from devops_agent.capability.models import (
    EffectiveCapabilities as EffectiveCapabilities,
)
from devops_agent.capability.service import (
    CapabilityService as CapabilityService,
)
from devops_agent.capability.service import (
    CapabilityServiceFactory as CapabilityServiceFactory,
)
from devops_agent.capability.service import (
    open_service as open_service,
)
from devops_agent.capability.service import (
    resolve_effective as resolve_effective,
)
from devops_agent.capability.skills import (
    SkillPayload as SkillPayload,
)
from devops_agent.capability.skills import (
    load_skill_dir as load_skill_dir,
)
from devops_agent.capability.skills import (
    load_skill_zip as load_skill_zip,
)

__all__ = [
    "Capability",
    "CapabilityError",
    "CapabilityService",
    "CapabilityServiceFactory",
    "CapabilityTool",
    "EffectiveCapabilities",
    "SkillPayload",
    "load_skill_dir",
    "load_skill_zip",
    "open_service",
    "resolve_effective",
]
