/**
 * 观测 API 客户端：只做 fetch + JSON 解析，缓存/轮询交给 TanStack Query。
 *
 * 这个文件同时是 `api/` 的公共出口：传输层在 `http.ts`，评测接口在
 * `openjudge.ts`，调用点统一从 `api/client` 引入，避免改一次分层就动几十个 import。
 */

import type {
  Attachment,
  Breakdown,
  ConfigDomain,
  ConfigIndex,
  ConfigTree,
  CostMetrics,
  Health,
  HealthMetrics,
  InputStage,
  ModelCapability,
  ModelConfig,
  ModelLayers,
  ModelPatch,
  ModelPreview,
  ModelsAggregate,
  PendingState,
  PermissionCatalog,
  ProviderCheck,
  ProviderDraft,
  ProviderModels,
  ProviderProbeResult,
  ProvidersPayload,
  Run,
  RunHealth,
  RunList,
  SecretMeta,
  SecretValue,
  SearchToolStatus,
  Span,
  SessionModelConfig,
  Summary,
  TimePoint,
} from '../types';
import { getJson, sendJson } from './http';

export { ApiError } from './http';
export * from './openjudge';
export * from './memory';
export * from './workspaces';

export interface RunQuery {
  domain?: string;
  status?: string;
  /** 工作区视图只取归属该工作区的运行；空/省略 = 全局。 */
  workspace_id?: string;
  limit?: number;
  offset?: number;
}

export function fetchRuns(q: RunQuery = {}): Promise<RunList> {
  const params = new URLSearchParams();
  if (q.domain) params.set('domain', q.domain);
  if (q.status) params.set('status', q.status);
  if (q.workspace_id) params.set('workspace_id', q.workspace_id);
  if (q.limit) params.set('limit', String(q.limit));
  if (q.offset) params.set('offset', String(q.offset));
  const suffix = params.toString();
  return getJson<RunList>(`/api/runs${suffix ? `?${suffix}` : ''}`);
}

/** 上传一份文件：服务端抽好正文后只回元信息，正文不回传浏览器。 */
export async function uploadAttachment(file: File): Promise<Attachment> {
  const form = new FormData();
  form.append('file', file);
  const resp = await fetch('/api/attachments', { method: 'POST', body: form });
  if (!resp.ok) {
    // 413 是体积超限：把服务端的原因透出来，比「请求失败」有用得多
    const detail = resp.status === 413 ? '文件超过上传上限' : `上传失败 ${resp.status}`;
    throw new Error(detail);
  }
  return (await resp.json()) as Attachment;
}

export async function deleteAttachment(id: string): Promise<void> {
  await fetch(`/api/attachments/${id}`, { method: 'DELETE' });
}

export function fetchSecrets(): Promise<SecretMeta[]> {
  return getJson<SecretMeta[]>('/api/secrets');
}

export async function deleteSecret(name: string): Promise<void> {
  const resp = await fetch(`/api/secrets/${encodeURIComponent(name)}`, { method: 'DELETE' });
  if (!resp.ok) throw new Error(`删除失败 ${resp.status}`);
}

/** 受控读回一条凭据明文；每次调用服务端都会记一次使用。 */
export function fetchSecretValue(name: string): Promise<SecretValue> {
  return getJson<SecretValue>(`/api/secrets/${encodeURIComponent(name)}/value`);
}

export function fetchRun(id: number): Promise<Run> {
  return getJson<Run>(`/api/runs/${id}`);
}

/** 本部署开放的权限档位：前端只能用这里列出来的，越权档服务端会 403。 */
export function fetchPermissions(): Promise<PermissionCatalog> {
  return getJson<PermissionCatalog>('/api/permissions');
}

/** 刷新后恢复挂起态：必须带 session_id，服务端会校验归属。 */
export function fetchPending(runId: number, sessionId: string): Promise<PendingState> {
  return getJson<PendingState>(
    `/run/${runId}/pending?session_id=${encodeURIComponent(sessionId)}`,
  );
}

export function fetchSpans(id: number): Promise<Span[]> {
  return getJson<Span[]>(`/api/runs/${id}/spans`);
}

export function fetchInputStages(id: number): Promise<InputStage[]> {
  return getJson<InputStage[]>(`/api/runs/${id}/input-stages`);
}

export function fetchRunHealth(id: number): Promise<RunHealth> {
  return getJson<RunHealth>(`/api/runs/${id}/health`);
}

/** 观测接口的工作区参数统一拼装：省略时保持全局口径。 */
function workspaceQuery(workspaceId?: string | null): string {
  return workspaceId ? `&workspace_id=${encodeURIComponent(workspaceId)}` : '';
}

