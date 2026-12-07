from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from devops_agent.config.memory_policy import MemoryPolicy as MemoryPolicy

_DEFAULT_DANGER_PATTERNS: tuple[str, ...] = (
    r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f",
    r"rm\s+-[a-zA-Z]*f[a-zA-Z]*r",
    r":\s*\(\s*\)\s*\{",
    "mkfs",
    r"dd\s+if=",
    "shutdown",
    "reboot",
    r"chmod\s+-R\s+0?777",
    r">\s*/dev/sd",
)
_DEFAULT_WRITE_PATTERNS: tuple[str, ...] = (
    r"sed\s+-i",
    r">>?",
    r"\btouch\b",
    r"\bmkdir\b",
    r"\brm\b",
    r"\bmv\b",
    r"\bcp\b",
    r"\btee\b",
)
_DEFAULT_SCOPES: tuple[str, ...] = ("once", "exact", "prefix")


class RiskPolicy(BaseModel):
    danger_patterns: list[str] = Field(default_factory=lambda: list(_DEFAULT_DANGER_PATTERNS))
    write_patterns: list[str] = Field(default_factory=lambda: list(_DEFAULT_WRITE_PATTERNS))

    @model_validator(mode="after")
    def _check_compilable(self) -> RiskPolicy:
        for name in ("danger_patterns", "write_patterns"):
            for pattern in getattr(self, name):
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"confirm.risk.{name} 含非法正则 {pattern!r}: {exc}") from exc
        return self


class RulePolicy(BaseModel):
    scopes: list[str] = Field(default_factory=lambda: list(_DEFAULT_SCOPES))

    subcommand_programs: list[str] = Field(
        default_factory=lambda: [
            "git",
            "gh",
            "npm",
            "pnpm",
            "yarn",
            "npx",
            "pip",
            "uv",
            "poetry",
            "cargo",
            "go",
            "docker",
            "docker-compose",
            "kubectl",
            "helm",
            "terraform",
            "make",
            "dotnet",
            "mvn",
            "gradle",
            "apt",
            "apt-get",
            "brew",
            "systemctl",
            "journalctl",
            "az",
            "aws",
            "gcloud",
            "conda",
            "alembic",
        ]
    )

    separators: list[str] = Field(default_factory=lambda: ["&&", "||", ";", "|", "\n"])

    wrappers: list[str] = Field(
        default_factory=lambda: [
            "timeout",
            "time",
            "nice",
            "nohup",
            "stdbuf",
            "env",
            "command",
            "exec",
        ]
    )

    never_persist: list[str] = Field(
        default_factory=lambda: [
            "rm",
            "rmdir",
            "mkfs",
            "dd",
            "shutdown",
            "reboot",
            "chmod",
            "chown",
            "sudo",
            "su",
        ]
    )
    never_persist_interpreters: list[str] = Field(
        default_factory=lambda: ["bash", "sh", "zsh", "fish", "cmd", "powershell", "pwsh"]
    )

    python_programs: list[str] = Field(default_factory=lambda: ["python", "python3", "py"])

    @model_validator(mode="after")
    def _check_scopes(self) -> RulePolicy:
        if not self.scopes:
            raise ValueError("confirm.rules.scopes 不能为空")
        if len(set(self.scopes)) != len(self.scopes):
            raise ValueError("confirm.rules.scopes 不得重复")
        return self


class ConfirmPolicy(BaseModel):
    display_limit: int = Field(default=2000, ge=200, le=20_000)
    risk: RiskPolicy = Field(default_factory=RiskPolicy)
    rules: RulePolicy = Field(default_factory=RulePolicy)


class RuntimePolicy(BaseModel):
    confirm: ConfirmPolicy = Field(default_factory=ConfirmPolicy)


class GatewayStreamPolicy(BaseModel):
    ask_limit: int = Field(default=3, ge=1, le=20)

    park_ttl_seconds: int = Field(default=600, ge=30, le=86_400)

    settle_rounds: int = Field(default=2, ge=0, le=5)

    heartbeat_seconds: float = Field(default=15.0, ge=1, le=120)

    on_counter_unavailable: Literal["reject", "park"] = "reject"


class GatewaySessionsPolicy(BaseModel):
    max_entries: int = Field(default=16, ge=1, le=256)


