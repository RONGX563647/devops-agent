import { useState } from 'react';
import type { ConfirmScope, PendingCall } from '../types';
import { formatClock } from './time';

const RISK_LABEL: Record<PendingCall['risk'], string> = {
  read: '只读',
  exec: '执行',
  write: '写入',
  danger: '高危',
};

const PREVIEW_LIMIT = 300;

const ANSI_PATTERN = new RegExp(`${String.fromCharCode(27)}\\[[0-9;?]*[A-Za-z]`, 'g');

/** 去掉 ANSI 颜色/光标控制序列。 */
export function stripAnsi(text: string): string {
  return text.replace(ANSI_PATTERN, '');
}

/** 折叠超长命令；返回是否被截断，供界面给「展开」按钮。 */
export function clampCommand(text: string, limit: number = PREVIEW_LIMIT): {
  text: string;
  truncated: boolean;
} {
  const clean = stripAnsi(text);
  if (clean.length <= limit) return { text: clean, truncated: false };
  return { text: `${clean.slice(0, limit)}…`, truncated: true };
}

interface Props {
  calls: PendingCall[];
  expiresAt: string | null;
  busy?: boolean;
  onDecide: (scope: ConfirmScope | 'reject') => void;
}

export function PermissionCard({ calls, expiresAt, busy, onDecide }: Props) {
  const [expanded, setExpanded] = useState(false);
  const danger = calls.some((call) => call.risk === 'danger');
  const deadline = expiresAt ? formatClock(expiresAt) : '';

  return (
    <div className="confirm-card" role="group" aria-label="等待确认的操作">
      <div className="confirm-head">
        <span className="confirm-title">需要你确认</span>
        {danger && <span className="risk-tag risk-danger">高危</span>}
        {deadline && <span className="confirm-deadline mono">有效至 {deadline}</span>}
      </div>
      <ul className="confirm-list">
        {calls.map((call) => {
          const { text, truncated } = expanded
            ? clampCommand(call.input, Number.MAX_SAFE_INTEGER)
            : clampCommand(call.input);
          return (
            <li key={call.tool_call_id} className="confirm-item">
              <div className="confirm-item-head">
                <span className="confirm-tool mono">{call.name}</span>
                <span className={`risk-tag risk-${call.risk}`}>{RISK_LABEL[call.risk]}</span>
              </div>
              <pre className="confirm-command">{text}</pre>
              {truncated && (
                <button type="button" className="confirm-more" onClick={() => setExpanded(true)}>
                  展开完整命令
                </button>
              )}
            </li>
          );
        })}
      </ul>
      <div className="confirm-actions">
        <button
          type="button"
          className="ghost-btn"
          disabled={busy}
          onClick={() => onDecide('reject')}
        >
          拒绝
        </button>
        <button
          type="button"
          className="ghost-btn"
          disabled={busy}
          onClick={() => onDecide('once')}
        >
          允许一次
        </button>
        <button
          type="button"
          className="primary-btn"
          disabled={busy || danger}
          title={danger ? '高危命令只允许放行一次' : '本会话内这类命令不再询问'}
          onClick={() => onDecide('prefix')}
        >
          本会话允许这类
        </button>
      </div>
    </div>
  );
}
