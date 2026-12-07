import type { ConfirmDecision, StreamEvent } from '../../types';
import { parseFrame } from './parse';
import type { EventHandler, StreamState } from './state';
import { INPUT_HANDLERS } from './handlers/input';
import { LIFECYCLE_HANDLERS } from './handlers/lifecycle';
import { MEMORY_HANDLERS } from './handlers/memory';
import { MODEL_HANDLERS } from './handlers/model';
import { TEXT_HANDLERS } from './handlers/text';
import { TOOL_HANDLERS } from './handlers/tool';

export { INITIAL_STATE } from './state';
export type { StreamState } from './state';
export { parseContextHint, parseFrame, parseSummary } from './parse';

const HANDLERS: Record<string, EventHandler> = {
  ...INPUT_HANDLERS,
  ...LIFECYCLE_HANDLERS,
  ...MEMORY_HANDLERS,
  ...MODEL_HANDLERS,
  ...TEXT_HANDLERS,
  ...TOOL_HANDLERS,
};

/** 把一帧事件折叠进状态：纯函数，按 type 分派到各 handler。 */
export function applyEvent(prev: StreamState, event: StreamEvent): StreamState {
  const next: StreamState = { ...prev, eventCount: prev.eventCount + 1 };
  const handler = HANDLERS[event.type];
  return handler ? handler(next, event) : next;
}

/** 逐帧读取 SSE 流并回调；抽成独立函数便于单测。 */
export async function consumeStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: StreamEvent) => void,
  onActivity?: () => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        buffer += decoder.decode();
        break;
      }
      onActivity?.();
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      const frames = buffer.split('\n\n');
      buffer = frames.pop() ?? '';
      for (const frame of frames) {
        const event = parseFrame(frame);
        if (event) onEvent(event);
      }
    }
    const tail = parseFrame(buffer);
    if (tail) onEvent(tail);
  } finally {
    try {
      reader.releaseLock();
    } catch {
    }
  }
}

/** 发起一次 POST 流式运行并逐帧回调；调用方负责 abort 与状态收尾。 */
export async function streamRun(
  sessionId: string,
  userInput: string,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
  requestId: string,
  attachmentIds: string[] = [],
  permission?: string,
  webSearch = false,
  onActivity?: () => void,
  workspace?: string | null,
): Promise<void> {
  const resp = await fetch('/run/stream', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Request-ID': requestId,
    },
    body: JSON.stringify({
      session_id: sessionId,
      user_input: userInput,
      attachments: attachmentIds,
      ...(permission ? { permission } : {}),
      web_search: webSearch,
      ...(workspace ? { workspace_id: workspace } : {}),
    }),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`流式请求失败 ${resp.status}`);
  }
  await consumeStream(resp.body, onEvent, onActivity);
}

/** 提交确认并接着读同一条 run 的后续事件流。 */
export async function streamConfirm(
  runId: number,
  sessionId: string,
  decisions: ConfirmDecision[],
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
  permission?: string,
  onActivity?: () => void,
): Promise<void> {
  const resp = await fetch(`/run/${runId}/confirm`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: sessionId,
      results: decisions,
      ...(permission ? { permission } : {}),
    }),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`确认失败 ${resp.status}`);
  }
  await consumeStream(resp.body, onEvent, onActivity);
}