class GatewayPolicy(BaseModel):
    stream: GatewayStreamPolicy = Field(default_factory=GatewayStreamPolicy)
    sessions: GatewaySessionsPolicy = Field(default_factory=GatewaySessionsPolicy)


class SandboxDockerPolicy(BaseModel):
    base_image: str = Field(default="python:3.11-slim", min_length=1)

    extra_pip: list[str] = Field(default_factory=list)

    env: dict[str, str] = Field(default_factory=dict)

    gateway_port: int = Field(default=5600, ge=1, le=65_535)


class SandboxOpensandboxPolicy(BaseModel):
    image: str = Field(default="python:3.11-slim", min_length=1)

    domain: str = ""
    protocol: Literal["http", "https"] = "https"

    request_timeout_seconds: float = Field(default=60.0, gt=0)

    timeout_seconds: int = Field(default=1800, gt=0)
    gateway_port: int = Field(default=5600, ge=1, le=65_535)

    env: dict[str, str] = Field(default_factory=dict)

    extra_pip: list[str] = Field(default_factory=list)

    resource: dict[str, str] = Field(default_factory=dict)
    network_policy: dict[str, object] = Field(default_factory=dict)
    entrypoint: list[str] = Field(default_factory=list)

    require_git: bool = True

    per_session_worktree: bool = True

    max_session_worktrees: int = Field(default=8, ge=1, le=64)


class SandboxPolicy(BaseModel):
    mode: Literal["local", "docker", "opensandbox", "auto"] = "local"

    required: bool = False

    ttl_seconds: int = Field(default=900, gt=0)
    docker: SandboxDockerPolicy = Field(default_factory=SandboxDockerPolicy)
    opensandbox: SandboxOpensandboxPolicy = Field(default_factory=SandboxOpensandboxPolicy)


class TokenizerSettings(BaseModel):
    family: Literal["cl100k", "o200k", "qwen", "generic"] = "generic"

    precision: Literal["estimate", "exact"] = "estimate"
    cjk_per_token: float | None = Field(default=None, gt=0, le=10)
    letter_per_token: float | None = Field(default=None, gt=0, le=20)
    symbol_per_token: float | None = Field(default=None, gt=0, le=10)
    per_message_overhead: int = Field(default=4, ge=0, le=20)


class ModelSettings(BaseModel):
    name: str = ""

    provider: str = ""

    context_size: int = Field(default=128_000, ge=8192, le=2_000_000)

    context_auto: bool | None = None

    context_calibrated: bool = False

    model_max_retries: int = Field(default=3, ge=0, le=5)
    agent_max_retries: int = Field(default=3, ge=0, le=5)

    max_iters: dict[str, int] = Field(default_factory=lambda: {"default": 12})

    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1)
    top_p: float | None = Field(default=None, gt=0, le=1)
    reasoning_effort: str | None = None
    thinking_enable: bool | None = None
    parallel_tool_calls: bool = True

    trigger_ratio: float = Field(default=0.8, gt=0, le=0.9)
    reserve_ratio: float = Field(default=0.1, gt=0, lt=0.9)
    context_buffer_ratio: float = Field(default=0.2, ge=0, le=1)

    tokenizer: TokenizerSettings = Field(default_factory=TokenizerSettings)

    def max_iters_for(self, domain: str) -> int:
        return int(self.max_iters.get(domain, self.max_iters.get("default", 12)))

    @model_validator(mode="after")
    def _check_ratios(self) -> ModelSettings:
        if self.reserve_ratio >= self.trigger_ratio:
            raise ValueError("model.reserve_ratio 必须小于 model.trigger_ratio")
        return self


class QualityGates(BaseModel):
    coverage_fail_under: int = 80
    complexity_threshold: int = 10
    mutation_score: int = 70
    dead_code_min_confidence: int = 80


class HealthWeights(BaseModel):
    execution: float = 0.35
    efficiency: float = 0.25
    quality: float = 0.25
    safety: float = 0.15


