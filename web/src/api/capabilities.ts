/** 能力中心 API（SPEC-0024 §6.6）：会话页只读，用来回答「这一轮手里有什么」。
 *
 * 启停、探测、导入这些写操作留在能力中心自己的页面；这里三个 GET 都不改状态，
 * 所以不需要失效重取以外的缓存策略。
 */

import type {
  CapabilityKind,
  CapabilityList,
  EffectiveCapabilities,
  ToolPreflight,
} from '../types';
import { getJson } from './http';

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
export function fetchEffectiveCapabilities(
  options: { sessionId?: string; profile?: string } = {},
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
