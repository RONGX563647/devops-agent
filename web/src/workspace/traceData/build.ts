import type {
  ChatMessage,
  ParseStage,
  ProcessEntry,
  TraceLanes,
  TraceSpan,
  TraceStep,
  TraceTiming,
  TraceTurn,
} from '../../types';
import { buildDiff, shortQuestion, summarizeArgs, summarizeResult, toMs, unionLength } from './format';

const MAX_STEP_MS = 10 * 60_000;

function layerOf(step: ProcessEntry): TraceStep['layer'] {
  if (step.kind === 'tool') return 'tool';
  if (step.kind === 'parse') return 'input';
  if (step.kind === 'error' || step.kind === 'control') return 'control';
  if (step.kind === 'memory') return 'memory';
  return 'model';
}

function kindOf(step: ProcessEntry): TraceStep['kind'] {
  if (step.kind === 'tool') return 'tool';
  if (step.kind === 'parse') return 'parse';
  if (step.kind === 'error') return 'error';
  if (step.kind === 'control') return step.state === 'error' ? 'error' : 'text';
  if (step.kind === 'model') return 'model';
  if (step.kind === 'memory') return 'memory';
  return 'text';
}

function stepTitle(step: ProcessEntry): string {
  if (step.kind === 'thinking') return '思考';
  if (step.kind === 'model') return step.label.replace(/^模型调用\s*·\s*/, '') || '模型';
  if (step.kind === 'tool') return step.toolName ?? step.label.replace(/^调用工具\s*·\s*/, '');
  return step.label;
}

function timingOf(at: number, ended: number, selfMs: number): TraceTiming {
  if (ended > at) {
    const durationMs = Math.min(MAX_STEP_MS, ended - at);
    return { start: at, end: at + durationMs, durationMs, source: 'measured' };
  }
  if (selfMs > 0) {
    const durationMs = Math.min(MAX_STEP_MS, selfMs);
    return { start: at, end: at + durationMs, durationMs, source: 'derived' };
  }
  return { start: at, end: at, durationMs: 0, source: 'estimated' };
}

function stepToTrace(turn: TraceTurn, step: ProcessEntry, index: number): TraceStep | null {
  if (step.kind === 'lifecycle') return null;
  const toolName = step.toolName;
  const at = toMs(step.at);
  const ended = toMs(step.endedAt);
  const stagesMs = (step.parseStages ?? []).reduce((sum, stage) => sum + stage.ms, 0);
  const timing = timingOf(at, ended, stagesMs);
  return {
    id: traceId(turn, step.id),
    kind: kindOf(step),
    layer: layerOf(step),
    index,
    title: stepTitle(step),
    text: step.detail,
    at,
    timing,
    durationMs: timing.durationMs,
    measured: timing.source !== 'estimated',
    share: 0,
    status: step.state,
    toolCallId: step.toolCallId,
    toolName,
    args: step.args,
    result: step.result,
    argsSummary: summarizeArgs(step.args),
    resultSummary: summarizeResult(step.result, step.state),
    diff: buildDiff(toolName, step.args),
    stages: step.parseStages,
    tokensIn: step.tokensIn,
    tokensOut: step.tokensOut,
    cacheTokens: step.cacheTokens,
  };
}

function accumulateParse(turn: TraceTurn, stages: ParseStage[]): void {
  if (stages.length === 0) return;
  const items = (name: string): number =>
    stages.find((stage) => stage.stage === name)?.items ?? 0;
  const degraded = stages.reduce(
    (sum, stage) => sum + Math.max(stage.failed, stage.status === 'error' ? 1 : 0),
    0,
  );
  turn.parse = {
    attachments: items('attach'),
    refs: items('detect'),
    redactions: items('redact'),
    degraded,
  };
}

function spanStatus(step: ProcessEntry): TraceSpan['status'] {
  if (step.state === 'error') return 'error';
  return step.state === 'running' ? 'running' : 'ok';
}

function traceId(turn: TraceTurn, stepId: string): string {
  return `${turn.id}:${stepId}`;
}

function modelSpan(step: ProcessEntry, at: number, id: string): TraceSpan | null {
  const end = toMs(step.endedAt);
  if (!at || !end || end < at) return null;
  return {
    id: `span:${id}`,
    lane: 'model',
    start: at,
    end,
    status: spanStatus(step),
    label: step.kind === 'thinking' ? '思考' : step.label,
    stepId: id,
  };
}

