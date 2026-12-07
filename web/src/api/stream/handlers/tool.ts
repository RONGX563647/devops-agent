import type { EventHandler } from '../state';
import { appendToStep, eventAt, patchStep, upsertStep } from '../state';
import type { ProcessEntry, StreamEvent } from '../../../types';

function toolStepId(event: StreamEvent): string {
  return `tool:${event.tool_call_id ?? event.block_id ?? event.reply_id ?? 'x'}`;
}

function lastRunningToolId(steps: ProcessEntry[]): string | null {
  for (let i = steps.length - 1; i >= 0; i -= 1) {
    if (steps[i].kind === 'tool' && steps[i].state === 'running') return steps[i].id;
  }
  return null;
}

/** 事件注册表：新增该族事件类型在此登记，键为 SSE 事件的 type。 */
export const TOOL_HANDLERS: Record<string, EventHandler> = {
  TOOL_CALL_START: (s, e) => ({
    ...s,
    steps: upsertStep(s.steps, {
      id: toolStepId(e),
      kind: 'tool',
      label: `调用工具 · ${e.tool_call_name ?? '未知'}`,
      detail: '',
      state: 'running',
      toolCallId: e.tool_call_id,
      toolName: e.tool_call_name,
      args: '',
      result: '',
      at: eventAt(e),
    }),
  }),
  TOOL_CALL_DELTA: (s, e) => {
    const id = e.tool_call_id
      ? toolStepId(e)
      : (lastRunningToolId(s.steps) ?? toolStepId(e));
    return {
      ...s,
      steps: appendToStep(s.steps, id, 'args', e.delta ?? '', {
        kind: 'tool',
        label: `调用工具 · ${e.tool_call_name ?? '未知'}`,
        detail: '',
        state: 'running',
        toolCallId: e.tool_call_id,
        toolName: e.tool_call_name,
        at: eventAt(e),
      }),
    };
  },
  TOOL_CALL_END: (s, e) => {
    const id = e.tool_call_id ? toolStepId(e) : (lastRunningToolId(s.steps) ?? toolStepId(e));
    return { ...s, steps: patchStep(s.steps, id, { toolName: e.tool_call_name }, {
      kind: 'tool',
      label: `调用工具 · ${e.tool_call_name ?? '未知'}`,
      detail: '',
      state: 'running',
      at: eventAt(e),
    }) };
  },
  TOOL_RESULT_START: (s, e) => {
    const id = e.tool_call_id ? toolStepId(e) : (lastRunningToolId(s.steps) ?? toolStepId(e));
    return {
      ...s,
      steps: patchStep(s.steps, id, { state: 'running' }, {
        kind: 'tool',
        label: `调用工具 · ${e.tool_call_name ?? '未知'}`,
        detail: '',
        state: 'running',
        toolCallId: e.tool_call_id,
        toolName: e.tool_call_name,
        at: eventAt(e),
      }),
    };
  },
  TOOL_RESULT_TEXT_DELTA: (s, e) => {
    const id = e.tool_call_id ? toolStepId(e) : (lastRunningToolId(s.steps) ?? toolStepId(e));
    return {
      ...s,
      steps: appendToStep(s.steps, id, 'result', e.delta ?? '', {
        kind: 'tool',
        label: '工具结果',
        detail: '',
        state: 'running',
        toolCallId: e.tool_call_id,
        at: eventAt(e),
      }),
    };
  },
  TOOL_RESULT_DATA_DELTA: (s) => s,
  TOOL_RESULT_END: (s, e) => {
    const id = e.tool_call_id ? toolStepId(e) : (lastRunningToolId(s.steps) ?? toolStepId(e));
    const state = e.state === 'success' ? 'success' : 'error';
    return {
      ...s,
      steps: patchStep(s.steps, id, { state, endedAt: e.created_at ?? null }, {
        kind: 'tool',
        label: '工具结果',
        detail: '',
        state,
        toolCallId: e.tool_call_id,
        at: eventAt(e),
      }),
    };
  },
};
