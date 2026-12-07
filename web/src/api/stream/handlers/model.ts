import type { EventHandler } from '../state';
import { eventAt, patchStep, upsertStep } from '../state';
import type { ProcessEntry, StreamEvent } from '../../../types';

function modelStepId(replyId: string, callIndex: number): string {
  return `model:${replyId || 'x'}:${callIndex}`;
}

function nextCallIndex(steps: ProcessEntry[], replyId: string): number {
  return (
    steps.filter((step) => step.kind === 'model' && (step.replyId ?? '') === replyId).length + 1
  );
}

function runningModelStep(steps: ProcessEntry[], replyId: string): ProcessEntry | null {
  return (
    steps.find(
      (step) =>
        step.kind === 'model' && step.state === 'running' && (step.replyId ?? '') === replyId,
    ) ?? null
  );
}

function callIndexOf(steps: ProcessEntry[], step: ProcessEntry, replyId: string): number {
  if (step.callIndex) return step.callIndex;
  const group = steps.filter((item) => item.kind === 'model' && (item.replyId ?? '') === replyId);
  return Math.max(1, group.findIndex((item) => item.id === step.id) + 1);
}

function modelCallPatch(event: StreamEvent) {
  return {
    state: 'success' as const,
    endedAt: event.created_at ?? null,
    tokensIn: event.input_tokens,
    tokensOut: event.output_tokens,
    cacheTokens: event.cache_input_tokens,
  };
}

function modelCallLabel(event: StreamEvent, callIndex: number): string {
  return `模型调用 · ${event.model_name ?? '模型'} · #${callIndex}`;
}

/** 事件注册表：新增该族事件类型在此登记，键为 SSE 事件的 type。 */
export const MODEL_HANDLERS: Record<string, EventHandler> = {
  MODEL_CALL_START: (s, e) => {
    const replyId = e.reply_id ?? '';
    const callIndex = nextCallIndex(s.steps, replyId);
    return {
      ...s,
      modelName: e.model_name ?? s.modelName,
      steps: upsertStep(s.steps, {
        id: modelStepId(replyId, callIndex),
        kind: 'model',
        label: `模型调用 · ${e.model_name ?? '未知'} · #${callIndex}`,
        detail: '',
        state: 'running',
        at: eventAt(e),
        replyId,
        callIndex,
      }),
    };
  },
  MODEL_CALL_END: (s, e) => {
    const replyId = e.reply_id ?? '';
    const open = runningModelStep(s.steps, replyId);
    const callIndex = open
      ? callIndexOf(s.steps, open, replyId)
      : nextCallIndex(s.steps, replyId);
    return {
      ...s,
      inputTokens: s.inputTokens + (e.input_tokens ?? 0),
      outputTokens: s.outputTokens + (e.output_tokens ?? 0),
      cacheInputTokens: s.cacheInputTokens + (e.cache_input_tokens ?? 0),
      contextTokens: e.input_tokens ?? s.contextTokens,
      steps: patchStep(
        s.steps,
        open?.id ?? modelStepId(replyId, callIndex),
        modelCallPatch(e),
        {
          kind: 'model',
          label: modelCallLabel(e, callIndex),
          detail: '',
          state: 'success',
          at: eventAt(e),
          replyId,
          callIndex,
        },
      ),
    };
  },
};