function toolSpan(step: ProcessEntry, at: number, id: string): TraceSpan {
  return {
    id: `span:${id}`,
    lane: 'tool',
    start: at,
    end: Math.max(toMs(step.endedAt), at + 1),
    status: spanStatus(step),
    label: step.toolName ?? step.label.replace(/^调用工具\s*·\s*/, ''),
    stepId: id,
  };
}

function memorySpan(step: ProcessEntry, at: number, id: string): TraceSpan {
  return {
    id: `span:${id}`,
    lane: 'memory',
    start: at,
    end: Math.max(toMs(step.endedAt), at + 1),
    status: spanStatus(step),
    label: step.label,
    stepId: id,
  };
}

function pushFailure(turn: TraceTurn, message: ChatMessage, at: number): void {
  turn.failed = true;
  turn.items.push({
    id: `${message.id}:error`,
    kind: 'error',
    layer: 'control',
    index: 0,
    title: '运行失败',
    text: message.error ?? '',
    at,
    timing: { start: at, end: at, durationMs: 0, source: 'derived' },
    durationMs: 0,
    measured: true,
    share: 0,
    synthetic: true,
  });
}

function spanFor(turn: TraceTurn, step: ProcessEntry, at: number): TraceSpan | null {
  const id = traceId(turn, step.id);
  if (step.kind === 'model' || step.kind === 'thinking') return modelSpan(step, at, id);
  if (step.kind === 'tool') return toolSpan(step, at, id);
  if (step.kind === 'memory') return memorySpan(step, at, id);
  return null;
}

function noteFirstCall(turn: TraceTurn, step: ProcessEntry): void {
  if (step.kind !== 'model' || (step.tokensIn ?? 0) <= 0 || turn.firstCall) return;
  turn.firstCall = { in: step.tokensIn ?? 0, cache: step.cacheTokens };
}

function absorbStep(turn: TraceTurn, step: ProcessEntry): void {
  const span = spanFor(turn, step, toMs(step.at));
  if (span) turn.spans.push(span);
  noteFirstCall(turn, step);
  if (step.kind === 'parse' && step.parseStages) accumulateParse(turn, step.parseStages);
  const trace = stepToTrace(turn, step, 0);
  if (!trace) return;
  if (trace.kind === 'error') turn.failed = true;
  turn.items.push(trace);
}

function appendAssistant(turn: TraceTurn, message: ChatMessage): void {
  const at = toMs(message.at);
  const endedAt = toMs(message.endedAt) || at;
  turn.endedAt = Math.max(turn.endedAt, endedAt, at);
  if (message.webAccess) turn.webAccess = message.webAccess;
  turn.tokens.in += message.inputTokens ?? 0;
  turn.tokens.out += message.outputTokens ?? 0;
  turn.tokens.cache += message.cacheInputTokens ?? 0;

  if (message.error) pushFailure(turn, message, endedAt);
  for (const step of message.steps) absorbStep(turn, step);
  if (message.text) {
    turn.items.push({
      id: `${message.id}:text`,
      kind: 'text',
      layer: 'model',
      index: 0,
      title: '模型输出',
      text: message.text,
      at: endedAt,
      timing: { start: endedAt, end: endedAt, durationMs: 0, source: 'derived' },
      durationMs: 0,
      measured: true,
      share: 0,
      synthetic: true,
    });
  }
  if (message.stopped) turn.failed = true;
}

function finalizeTurn(turn: TraceTurn): void {
  turn.items.sort((a, b) => a.at - b.at);
  turn.items.forEach((item, i) => {
    item.index = i + 1;
  });
  for (let i = 0; i < turn.items.length; i += 1) {
    const item = turn.items[i];
    if (item.synthetic || item.timing.source !== 'estimated' || item.timing.durationMs > 0) continue;
    const nextAt = turn.items[i + 1]?.at ?? turn.endedAt;
    const durationMs = Math.min(MAX_STEP_MS, Math.max(0, nextAt - item.at));
    item.timing = { start: item.at, end: item.at + durationMs, durationMs, source: 'estimated' };
    item.durationMs = durationMs;
  }
  turn.steps = turn.items.length;
  turn.tools = turn.items.filter((item) => item.kind === 'tool').length;
  turn.errorCount = turn.items.filter(
    (item) => item.kind === 'error' || item.status === 'error',
  ).length;
  turn.wallMs = Math.max(0, turn.endedAt - turn.startedAt);
  turn.measuredMs = unionLength(turn.spans.map((span) => [span.start, span.end]));
}

