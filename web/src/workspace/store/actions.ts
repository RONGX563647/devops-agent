import { fetchPending } from '../../api/client';
import { applyEvent, INITIAL_STATE, streamConfirm, streamRun } from '../../api/stream';
import type {
  Attachment,
  ChatMessage,
  ConfirmDecision,
  PermissionKey,
  StreamEvent,
} from '../../types';
import { newId } from '../id';
import { savePermission } from '../history';
import {
  emit,
  ensureEntry,
  finalize,
  persistNow,
  replaceLastAssistant,
  schedulePersist,
  settle,
  syncAssistant,
  type Entry,
} from './state';
import { startWatchdog } from './watchdog';

type StreamStarter = (
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
  touch: () => void,
) => Promise<void>;

function executeStreamCommand(entry: Entry, start: StreamStarter): void {
  entry.running = true;
  entry.generation += 1;
  const generation = entry.generation;
  const controller = new AbortController();
  entry.abort = controller;

  const watchdog = startWatchdog(entry, generation, controller);
  const onEvent = (event: StreamEvent) => {
    if (generation !== entry.generation) return;
    entry.stream = applyEvent(entry.stream, event);
    syncAssistant(entry);
    schedulePersist(entry);
    emit(entry);
  };
  emit(entry);

  void start(onEvent, controller.signal, watchdog.touch)
    .then(() => {
      if (generation !== entry.generation) return;
      settle(entry, 'done');
    })
    .catch((err: unknown) => {
      if (generation !== entry.generation) return;
      if (controller.signal.aborted) return;
      entry.stream = {
        ...entry.stream,
        running: false,
        error: err instanceof Error ? err.message : String(err),
      };
      syncAssistant(entry);
      finalize(entry, 'error');
    })
    .finally(() => watchdog.dispose());
}

/** 发起一轮对话：追加 user + assistant 占位消息，并在后台消费 SSE。 */
export function send(
  sessionId: string,
  text: string,
  attachments: Attachment[] = [],
  permission?: PermissionKey,
  webSearch = false,
  workspace?: string | null,
): void {
  if (!sessionId) return;
  const entry = ensureEntry(sessionId);
  if (entry.running) return;
  if (permission && permission !== entry.permission) setPermission(sessionId, permission);

  const now = new Date().toISOString();
  const files = attachments.filter((item) => item.status === 'ok');
  const user: ChatMessage = {
    id: newId('msg'),
    role: 'user',
    text,
    at: now,
    steps: [],
    attachments: files.length > 0 ? files : undefined,
  };
  const assistant: ChatMessage = {
    id: newId('msg'),
    role: 'assistant',
    text: '',
    at: now,
    steps: [],
    pending: true,
    inputTokens: 0,
    outputTokens: 0,
    runId: null,
    endedAt: null,
  };
  entry.messages = [...entry.messages, user, assistant];
  entry.stream = { ...INITIAL_STATE, running: true, startedAt: now };
  persistNow(entry);

  executeStreamCommand(entry, (onEvent, signal, touch) =>
    streamRun(
      sessionId,
      text,
      onEvent,
      signal,
      newId('req'),
      files.map((item) => item.id),
      entry.permission,
      webSearch,
      touch,
      workspace,
    ),
  );
}

/** 主动停止：推进代次，旧流回调全部失效。 */
export function stop(sessionId: string): void {
  const entry = ensureEntry(sessionId);
  if (!entry || !entry.running) return;
  entry.generation += 1;
  entry.abort?.abort();
  entry.abort = null;
  entry.stream = { ...entry.stream, running: false };
  finalize(entry, 'stopped');
}

/** 切换本会话的档位（本地态）：运行中的热替换由调用方另发端点请求。 */
export function setPermission(sessionId: string, key: PermissionKey): void {
  const entry = ensureEntry(sessionId);
  if (entry.permission === key) return;
  entry.permission = key;
  savePermission(sessionId, key);
  emit(entry);
}

/** 提交确认并接着跑同一条 run（不新开一轮，所以不追加消息）。 */
export function confirm(sessionId: string, decisions: ConfirmDecision[]): void {
  const entry = ensureEntry(sessionId);
  if (entry.running) return;
  const awaiting = entry.stream.awaiting ?? entry.messages[entry.messages.length - 1]?.awaiting;
  if (!awaiting?.runId) return;
  const runId = awaiting.runId;

  entry.stream = { ...entry.stream, running: true, error: null, awaiting: null };
  syncAssistant(entry);

  executeStreamCommand(entry, (onEvent, signal, touch) =>
    streamConfirm(runId, sessionId, decisions, onEvent, signal, entry.permission, touch),
  );
}

/** 刷新后恢复挂起卡片：权威状态在服务端，前端只是把它取回来。 */
export async function refreshPending(sessionId: string): Promise<void> {
  const entry = ensureEntry(sessionId);
  const last = entry.messages[entry.messages.length - 1];
  const awaiting = entry.stream.awaiting ?? last?.awaiting;
  if (entry.running || !awaiting?.runId) return;
  try {
    const pending = await fetchPending(awaiting.runId, sessionId);
    entry.stream = {
      ...entry.stream,
      awaiting: {
        runId: pending.run_id,
        calls: pending.tool_calls,
        expiresAt: pending.expires_at,
      },
    };
    syncAssistant(entry);
  } catch {
    entry.stream = { ...entry.stream, awaiting: null };
    if (last?.role === 'assistant') replaceLastAssistant(entry, { ...last, awaiting: undefined });
  }
  emit(entry);
}
