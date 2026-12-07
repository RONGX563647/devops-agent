import type {
  AwaitingState,
  CompressionRecord,
  ProcessEntry,
  StreamEvent,
} from '../../types';

export interface StreamState {
  running: boolean;
  text: string;
  steps: ProcessEntry[];
  inputTokens: number;
  outputTokens: number;
  cacheInputTokens: number;
  contextTokens: number | null;
  contextThreshold: number | null;
  contextSize: number | null;
  compressions: CompressionRecord[];
  runId: number | null;
  error: string | null;
  modelName: string;
  startedAt: string | null;
  endedAt: string | null;
  eventCount: number;
  awaiting: AwaitingState | null;
}

export const INITIAL_STATE: StreamState = {
  running: false,
  text: '',
  steps: [],
  inputTokens: 0,
  outputTokens: 0,
  cacheInputTokens: 0,
  contextTokens: null,
  contextThreshold: null,
  contextSize: null,
  compressions: [],
  runId: null,
  error: null,
  modelName: '',
  startedAt: null,
  endedAt: null,
  eventCount: 0,
  awaiting: null,
};

export type EventHandler = (state: StreamState, event: StreamEvent) => StreamState;

export function eventAt(event: StreamEvent): string {
  return event.created_at ?? new Date().toISOString();
}

/** 文本/思考等块级步骤按 block_id 归并。 */
export function blockStepId(event: StreamEvent, kind: string): string {
  return `${kind}:${event.block_id ?? event.reply_id ?? 'x'}`;
}

export function upsertStep(steps: ProcessEntry[], step: ProcessEntry): ProcessEntry[] {
  const idx = steps.findIndex((item) => item.id === step.id);
  if (idx < 0) return [...steps, step];
  const next = [...steps];
  const prev = next[idx];
  next[idx] = {
    ...prev,
    ...step,
    at: prev.at ?? step.at,
    args: step.args ?? prev.args,
    result: step.result ?? prev.result,
  };
  return next;
}

/** 向指定步骤的某个字段追加增量；步骤不存在时按 base 补一条。 */
export function appendToStep(
  steps: ProcessEntry[],
  id: string,
  field: 'args' | 'result' | 'detail',
  delta: string,
  base: Omit<ProcessEntry, 'id'>,
): ProcessEntry[] {
  const found = steps.find((item) => item.id === id);
  let step: ProcessEntry;
  if (found) {
    step = field === 'args'
      ? { ...found, args: (found.args ?? '') + delta }
      : field === 'result'
        ? { ...found, result: (found.result ?? '') + delta }
        : { ...found, detail: found.detail + delta };
  } else {
    step = field === 'args'
      ? { ...base, id, args: delta }
      : field === 'result'
        ? { ...base, id, result: delta }
        : { ...base, id, detail: delta };
  }
  return upsertStep(steps, step);
}

export function patchStep(
  steps: ProcessEntry[],
  id: string,
  patch: Partial<ProcessEntry>,
  base: Omit<ProcessEntry, 'id'>,
): ProcessEntry[] {
  const found = steps.find((item) => item.id === id);
  return upsertStep(steps, found ? { ...found, ...patch } : { ...base, id, ...patch });
}

/** 运行正常结束：把仍在执行的过程步骤收尾为完成。 */
export function finishRunningSteps(steps: ProcessEntry[]): ProcessEntry[] {
  return steps.map((step) => (step.state === 'running' ? { ...step, state: 'success' } : step));
}