function applyShares(turns: TraceTurn[]): void {
  const total = turns.reduce(
    (sum, turn) =>
      sum +
      turn.items.reduce(
        (acc, item) =>
          acc + (item.synthetic || item.timing.source === 'estimated' ? 0 : item.durationMs),
        0,
      ),
    0,
  );
  if (total <= 0) return;
  for (const turn of turns) {
    for (const item of turn.items) {
      item.share =
        item.synthetic || item.timing.source === 'estimated' ? 0 : item.durationMs / total;
    }
  }
}

/** 一轮 = 一条 user 消息 → 下一条 user 消息之前的全部内容。 */
export function turnsFromMessages(messages: ChatMessage[]): TraceTurn[] {
  const turns: TraceTurn[] = [];
  let current: TraceTurn | null = null;

  for (const message of messages) {
    if (message.role === 'user') {
      if (current) finalizeTurn(current);
      const at = toMs(message.at);
      const repeat = turns.find((turn) => turn.userText.trim() === message.text.trim());
      current = {
        id: message.id,
        index: turns.length + 1,
        question: shortQuestion(message.text),
        userText: message.text,
        at,
        startedAt: at,
        endedAt: at,
        steps: 0,
        tools: 0,
        failed: false,
        items: [],
        measuredMs: 0,
        wallMs: 0,
        attachments: message.attachments?.length,
        spans: [],
        tokens: { in: 0, out: 0, cache: 0 },
        errorCount: 0,
        repeatOf: repeat?.index,
      };
      turns.push(current);
      continue;
    }
    if (current) appendAssistant(current, message);
  }
  if (current) finalizeTurn(current);
  applyShares(turns);
  return turns;
}

function mergeSpans(spans: TraceSpan[]): TraceSpan[] {
  const merged: TraceSpan[] = [];
  for (const span of spans) {
    const last = merged[merged.length - 1];
    if (last && span.start < last.end) {
      last.end = Math.max(last.end, span.end);
      continue;
    }
    merged.push({ ...span });
  }
  return merged;
}

function uniqueSpans(spans: TraceSpan[]): TraceSpan[] {
  const seen = new Map<string, number>();
  return spans.map((span) => {
    const hit = seen.get(span.id) ?? 0;
    seen.set(span.id, hit + 1);
    return hit === 0 ? span : { ...span, id: `${span.id}#${hit}` };
  });
}

function squashIntervals(spans: TraceSpan[]): (t: number) => number {
  const merged: Array<[number, number]> = [];
  for (const span of [...spans].sort((a, b) => a.start - b.start)) {
    const last = merged[merged.length - 1];
    if (last && span.start <= last[1]) {
      last[1] = Math.max(last[1], span.end);
      continue;
    }
    merged.push([span.start, span.end]);
  }
  return (t: number): number => {
    let acc = 0;
    for (const [start, end] of merged) {
      if (t <= start) break;
      acc += Math.min(t, end) - start;
    }
    return acc;
  };
}

/** 泳道只画真实占用：模型一支、工具一支、记忆一支，空闲不补任何块。 */
export function buildLanes(turns: TraceTurn[]): TraceLanes {
  const model: TraceSpan[] = [];
  const tool: TraceSpan[] = [];
  const memory: TraceSpan[] = [];
  const raw: TraceSpan[] = [];
  for (const turn of turns) {
    for (const span of turn.spans) {
      raw.push(span);
      if (span.lane === 'model') model.push(span);
      else if (span.lane === 'memory') memory.push(span);
      else tool.push(span);
    }
  }
  const squash = squashIntervals(raw);
  const squeeze = (span: TraceSpan): TraceSpan => {
    const start = squash(span.start);
    return { ...span, start, end: Math.max(start + 1, squash(span.end)) };
  };
  return {
    model: uniqueSpans(mergeSpans(model.map(squeeze).sort((a, b) => a.start - b.start))),
    tool: uniqueSpans(tool.map(squeeze).sort((a, b) => a.start - b.start)),
    memory: uniqueSpans(memory.map(squeeze).sort((a, b) => a.start - b.start)),
  };
}
