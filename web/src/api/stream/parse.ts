import type { ParseStage, StreamEvent } from '../../types';

export function parseFrame(frame: string): StreamEvent | null {
  const normalized = frame.replace(/\r\n/g, '\n');
  const dataLines = normalized
    .split('\n')
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).trimStart());
  if (dataLines.length === 0) return null;
  try {
    return JSON.parse(dataLines.join('\n')) as StreamEvent;
  } catch {
    return null;
  }
}

const CONTEXT_HINT = /contains (\d+) tokens[\s\S]*?reaching (\d+) tokens/i;

export function parseContextHint(hint: string): { tokens: number; threshold: number } | null {
  const matched = CONTEXT_HINT.exec(hint);
  if (!matched) return null;
  return { tokens: Number(matched[1]), threshold: Number(matched[2]) };
}

/** 输入解析按 block_id 归并成一条父步骤，各阶段挂在 parseStages 上。 */
export function parseStepId(event: StreamEvent): string {
  return `parse:${event.block_id ?? 'input'}`;
}

const PARSE_STATUS: Record<string, ParseStage['status']> = { error: 'error', skip: 'skip' };
const STAGE_NUMBERS = ['before', 'after', 'items', 'ms', 'failed'] as const;

export function toParseStage(event: StreamEvent): ParseStage {
  const stage = event.stage || 'stage';
  const parsed: ParseStage = {
    stage,
    label: event.stage_label ?? stage,
    status: PARSE_STATUS[event.state ?? ''] ?? 'ok',
    summary: event.summary ?? '',
    detail: event.detail ?? '',
    changed: event.changed ?? false,
    before: 0,
    after: 0,
    items: 0,
    ms: 0,
    failed: 0,
  };
  for (const key of STAGE_NUMBERS) {
    parsed[key] = event[key] ?? 0;
  }
  return parsed;
}

const SUMMARY_COUNTERS: Array<[stage: string, unit: string]> = [
  ['attach', '附件'],
  ['detect', '引用'],
  ['redact', '脱敏'],
];

function isUseful(stage: ParseStage): boolean {
  return stage.changed || stage.status === 'error' || stage.failed > 0;
}

function countItems(stages: ParseStage[], name: string): number {
  return stages.find((stage) => stage.stage === name)?.items ?? 0;
}

/** 父行摘要只统计真正生效的阶段，避免「6 阶段」里 5 个是无需处理。 */
export function parseSummary(stages: ParseStage[]): string {
  const useful = stages.filter(isUseful).length;
  const parts = [`${useful}/${stages.length} 阶段生效`];
  for (const [name, unit] of SUMMARY_COUNTERS) {
    const count = countItems(stages, name);
    if (count) parts.push(`${count} ${unit}`);
  }
  const failed = stages.reduce((sum, stage) => sum + stage.failed, 0);
  if (failed) parts.push(`${failed} 处降级`);
  return parts.join(' · ');
}
