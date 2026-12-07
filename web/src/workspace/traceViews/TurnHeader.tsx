import type { TraceStep, TraceTurn } from '../../types';
import { formatDuration } from '../time';
import { webAccessLabel } from '../web-access';
import { Highlight } from './Highlight';

function turnSlowest(turn: TraceTurn): TraceStep | null {
  let best: TraceStep | null = null;
  for (const step of turn.items) {
    if (step.synthetic || step.timing.source === 'estimated') continue;
    if (!best || step.durationMs > best.durationMs) best = step;
  }
  return best;
}

export function TurnHeader({
  turn,
  collapsed,
  active,
  onToggle,
  onSelect,
}: {
  turn: TraceTurn;
  collapsed: boolean;
  active: boolean;
  onToggle: () => void;
  onSelect: () => void;
}) {
  const files = turn.attachments ?? turn.parse?.attachments ?? 0;
  const cachePct =
    turn.tokens.in > 0 && turn.tokens.cache > 0
      ? Math.round((turn.tokens.cache / turn.tokens.in) * 100)
      : null;
  const slowest = turnSlowest(turn);
  return (
    <div className={`trace-turn-head${active ? ' active' : ''}`}>
      <button
        type="button"
        className="trace-caret-btn"
        aria-expanded={!collapsed}
        aria-label={collapsed ? '展开本轮' : '折叠本轮'}
        onClick={onToggle}
      >
        <span className="trace-caret" aria-hidden="true">
          {collapsed ? '›' : '⌄'}
        </span>
      </button>
      <button
        type="button"
        className="trace-turn-toggle"
        aria-pressed={active}
        title="选中这一轮：右侧显示本轮概要、完整上下文与计时"
        onClick={() => {
          onSelect();
          if (collapsed) onToggle();
        }}
      >
        <span className="trace-turn-no mono">第 {turn.index} 轮</span>
        <span className="trace-turn-question">
          用户：<Highlight text={turn.question || '（空问题）'} query="" />
        </span>
      </button>
      <button type="button" className="trace-turn-meta mono" onClick={onSelect}>
        {turn.steps} 步 · {turn.tools} 工具 · {formatDuration(turn.measuredMs)}
        {slowest && (
          <span className="trace-turn-slowest">
            {' '}· 最慢 {slowest.toolName || slowest.title} {formatDuration(slowest.durationMs)}
          </span>
        )}
        {turn.errorCount > 0 && <span className="trace-turn-fail"> · {turn.errorCount} 异常</span>}
        {cachePct !== null && <span className="trace-turn-cache"> · 缓存 {cachePct}%</span>}
        {files ? <span> · {files} 附件</span> : null}
        {turn.parse?.refs ? <span> · {turn.parse.refs} 引用</span> : null}
        {turn.webAccess ? <span> · 网络：{webAccessLabel(turn.webAccess)}</span> : null}
        {turn.repeatOf && <span className="trace-turn-repeat"> · 同第 {turn.repeatOf} 轮</span>}
      </button>
    </div>
  );
}
