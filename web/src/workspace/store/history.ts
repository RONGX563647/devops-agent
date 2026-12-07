import { fetchRuns, fetchSpans } from '../../api/client';
import type { ChatMessage, ProcessEntry, ProcessKind, Run, Span } from '../../types';
import { parseWebAccess } from '../web-access';
import { listStoredSessions, type StoredSession } from '../history';
import { toSessionTitle } from '../sidebar-utils';
import { emit, ensureEntry, entries, type Entry } from './state';

const SPAN_KIND: Record<Span['type'], ProcessKind> = {
  model: 'model',
  tool: 'tool',
  memory: 'memory',
  permission: 'control',
};

const MEMORY_LABEL: Record<string, string> = {
  'memory.retrieve': '检索',
  'memory.trim': '裁剪',
  'memory.compress': '压缩',
  'memory.write': '写入',
  'memory.assemble': '装配',
};

function spanDetail(span: Span): string {
  if (span.status === 'error') return span.error || span.output || '';
  return span.output || '';
}

function spanLabel(span: Span): string {
  if (span.type === 'memory') return MEMORY_LABEL[span.name] ?? span.name;
  if (span.type === 'model') return span.name || '模型调用';
  if (span.type === 'permission') return span.name || '权限确认';
  return span.name || '工具';
}

function spanTimes(run: Run, span: Span): { at: string; endedAt: string | null } | null {
  const base = Date.parse(run.started_at);
  if (Number.isNaN(base)) return null;
  const offset = Math.max(0, span.start_offset_ms);
  const duration = Math.max(0, span.duration_ms ?? 0);
  return {
    at: new Date(base + offset).toISOString(),
    endedAt: duration > 0 ? new Date(base + offset + duration).toISOString() : null,
  };
}

function spanTokens(span: Span): { tokensIn: number; tokensOut: number; cacheTokens: number } {
  return {
    tokensIn: span.input_tokens ?? 0,
    tokensOut: span.output_tokens ?? 0,
    cacheTokens: span.cache_input_tokens ?? 0,
  };
}

function spanToStep(run: Run, span: Span): ProcessEntry | null {
  const times = spanTimes(run, span);
  if (!times) return null;
  const detail = spanDetail(span);
  return {
    id: `span-${run.id}-${span.id}`,
    kind: SPAN_KIND[span.type] ?? 'control',
    label: spanLabel(span),
    detail,
    state: span.status === 'error' ? 'error' : 'success',
    ...times,
    toolName: span.type === 'tool' ? span.name : undefined,
    args: span.input || undefined,
    result: detail || undefined,
    ...spanTokens(span),
  };
}

async function stepsOf(run: Run): Promise<ProcessEntry[]> {
  const spans = await fetchSpans(run.id).catch(() => [] as Span[]);
  const ordered = [...spans].sort(
    (a, b) => (a.seq ?? a.start_offset_ms) - (b.seq ?? b.start_offset_ms),
  );
  return ordered
    .map((span) => spanToStep(run, span))
    .filter((step): step is ProcessEntry => step !== null);
}

async function runToMessages(run: Run): Promise<ChatMessage[]> {
  const steps = await stepsOf(run);
  return [
    {
      id: `run-${run.id}-user`,
      role: 'user',
      text: run.input,
      at: run.started_at,
      steps: [],
    },
    {
      id: `run-${run.id}-assistant`,
      role: 'assistant',
      text: run.output || '（无输出）',
      at: run.ended_at ?? run.started_at,
      steps,
      endedAt: run.ended_at,
      modelName: run.model,
      inputTokens: run.input_tokens,
      outputTokens: run.output_tokens,
      runId: run.id,
      webAccess: parseWebAccess(run.web_access),
      error: run.error || undefined,
    },
  ];
}

/** 首次选中会话且本地无历史时，用 /api/runs 重建一份只读历史兜底。 */
export async function ensureHistory(sessionId: string): Promise<void> {
  if (!sessionId) return;
  const entry = ensureEntry(sessionId);
  if (entry.hydrated || entry.loading || entry.running || entry.messages.length > 0) return;
  entry.loading = true;
  emit(entry);
  try {
    const list = await fetchRuns({ limit: 200 });
    const mine = list.items
      .filter((run) => run.session_id === sessionId)
      .sort((a, b) => a.started_at.localeCompare(b.started_at));
    if (entry.messages.length === 0 && mine.length > 0) {
      const rebuilt = await Promise.all(mine.map((run) => runToMessages(run)));
      if (entry.messages.length === 0) entry.messages = rebuilt.flat();
    }
    entry.hydrated = true;
    entry.hydrateFailed = false;
  } catch {
    entry.hydrateFailed = true;
  } finally {
    entry.loading = false;
    emit(entry);
  }
}

function metaOf(entry: Entry): StoredSession {
  const firstUser = entry.messages.find((message) => message.role === 'user');
  const last = entry.messages[entry.messages.length - 1];
  return {
    id: entry.sessionId,
    title: toSessionTitle(firstUser?.text ?? ''),
    lastAt: last?.at ?? new Date().toISOString(),
    messageCount: entry.messages.filter((message) => message.role === 'user').length,
  };
}

/** 侧栏数据源：本地缓存 + 内存中的最新状态合并。 */
export function listSessions(): StoredSession[] {
  const merged = new Map(listStoredSessions().map((item) => [item.id, item]));
  for (const entry of entries.values()) {
    if (!entry.messages.some((message) => message.role === 'user')) continue;
    merged.set(entry.sessionId, metaOf(entry));
  }
  return [...merged.values()].sort((a, b) => b.lastAt.localeCompare(a.lastAt));
}