export function fetchMetricsHealth(limit = 200, workspaceId?: string | null): Promise<HealthMetrics> {
  return getJson<HealthMetrics>(
    `/api/metrics/health?limit=${limit}${workspaceQuery(workspaceId)}`,
  );
}

export function fetchBreakdown(workspaceId?: string | null): Promise<Breakdown> {
  return getJson<Breakdown>(`/api/metrics/breakdown${workspaceId ? `?workspace_id=${encodeURIComponent(workspaceId)}` : ''}`);
}

/** 成本 / 性能：按模型分组的 token、耗时、首 token 与成本。 */
export function fetchCostMetrics(limit = 500, workspaceId?: string | null): Promise<CostMetrics> {
  return getJson<CostMetrics>(
    `/api/metrics/cost?limit=${limit}${workspaceQuery(workspaceId)}`,
  );
}

export function fetchSummary(workspaceId?: string | null): Promise<Summary> {
  return getJson<Summary>(
    `/api/metrics/summary${workspaceId ? `?workspace_id=${encodeURIComponent(workspaceId)}` : ''}`,
  );
}

export function fetchTimeseries(days = 7, workspaceId?: string | null): Promise<TimePoint[]> {
  return getJson<TimePoint[]>(
    `/api/metrics/timeseries?days=${days}${workspaceQuery(workspaceId)}`,
  );
}

/** 工具注册表导出的 schema：Inspector 的「Schema」页签据此展示参数定义。 */
export interface ToolSchema {
  type: string;
  function: {
    name: string;
    description?: string;
    parameters?: unknown;
  };
}

/** 按档位取 schema：放开档实际挂了 Write/Edit，写死只读会让 Schema 页签答错。
 *
 * 带 session 时后端会再合并能力域：只有开启且就绪的 MCP 工具才会出现在返回里，
 * 会话页据此展示「这一轮真正挂上的工具」，而不是全量注册表。
 */
export function fetchToolSchemas(profile?: string, session?: string): Promise<ToolSchema[]> {
  const params = new URLSearchParams();
  if (profile) params.set('profile', profile);
  if (session) params.set('session_id', session);
  const text = params.toString();
  return getJson<ToolSchema[]>(`/api/tools/schema${text ? `?${text}` : ''}`);
}

/** 一个工具在上下文里占多少，以及它完整声明了什么。 */
export interface AgentToolContext {
  name: string;
  description: string;
  /** schema 序列化后的字符数：上下文的大头就在这里。 */
  schema_chars: number;
  tokens: number;
  parameters: Record<string, unknown>;
}

/** 本轮对话动手前手里有的东西：系统提示词、工具 schema、前缀指纹。 */
export interface AgentContext {
  /** 这一轮实际使用的权限档位；工具集随它变化。 */
  profile: string;
  profile_label: string;
  system_prompt: string;
  system_prompt_chars: number;
  system_prompt_tokens: number;
  tools: AgentToolContext[];
  tools_chars: number;
  tools_tokens: number;
  /** 系统提示 + 工具 schema 的 token 估算：能命中缓存的就是这一段。 */
  prefix_tokens: number;
  /** 前缀指纹：变了说明这一枪必然从缓存读不到。 */
  prefix_fingerprint: string;
  /** 档位约束：追加在每次请求的最后一条消息里，不占前缀。 */
  policy_note: string;
  policy_note_tokens: number;
  workdir: string;
}

export function fetchContext(session?: string): Promise<AgentContext> {
  const suffix = session ? `?session=${encodeURIComponent(session)}` : '';
  return getJson<AgentContext>(`/api/context${suffix}`);
}

