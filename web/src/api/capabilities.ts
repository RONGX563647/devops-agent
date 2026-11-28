/** 能力中心 API（SPEC-0024 §6.6）：只做请求与错误映射，缓存交给 TanStack Query。 */
import { ApiError, getJson, sendJson } from './http';
import type {
  BindingScope,
  CapabilityAuditEntry,
  CapabilityDetail,
  CapabilityDraft,
  CapabilityItem,
  CapabilityKind,
  CapabilityList,
  EffectiveCapabilities,
  LinkInstallResult,
  ProbeResult,
} from '../types/capability';

const BASE = '/api/capabilities';

/** 绑定覆盖的写入范围：`global` 走 enable/disable，这里只允许更窄的两级。 */
export interface BindingPatch {
  scope: Exclude<BindingScope, 'global'>;
  scope_id: string;
  enabled: boolean;
}

function path(id: string, suffix = ''): string {
  return `${BASE}/${encodeURIComponent(id)}${suffix}`;
}

/** 把 FastAPI 的 `{detail:{code,message}}` 翻成可展示的 ApiError。 */
async function fail(resp: Response): Promise<ApiError> {
  const payload = (await resp.json().catch(() => null)) as { detail?: unknown } | null;
  const detail = payload?.detail ?? null;
  let message = `请求失败 ${resp.status}`;
  if (detail && typeof detail === 'object') {
    const body = detail as { code?: unknown; message?: unknown };
    if (typeof body.message === 'string' && body.message) message = body.message;
    else if (typeof body.code === 'string' && body.code) message = body.code;
  }
  return new ApiError(message, resp.status, detail);
}

export function fetchCapabilities(
  kind?: CapabilityKind,
  q?: string,
  sessionId?: string,
): Promise<CapabilityList> {
  const params = new URLSearchParams();
  if (kind) params.set('kind', kind);
  if (q) params.set('q', q);
  if (sessionId) params.set('session_id', sessionId);
  const suffix = params.toString();
  return getJson<CapabilityList>(`${BASE}${suffix ? `?${suffix}` : ''}`);
}

export function fetchCapability(id: string): Promise<CapabilityDetail> {
  return getJson<CapabilityDetail>(path(id));
}

export function createCapability(body: CapabilityDraft): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>(BASE, 'POST', body);
}

export function updateCapability(id: string, body: CapabilityDraft): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>(path(id), 'PUT', body);
}

/** 软删除：204 无正文，`sendJson` 会解析失败，所以单独处理。 */
export async function deleteCapability(id: string): Promise<void> {
  const resp = await fetch(path(id), { method: 'DELETE' });
  if (!resp.ok) throw await fail(resp);
}

export function probeCapability(id: string): Promise<ProbeResult> {
  return sendJson<ProbeResult>(path(id, '/probe'), 'POST');
}

export function enableCapability(
  id: string,
  scope: BindingScope = 'global',
  scopeId = '',
): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>(path(id, '/enable'), 'POST', { scope, scope_id: scopeId });
}

export function disableCapability(
  id: string,
  scope: BindingScope = 'global',
  scopeId = '',
): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>(path(id, '/disable'), 'POST', { scope, scope_id: scopeId });
}

export function setCapabilityBinding(id: string, body: BindingPatch): Promise<CapabilityItem> {
  return sendJson<CapabilityItem>(path(id, '/binding'), 'PUT', body);
}

export function fetchEffectiveCapabilities(
  sessionId: string,
  profile = 'workspace',
): Promise<EffectiveCapabilities> {
  const params = new URLSearchParams({ session_id: sessionId, profile });
  return getJson<EffectiveCapabilities>(`${BASE}/effective?${params.toString()}`);
}

/** 导入技能：multipart 由浏览器自己带 boundary，绝不能手写 Content-Type。 */
export async function importSkill(form: FormData): Promise<CapabilityItem> {
  const resp = await fetch(`${BASE}/skills/import`, { method: 'POST', body: form });
  if (!resp.ok) throw await fail(resp);
  return (await resp.json()) as CapabilityItem;
}

/** 一键安装：技能 zip 或 MCP 配置 JSON；只接受公网 HTTPS。 */
export function importCapabilityLink(body: {
  link: string;
  placement?: 'auto' | 'local' | 'opensandbox';
  enable?: boolean;
  scope?: 'global' | 'session';
  session_id?: string;
}): Promise<LinkInstallResult> {
  return sendJson<LinkInstallResult>(`${BASE}/links/import`, 'POST', body);
}

export async function fetchCapabilityAudit(
  id: string,
  limit = 20,
): Promise<CapabilityAuditEntry[]> {
  const data = await getJson<{ items: CapabilityAuditEntry[] }>(
    `${path(id, '/audit')}?limit=${limit}`,
  );
  return data.items;
}
