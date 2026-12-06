/** 能力域（SPEC-0024）的前端类型：对齐 `/api/capabilities*` 的稳定形状。
 *
 * 读与写都在这里：列表 / 生效面是读，`McpDraft`、`LinkImportResult` 是写请求与回执。
 * 写操作失败时后端给 `{code, message}`，前端只负责翻译成人话。
 */

export type CapabilityKind = 'mcp' | 'skill';

/** 会话 / 工作区级覆盖；global 由能力自身的 `enabled` 表达。 */
export interface CapabilityBinding {
  scope: string;
  scope_id: string;
  enabled: boolean;
}

/** MCP 探测到的单个工具；`exposed` 是加命名空间后模型可见的名字。 */
export interface CapabilityTool {
  name: string;
  exposed: string;
  description: string;
  read_only: boolean;
}

/** 工具入参 schema：只建模详情页要读的几个键，未知部分原样保留。 */
export interface ToolInputSchema {
  type?: string;
  properties?: Record<string, { type?: string; description?: string }>;
  required?: string[];
  [key: string]: unknown;
}

/** 详情里的工具：比列表多一份入参，用来回答「这个工具要传什么」。 */
export interface CapabilityToolDetail extends CapabilityTool {
  input_schema: ToolInputSchema;
}

/** 技能落在宿主上的一个文件；`size` 读不到时为 `null`（不假装是 0）。 */
export interface CapabilityFile {
  path: string;
  sha256: string;
  size: number | null;
}

/** 技能的具体信息：装在哪、有哪些文件、SKILL.md 写了什么。 */
export interface SkillDetail {
  local_path: string;
  entry: string;
  source: string;
  has_scripts: boolean;
  required_tools: string[];
  files: CapabilityFile[];
  content: string;
  content_truncated: boolean;
  /** SKILL.md 是否真的读到了（导入后被删、权限不足都会是 false）。 */
  readable: boolean;
}

/** MCP 的具体信息：怎么起来的、要哪些环境变量与请求头（值永远不出现）。 */
export interface McpDetail {
  command: string;
  args: string[];
  url: string;
  env_keys: string[];
  header_keys: string[];
}

interface CapabilityDetailBase extends Omit<CapabilityItem, 'tools' | 'kind'> {
  tools: CapabilityToolDetail[];
}

/** 详情：`detail` 的形状由 `kind` 决定，调用方按 kind 收窄后不必再判空。 */
export type CapabilityDetail = CapabilityDetailBase &
  ({ kind: 'skill'; detail: SkillDetail } | { kind: 'mcp'; detail: McpDetail });

/** 一条能力注册记录：技能与 MCP 共用同一形状，靠 `kind` 分开。 */
export interface CapabilityItem {
  id: string;
  kind: CapabilityKind;
  name: string;
  description: string;
  transport: string | null;
  placement: string;
  enabled: boolean;
  /** `ready` 之外都不可暴露；具体值不在前端枚举，按文本降级展示。 */
  health: string;
  last_error: string;
  last_probe_at: string | null;
  created_at: string;
  updated_at: string;
  tool_count: number;
  write_tool_count: number;
  tools: CapabilityTool[];
  /** 内置技能（随发布包提供，不是用户导入的）。 */
  builtin: boolean;
  bindings: CapabilityBinding[];
  spec: Record<string, unknown>;
  /** 列表端点按 `session_id` 算出的「本会话是否打开」。 */
  effective: boolean;
}

export interface CapabilityList {
  items: CapabilityItem[];
}

/** 本轮暴露的 MCP 工具；`source` 是提供它的能力 id。 */
export interface EffectiveTool {
  name: string;
  description: string;
  read_only: boolean;
  source: string;
}

export interface EffectiveSkill {
  id: string;
  name: string;
  placement: string;
}

/** 三重闸门未通过的原因：绑定关 / 探测未就绪 / 权限档不允许。 */
export type HiddenReason = 'disabled' | 'unhealthy' | 'permission';

export interface HiddenCapability {
  id: string;
  reason: HiddenReason | (string & {});
}

export interface EffectiveCapabilities {
  tools: EffectiveTool[];
  skills: EffectiveSkill[];
  hidden: HiddenCapability[];
}

/** 单个工具的外部依赖就绪情况。 */
export interface ToolReadiness {
  tool: string;
  binary: string;
  available: boolean;
  path: string | null;
  install_hint: string;
}

export interface ToolPreflight {
  ok: boolean;
  tools: ToolReadiness[];
  missing: string[];
}

/** 新增 MCP 的表单草稿：`args` 一行一个，`env`/`headers` 是 `KEY=VALUE` 行。 */
export interface McpDraft {
  name: string;
  description: string;
  transport: 'stdio' | 'http' | 'sse';
  placement: 'local' | 'opensandbox' | 'auto' | 'remote';
  command: string;
  args: string[];
  url: string;
  headers: Record<string, string>;
  env: Record<string, string>;
}

/** `links/import` 的逐项结果：单项失败只跳过该项，不该整批报错。 */
export interface LinkImportItem {
  id?: string;
  name: string;
  error?: string;
  error_code?: string;
}

export interface LinkImportResult {
  kind: string;
  host?: string;
  items: LinkImportItem[];
}

/** 启停 / 绑定的范围：global 由能力自身的 `enabled` 表达，不需要 scope_id。 */
export type CapabilityScope = 'global' | 'workspace' | 'session';