export async function postFeedback(
  runId: number,
  score: number,
  comment: string,
): Promise<{ id: number; run_id: number; score: number }> {
  const resp = await fetch(`/api/feedback/${runId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ score, comment, source: 'human' }),
  });
  if (!resp.ok) {
    throw new Error(`反馈失败 ${resp.status}`);
  }
  return (await resp.json()) as { id: number; run_id: number; score: number };
}

export interface PermissionSwitchResult {
  session_id: string;
  permission: string;
  /** 已热替换当前实例；false 表示没有活跃实例，下一轮才装配。 */
  applied: boolean;
  effective_from: string;
}

/** 会话中切档：服务端原地改权限上下文与工具集，当前流继续跑。 */
export async function switchSessionPermission(
  sessionId: string,
  permission: string,
  webSearch?: boolean,
): Promise<PermissionSwitchResult> {
  const resp = await fetch(`/api/session/${encodeURIComponent(sessionId)}/permission`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, permission, web_search: webSearch }),
  });
  if (!resp.ok) {
    throw new Error(`切档失败 ${resp.status}`);
  }
  return (await resp.json()) as PermissionSwitchResult;
}

/** 运行时模式：Echo 兜底时前端要把它显式说出来，否则回显会被当成「答非所问」 */
export function fetchHealth(): Promise<Health> {
  return getJson<Health>('/health');
}

/** 联网工具是否可用：按钮的 disabled 态与 title 都由这里决定，不在前端猜。 */
export function fetchSearchToolStatus(): Promise<SearchToolStatus> {
  return getJson<SearchToolStatus>('/api/tools/search');
}

// --- 模型参数 -----------------------------------------------------------


/** 当前生效参数 + 逐项来源。带 session 时把该会话的覆盖一起算进来。 */
export function fetchModelConfig(session?: string, domain?: string): Promise<ModelConfig> {
  const params = new URLSearchParams();
  if (session) params.set('session', session);
  if (domain) params.set('domain', domain);
  const suffix = params.toString();
  return getJson<ModelConfig>(`/api/model-config${suffix ? `?${suffix}` : ''}`);
}

/** 改部署默认（影响所有会话）。patch 里给 null 表示「重置该项为下层默认」。 */
export function patchModelConfig(
  patch: ModelPatch,
  version?: number,
): Promise<ModelConfig> {
  return sendJson<ModelConfig>('/api/model-config', 'PATCH', { patch, version });
}

/** 四层原始值：界面用它画「这个值到底从哪来」的完整链路。 */
export function fetchModelLayers(session?: string, domain?: string): Promise<ModelLayers> {
  const params = new URLSearchParams();
  if (session) params.set('session', session);
  if (domain) params.set('domain', domain);
  const suffix = params.toString();
  return getJson<ModelLayers>(`/api/model-config/layers${suffix ? `?${suffix}` : ''}`);
}

/** 清除部署默认里的覆盖项，回落到 yaml / env / 框架默认。 */
export function resetModelConfig(
  body: { keys?: string[]; all?: boolean },
): Promise<ModelConfig> {
  return sendJson<ModelConfig>('/api/model-config/reset', 'POST', body);
}

/** 只改这个会话（合并语义）。运行中也能改：服务端原地热替换。 */
export function patchSessionModelConfig(
  sessionId: string,
  overrides: ModelPatch,
): Promise<SessionModelConfig> {
  return sendJson<SessionModelConfig>(
    `/api/session/${encodeURIComponent(sessionId)}/model-config`,
    'PATCH',
    { overrides, session_id: sessionId },
  );
}

/** 清空该会话的全部覆盖。 */
export function clearSessionModelConfig(sessionId: string): Promise<SessionModelConfig> {
  return sendJson<SessionModelConfig>(
    `/api/session/${encodeURIComponent(sessionId)}/model-config`,
    'DELETE',
  );
}


// --- 网关与模型目录（SPEC-0018）------------------------------------------

/** 已配置网关清单。响应里只有 host 与 key 指纹，没有 key —— 这一屏常被截屏。 */
export function fetchProviders(): Promise<ProvidersPayload> {
  return getJson<ProvidersPayload>('/api/providers');
}

/** 某网关的模型列表。缓存优先；发现失败也是 200，由 `code` 说明原因。 */
export function fetchProviderModels(providerId: string): Promise<ProviderModels> {
  return getJson<ProviderModels>(`/api/providers/${encodeURIComponent(providerId)}/models`);
}

/** 强制绕过缓存重取（用户点了刷新）。 */
export function refreshProviderModels(providerId: string): Promise<ProviderModels> {
  return sendJson<ProviderModels>(
    `/api/providers/${encodeURIComponent(providerId)}/models/refresh`,
    'POST',
  );
}

/** 单模型能力卡：窗口、输出上限、参数 schema 与逐字段来源。
 *
 * 逐段编码而不是整体 `encodeURIComponent`：模型 id 可能是 `models/gemini-2.5-pro`
 * 或 `anthropic/claude-sonnet-4`，把 `/` 编成 `%2F` 会让后端把它当成一个整体名字。
 */
export function fetchModelCapability(
  providerId: string,
  model: string,
): Promise<ModelCapability> {
  const segments = model.split('/').map(encodeURIComponent).join('/');
  return getJson<ModelCapability>(
    `/api/providers/${encodeURIComponent(providerId)}/models/${segments}`,
  );
}


// --- 配置中心（ADR-0005）-------------------------------------------------

/** 域清单 + 存储位置：面板首页用它决定显示「写到哪里」。 */
export function fetchConfigIndex(): Promise<ConfigIndex> {
  return getJson<ConfigIndex>('/api/config');
}

/** 单个域的生效值 / 默认值 / 来源 / 边界。 */
export function fetchConfigDomain(domain: string): Promise<ConfigDomain> {
  return getJson<ConfigDomain>(`/api/config/${encodeURIComponent(domain)}`);
}

/** 增量写入：`null` 表示删掉覆盖、回落到下层；`version` 用于乐观锁。 */
export function patchConfigDomain(
  domain: string,
  patch: Record<string, unknown>,
  version: number,
): Promise<ConfigDomain> {
  return sendJson<ConfigDomain>(`/api/config/${encodeURIComponent(domain)}`, 'PATCH', {
    patch,
    version,
  });
}

/** 恢复默认：给 keys 只清这几项，all=true 清全部。 */
export function resetConfigDomain(
  domain: string,
  body: { keys?: string[]; all?: boolean },
): Promise<ConfigDomain> {
  return sendJson<ConfigDomain>(`/api/config/${encodeURIComponent(domain)}/reset`, 'POST', body);
}

/** 全量配置树：逐键的值 / 来源 / 存储 / 生效时机（SPEC-0027）。 */
export function fetchConfigTree(): Promise<ConfigTree> {
  return getJson<ConfigTree>('/api/config/tree');
}

/** 导出该域的覆盖项 yaml：可直接进 PR 评审。 */
export async function exportConfigYaml(domain: string): Promise<string> {
  const resp = await fetch(`/api/config/${encodeURIComponent(domain)}/export`);
  if (!resp.ok) throw new Error(`导出失败 ${resp.status}`);
  return resp.text();
}

// --- 网关写入口 / 聚合模型 / 草稿预览（SPEC-0022）-------------------------

/** 跨网关模型列表：会话里的选择器只发这一个请求。 */
export function fetchModels(
  params: { q?: string; provider?: string; refresh?: boolean; limit?: number } = {},
): Promise<ModelsAggregate> {
  const search = new URLSearchParams();
  if (params.q) search.set('q', params.q);
  if (params.provider) search.set('provider', params.provider);
  if (params.refresh) search.set('refresh', 'true');
  if (params.limit) search.set('limit', String(params.limit));
  const suffix = search.toString();
  return getJson<ModelsAggregate>(`/api/models${suffix ? `?${suffix}` : ''}`);
}

/** 编辑页需要的一条完整配置（地址与 key 变量名）。 */
export function fetchProviderDraft(id: string): Promise<ProviderDraft> {
  return getJson<ProviderDraft>(`/api/providers/${encodeURIComponent(id)}/draft`);
}

export interface ProviderWriteBody {
  provider: ProviderDraft;
  /** 内容摘要：写入前必须与文件当前版本一致，否则 409。 */
  expected_version: string;
  default?: string;
}

/** 写网关的结果：新版本号 + 本次落进 `.env` 的变量名（没写为空）。 */
export interface ProviderWriteResult {
  version: string;
  key_env?: string;
}

/** 草稿探活：还没保存的配置也能先试一下连接与凭据。 */
export function probeProvider(body: {
  kind: string;
  base_url: string;
  api_key_ref: string;
  api_key_source?: string;
  discover?: string;
}): Promise<ProviderProbeResult> {
  return sendJson<ProviderProbeResult>('/api/providers/probe', 'POST', body);
}

/** 新增网关：成功 201，`providers.yaml` 立即重写并热加载。 */
export function createProvider(body: ProviderWriteBody): Promise<ProviderWriteResult> {
  return sendJson<ProviderWriteResult>('/api/providers', 'POST', body);
}

/** 改网关：`id` 在服务端取自路径，传了也不生效。 */
export function updateProvider(
  id: string,
  body: ProviderWriteBody,
): Promise<ProviderWriteResult> {
  return sendJson<ProviderWriteResult>(`/api/providers/${encodeURIComponent(id)}`, 'PATCH', body);
}

/** 删网关：删默认网关时必须给 `reassign_to`。 */
export async function deleteProvider(
  id: string,
  expectedVersion: string,
  reassignTo?: string,
): Promise<{ version: string }> {
  const search = new URLSearchParams({ expected_version: expectedVersion });
  if (reassignTo) search.set('reassign_to', reassignTo);
  const resp = await fetch(`/api/providers/${encodeURIComponent(id)}?${search.toString()}`, {
    method: 'DELETE',
  });
  if (!resp.ok) {
    const payload = (await resp.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(JSON.stringify(payload?.detail ?? resp.status));
  }
  return (await resp.json()) as { version: string };
}

/** 探活：拉一次上游 `/models`，不写文件。 */
export function checkProvider(id: string): Promise<ProviderCheck> {
  return sendJson<ProviderCheck>(`/api/providers/${encodeURIComponent(id)}/check`, 'POST');
}

/** 草稿预览：算「如果保存会怎样」，不落库。 */
export function previewModelConfig(
  patch: ModelPatch,
  session?: string,
): Promise<ModelPreview> {
  return sendJson<ModelPreview>('/api/model-config/preview', 'POST', { patch, session });
}