class HealthPolicy(BaseModel):
    weights: HealthWeights = Field(default_factory=HealthWeights)

    latency_baseline_ms: int = 5000
    per_step_baseline_ms: int = 6000

    latency_exponent: float = 0.6

    token_baseline_per_call: int = 12_000
    token_exponent: float = 0.5

    efficiency_split: dict[str, float] = Field(
        default_factory=lambda: {"latency": 0.7, "tokens": 0.3}
    )

    source_weights: dict[str, float] = Field(
        default_factory=lambda: {"human": 1.0, "judge": 0.8, "openjudge": 0.7, "rule": 0.6}
    )
    quality_prior: float = 0.5
    quality_prior_weight: float = 1.0

    grades: dict[str, int] = Field(default_factory=lambda: {"A": 90, "B": 80, "C": 70, "D": 60})


class InputPolicy(BaseModel):
    fetch_timeout_seconds: float = Field(default=5.0, gt=0, le=60)

    fetch_max_bytes: int = Field(default=512 * 1024, ge=4096, le=32 * 1024 * 1024)

    max_file_bytes: int = Field(default=256 * 1024, ge=4096, le=32 * 1024 * 1024)

    max_references: int = Field(default=5, ge=1, le=50)

    max_redirects: int = Field(default=3, ge=0, le=10)

    allow_private_addresses: bool = False

    allowed_ports: list[int] = Field(default_factory=lambda: [80, 443])

    allowed_hosts: list[str] = Field(default_factory=list)
    denied_hosts: list[str] = Field(default_factory=list)

    per_url_chars: int = Field(default=8000, ge=200, le=200_000)

    min_chars: int = Field(default=400, ge=0, le=100_000)

    min_total_chars: int = Field(default=1200, ge=0, le=200_000)

    total_chars: int = Field(default=24_000, ge=1000, le=400_000)

    total_ms: int = Field(default=8000, ge=500, le=120_000)

    head_ratio: float = Field(default=0.7, gt=0, le=1)

    injection_scan: bool = True

    wrap_untrusted: bool = True


class WorkspacePolicy(BaseModel):
    enabled: bool = False
    root: str = ""
    allow_local_import: bool = False

    allowed_local_roots: list[str] = Field(default_factory=list)
    allow_git_import: bool = True
    git_clone_timeout_sec: int = Field(default=120, ge=10, le=900)
    max_workspaces: int = Field(default=10, ge=1, le=200)
    require_clean_on_delete: bool = True
    default_profile: str = "workspace"

    sandbox_binding: bool = True

    authority: Literal["host"] = "host"
    seed_max_bytes: int = Field(default=64 * 1024 * 1024, ge=1024)
    seed_timeout_sec: int = Field(default=300, ge=10, le=1800)
    sync_timeout_sec: int = Field(default=120, ge=5, le=900)
    patch_max_bytes: int = Field(default=16 * 1024 * 1024, ge=1024)

    seed_strategy: Literal["ff-only", "reset"] = "ff-only"

    seed_exclude: list[str] = Field(
        default_factory=lambda: [
            ".env",
            ".env.*",
            "*.pem",
            "*.key",
            "*.p12",
            "secrets/**",
            "**/credentials*",
        ]
    )


class CapabilityPolicy(BaseModel):
    enabled: bool = True
    allow_local_exec: bool = False
    allow_path_import: bool = False

    seed_builtins: bool = True

    allow_link_import: bool = True
    link_timeout_seconds: int = Field(default=10, ge=1, le=60)
    probe_timeout_seconds: int = Field(default=8, ge=1, le=120)
    max_servers: int = Field(default=20, ge=1, le=200)
    max_skills: int = Field(default=50, ge=1, le=500)
    max_tools_per_server: int = Field(default=64, ge=1, le=512)
    max_tools_total: int = Field(default=128, ge=1, le=1024)
    max_skill_bytes: int = Field(default=5_000_000, ge=1000)
    skill_roots: list[str] = Field(default_factory=list)


__all__ = [
    "CapabilityPolicy",
    "ConfirmPolicy",
    "GatewayPolicy",
    "GatewaySessionsPolicy",
    "GatewayStreamPolicy",
    "HealthPolicy",
    "HealthWeights",
    "InputPolicy",
    "MemoryPolicy",
    "ModelSettings",
    "QualityGates",
    "RiskPolicy",
    "RulePolicy",
    "RuntimePolicy",
    "SandboxDockerPolicy",
    "SandboxOpensandboxPolicy",
    "SandboxPolicy",
    "WorkspacePolicy",
]
