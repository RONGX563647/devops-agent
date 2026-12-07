import type { TraceStep } from '../types';

export type Tab = 'summary' | 'context' | 'args' | 'result' | 'text' | 'schema' | 'timing';

export interface TabSpec {
  key: Tab;
  label: string;
}

/** 思考与模型输出在数据里都是 text 类步骤，靠标题区分。 */
export function isThinking(step: TraceStep): boolean {
  return step.kind === 'text' && step.title === '思考';
}

/** 面板按这一步「真的有什么」出页签：思考没有入参，输出没有 Schema，工具没有正文。
 *
 * 「上下文」常驻在概述之后：它说的是模型这一轮手里有什么，与选中哪一步无关。
 */
function resultLabel(step: TraceStep): string | null {
  if (step.diff) return '改动';
  if ((step.stages?.length ?? 0) > 0) return '阶段';
  if (step.result) return '结果';
  return null;
}

export function tabsFor(step: TraceStep): TabSpec[] {
  const tabs: TabSpec[] = [
    { key: 'summary', label: '概述' },
    { key: 'context', label: '上下文' },
  ];
  if (step.args) tabs.push({ key: 'args', label: '参数' });
  const label = resultLabel(step);
  if (label !== null) tabs.push({ key: 'result', label });
  if (step.text) tabs.push({ key: 'text', label: isThinking(step) ? '思考' : '正文' });
  if (step.toolName) tabs.push({ key: 'schema', label: 'Schema' });
  tabs.push({ key: 'timing', label: '计时' });
  return tabs;
}

/** 轮次粒度只有三个页签：概要说这一轮干了什么，上下文说它手里有什么。 */
export const TURN_TABS: TabSpec[] = [
  { key: 'summary', label: '概述' },
  { key: 'context', label: '上下文' },
  { key: 'timing', label: '计时' },
];

export const LAYER_TEXT: Record<TraceStep['layer'], string> = {
  model: '模型',
  tool: '工具',
  input: '输入解析',
  control: '控制',
  memory: '记忆',
};

export const KIND_TEXT: Record<TraceStep['kind'], string> = {
  tool: '工具调用',
  text: '思考',
  model: '模型',
  error: '异常',
  parse: '解析',
  memory: '记忆',
};

/** 计时来源的读法：这三档的可信度完全不同，必须写清楚。 */
export const TIMING_TEXT: Record<TraceStep['timing']['source'], string> = {
  measured: '事件时间戳',
  derived: '阶段自报',
  estimated: '相邻步骤估算',
};
