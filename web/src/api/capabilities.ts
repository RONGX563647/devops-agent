/** 能力中心 API（SPEC-0024 §6.6）：读清单 + 会话内增删启停。
 *
 * 会话页既是「这一轮手里有什么」的唯一出口，就也得能改：技能与 MCP 的添加、
 * 全局启停、会话级覆盖、重新探测与删除都在这里，页面不必再跳去一个还不存在的
 * 能力中心。写操作一律悲观更新：探测成功才翻转，失败由调用方回滚提示。
 */

import type {
  CapabilityDetail,
  CapabilityItem,
  CapabilityKind,
  CapabilityList,
  CapabilityScope,
  CapabilityTool,
  EffectiveCapabilities,
  LinkImportResult,
  McpDraft,
  ToolPreflight,
} from '../types';
import { getJson, sendForm, sendJson, sendVoid } from './http';

function query(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value);
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

/** 能力清单；带 `sessionId` 时每项会多一个 `effective`（本会话是否打开）。 */
export function fetchCapabilities(
  options: { kind?: CapabilityKind; sessionId?: string } = {},
): Promise<CapabilityList> {
  return getJson<CapabilityList>(
    `/api/capabilities${query({ kind: options.kind, session_id: options.sessionId })}`,
  );
}

/** 三重闸门之后的真实暴露面；`hidden` 说明每项为什么没进来。 */
export function fetchEffectiveCapabilities(  options: { sessionId?: string; profile?: string } = {},
): Promise<EffectiveCapabilities> {
  return getJson<EffectiveCapabilities>(
    `/api/capabilities/effective${query({
      session_id: options.sessionId,
      profile: options.profile,
    })}`,
  );
}

/** 外部依赖预检：哪个工具缺哪个可执行文件。 */
export function fetchToolPreflight(): Promise<ToolPreflight> {
  return getJson<ToolPreflight>('/api/tools/preflight');
}

/** 单条详情：工具入参、技能文件与 SKILL.md 正文（展开卡片时才拉）。 */
export function fetchCapabilityDetail(id: string): Promise<CapabilityDetail> {
  return getJson<CapabilityDetail>(`/api/capabilities/${encodeURIComponent(id)}`);
}

/** 新增 MCP：先落库（关闭态）再探测，探测失败仍返回 201 + `health=failed`。 */
export function createMcp(draft: McpDraft): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>('/api/capabilities', 'POST', draft);
}

/** 导入技能：zip 上传（`source=upload`）或服务器本地路径（`source=path`）。 */
export function importSkill(
  options: { file: File } | { path: string },
  placement: 'local' | 'opensandbox' | 'auto' = 'local',
): Promise<CapabilityItem> {
  const form = new FormData();
  form.append('placement', placement);
  if ('file' in options) {
    form.append('source', 'upload');
    form.append('file', options.file);
  } else {
    form.append('source', 'path');
    form.append('path', options.path);
  }
  return sendForm<CapabilityItem>('/api/capabilities/skills/import', form);
}

/** 一键安装：`skill+https://…zip` 或 `mcp+https://…json`；逐项回执。 */
export function importCapabilityLink(
  link: string,
  options: {
    placement?: 'auto' | 'local' | 'opensandbox';
    enable?: boolean;
    scope?: 'global' | 'session';
    sessionId?: string;
  } = {},
): Promise<LinkImportResult> {
  return sendJson<LinkImportResult>('/api/capabilities/links/import', 'POST', {
    link,
    placement: options.placement ?? 'auto',
    enable: options.enable ?? true,
    scope: options.scope ?? 'global',
    session_id: options.sessionId ?? '',
  });
}

/** 启用 / 停用：`scope=global` 走能力自身的 enabled，其余范围写覆盖行。 */
export function setCapabilityEnabled(
  id: string,
  enabled: boolean,
  options: { scope?: CapabilityScope; scopeId?: string } = {},
): Promise<CapabilityItem> {
  const scope = options.scope ?? 'global';
  const body = { scope, scope_id: scope === 'global' ? '' : (options.scopeId ?? '') };
  const path = `/api/capabilities/${encodeURIComponent(id)}/${enabled ? 'enable' : 'disable'}`;
  return sendJson<CapabilityItem>(path, 'POST', body);
}

/** 会话 / 工作区级覆盖：只影响该范围，不动全局意图（下一轮生效）。 */
export function setCapabilityBinding(
  id: string,
  scope: 'workspace' | 'session',
  scopeId: string,
  enabled: boolean,
): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>(`/api/capabilities/${encodeURIComponent(id)}/binding`, 'PUT', {
    scope,
    scope_id: scopeId,
    enabled,
  });
}

/** 撤销覆盖，回到全局意图（幂等）。 */
export function clearCapabilityBinding(
  id: string,
  scope: 'workspace' | 'session',
  scopeId: string,
): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>(
    `/api/capabilities/${encodeURIComponent(id)}/binding${query({ scope, scope_id: scopeId })}`,
    'DELETE',
  );
}

/** 同步探测；失败抛 409，`last_error` 里是原因。 */
export function probeCapability(id: string): Promise<{ tools: CapabilityTool[] }> {
  return sendJson<{ tools: CapabilityTool[] }>(
    `/api/capabilities/${encodeURIComponent(id)}/probe`,
    'POST',
  );
}

/** 软删除（204）；仍在启用时后端 409，要求先停用。 */
export function deleteCapability(id: string): Promise<void> {
  return sendVoid(`/api/capabilities/${encodeURIComponent(id)}`, 'DELETE');
}
