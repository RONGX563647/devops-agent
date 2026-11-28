/** 能力中心（SPEC-0024 §4 / §6.6）：字段名与后端 `Capability.to_dict()` 一一对应。 */

export type CapabilityKind = 'mcp' | 'skill';
export type CapabilityTransport = 'stdio' | 'http' | 'sse';
/** `remote` 只用于 http/sse：请求不落在本机或沙箱，没有可选的执行位置。 */
export type CapabilityPlacement = 'local' | 'opensandbox' | 'auto' | 'remote';
export type CapabilityHealth = 'unknown' | 'ready' | 'unhealthy' | 'failed';
export type BindingScope = 'global' | 'workspace' | 'session';

/** 已发现的 MCP 工具；`exposed` 是加了 `mcp__<server>__` 命名空间后的模型可见名。 */
export interface CapabilityTool {
  name: string;
  exposed: string;
  description: string;
  read_only: boolean;
}

/** 绑定行只存差异：没有该行就沿用更宽范围的取值。 */
export interface CapabilityBinding {
  scope: BindingScope;
  scope_id: string;
  enabled: boolean;
  updated_at: string;
}

/** 对外 spec 不含敏感值：env / header 只有引用名或 `***` 掩码。 */
export interface CapabilitySpec {
  command?: string;
  args?: string[];
  url?: string;
  source?: string;
  entry?: string;
  required_tools?: string[];
  file_manifest?: string[];
  has_scripts?: boolean;
  env_refs?: Record<string, string>;
  header_refs?: Record<string, string>;
}

export interface CapabilityItem {
  id: string;
  kind: CapabilityKind;
  name: string;
  description: string;
  transport: CapabilityTransport | null;
  placement: CapabilityPlacement;
  enabled: boolean;
  health: CapabilityHealth;
  last_error: string;
  last_probe_at: string | null;
  created_at: string;
  updated_at: string;
  tool_count: number;
  write_tool_count: number;
  /** 随仓库发布、默认开启的内置能力；只能停用不能删除。 */
  builtin?: boolean;
  tools: CapabilityTool[];
  bindings: CapabilityBinding[];
  spec: CapabilitySpec;
  /** 当前请求带 `session_id` 时，该能力在本会话是否真正暴露。 */
  effective: boolean;
}

export interface CapabilityAuditEntry {
  id: number;
  action: string;
  actor: string;
  detail: unknown;
  at: string;
}

export interface CapabilityDetail extends CapabilityItem {
  audit: CapabilityAuditEntry[];
}

export interface CapabilityList {
  items: CapabilityItem[];
}

/** 新增 / 编辑 MCP 的请求体；与后端 `McpBody` 对齐。 */
export interface CapabilityDraft {
  name: string;
  description: string;
  transport: CapabilityTransport;
  placement: CapabilityPlacement;
  command?: string;
  args?: string[];
  env?: Record<string, string>;
  url?: string;
  headers?: Record<string, string>;
}

/** 探测返回的原始工具：`input_schema` 只在本次预览里展示，不落前端缓存。 */
export interface ProbeTool {
  name: string;
  description: string;
  input_schema: unknown;
  read_only: boolean;
}

export interface ProbeResult {
  tools: ProbeTool[];
}

export interface EffectiveTool {
  name: string;
  description: string;
  read_only: boolean;
  /** 提供该工具的能力 id。 */
  source: string;
}

export interface EffectiveSkill {
  id: string;
  name: string;
  placement: CapabilityPlacement;
}

export interface HiddenCapability {
  id: string;
  reason: string;
}

/** 链接导入的单项结果；`error` 非空表示该项未生效。 */
export interface LinkInstallItem {
  kind?: CapabilityKind;
  name: string;
  id?: string;
  health?: CapabilityHealth;
  enabled?: boolean;
  active?: boolean;
  error?: string;
  error_code?: string;
}

export interface LinkInstallResult {
  kind: CapabilityKind;
  host?: string;
  /** 技能结果在顶层，MCP 结果在 items 里。 */
  items?: LinkInstallItem[];
  name?: string;
  id?: string;
  health?: CapabilityHealth;
  enabled?: boolean;
  active?: boolean;
  error?: string;
  error_code?: string;
}

export interface EffectiveCapabilities {
  tools: EffectiveTool[];
  skills: EffectiveSkill[];
  hidden: HiddenCapability[];
}
