/** 质量页的视图状态：唯一来源是 URL。 */

export type QualityView = 'overview' | 'batches' | 'scoreflow' | 'studio' | 'memory';

export const VIEWS: { key: QualityView; label: string; hint: string }[] = [
  { key: 'overview', label: '概览', hint: '这批能不能用' },
  { key: 'batches', label: '批次', hint: '逐批看明细' },
  { key: 'scoreflow', label: '评分流程', hint: '分数从哪来' },
  { key: 'studio', label: '用例与模型', hint: '改题、切模型' },
  { key: 'memory', label: '记忆', hint: '记忆有没有用' },
];

export function parseView(raw: string | null, legacyFocus: string | null): QualityView {
  if (legacyFocus === 'scoreflow') return 'scoreflow';
  const found = VIEWS.find((item) => item.key === raw);
  return found?.key ?? 'overview';
}

/** 切换视图的链接：保留当前查询串里的其它参数（`tab` / `session` 等）。 */
export function viewHref(params: URLSearchParams, view: QualityView): string {
  const next = new URLSearchParams(params);
  next.set('view', view);
  next.delete('focus');
  return `?${next.toString()}`;
}
