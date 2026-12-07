import type { EventHandler } from '../state';
import { eventAt, patchStep, upsertStep } from '../state';
import { parseStepId, parseSummary, toParseStage } from '../parse';
import { beginCompression, closeCompression } from '../compression';

/** 事件注册表：新增该族事件类型在此登记，键为 SSE 事件的 type。 */
export const INPUT_HANDLERS: Record<string, EventHandler> = {
  INPUT_PARSE_START: (s, e) => ({
    ...s,
    steps: upsertStep(s.steps, {
      id: parseStepId(e),
      kind: 'parse',
      label: '输入解析',
      detail: '',
      state: 'running',
      at: eventAt(e),
      parseStages: [],
    }),
  }),
  INPUT_PARSE_STAGE: (s, e) => {
    const id = parseStepId(e);
    const stage = toParseStage(e);
    const found = s.steps.find((item) => item.id === id);
    const stages = [...(found?.parseStages ?? []).filter((item) => item.stage !== stage.stage), stage];
    return {
      ...s,
      steps: upsertStep(s.steps, {
        id,
        kind: 'parse',
        label: '输入解析',
        detail: parseSummary(stages),
        state: 'running',
        at: eventAt(e),
        parseStages: stages,
      }),
    };
  },
  INPUT_PARSE_END: (s, e) => {
    const id = parseStepId(e);
    const found = s.steps.find((item) => item.id === id);
    return {
      ...s,
      steps: patchStep(
        s.steps,
        id,
        {
          state: 'success',
          detail: e.summary ?? found?.detail ?? '',
          endedAt: e.created_at ?? null,
        },
        { kind: 'parse', label: '输入解析', detail: e.summary ?? '', state: 'success', at: eventAt(e) },
      ),
    };
  },

  CONTEXT_BUDGET: (s, e) => ({
    ...s,
    contextThreshold: e.threshold ?? s.contextThreshold,
    contextSize: e.context_size ?? s.contextSize,
  }),
  CONTEXT_COMPRESSION_START: (s, e) => ({
    ...s,
    contextThreshold: e.threshold ?? s.contextThreshold,
    contextTokens: e.before_tokens ?? s.contextTokens,
    compressions: [...s.compressions, beginCompression(s, e)],
  }),
  CONTEXT_COMPRESSION_END: (s, e) => closeCompression(s, e),
};
