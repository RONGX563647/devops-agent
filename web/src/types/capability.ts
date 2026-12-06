/** 能力域（SPEC-0024）的前端类型：对齐 `/api/capabilities*` 的稳定形状。
 *
 * 只描述「读」得到的东西：能力的启停、探测与导入是能力中心自己的写接口，
 * 会话页只是把「这一轮模型手里有什么」照实说清楚。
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
