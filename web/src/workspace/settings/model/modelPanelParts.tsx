import type { ModelPatch } from '../../../types';
import { PRESETS } from '../Tour';
import { GROUPS } from './groups';

export type Scope = 'global' | 'session';

export function ScopeBanner({ scope, session }: { scope: Scope; session: string }) {
  if (scope !== 'session') return null;
  return (
    <p className="mp-banner">
      仅当前会话生效，换会话即回到全局默认。
      {session ? `会话 ${session.slice(0, 12)}…` : '（还没有会话 id）'}
    </p>
  );
}

export function DocToggle({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      className="ghost-btn mp-doc-toggle"
      aria-expanded={open}
      aria-controls="mp-doc-panel"
      onClick={onToggle}
    >
      {open ? '收起说明' : '展开说明'}
    </button>
  );
}

export function ScopeSwitch({ scope, session, onChange }: { scope: Scope; session: string; onChange: (next: Scope) => void }) {
  return (
    <div className="mp-scope" role="group" aria-label="保存范围">
      <button
        type="button"
        className={`mp-scope-btn${scope === 'session' ? ' is-active' : ''}`}
        aria-pressed={scope === 'session'}
        disabled={!session}
        onClick={() => onChange('session')}
      >
        本次会话
      </button>
      <button
        type="button"
        className={`mp-scope-btn${scope === 'global' ? ' is-active' : ''}`}
        aria-pressed={scope === 'global'}
        onClick={() => onChange('global')}
      >
        全局默认
      </button>
    </div>
  );
}

export function Presets({ onPatch }: { onPatch: (patch: ModelPatch) => void }) {
  return (
    <div className="mp-presets" role="group" aria-label="场景预设">
      <span className="mp-presets-label">场景预设</span>
      {PRESETS.map((preset) => (
        <button
          key={preset.id}
          type="button"
          className="mp-preset"
          title={preset.summary}
          onClick={() => onPatch(preset.patch)}
        >
          {preset.label}
        </button>
      ))}
      <span className="mp-presets-note">只填草稿，仍需保存</span>
    </div>
  );
}

export function GroupNav({
  activeGroup,
  changedByGroup,
  onPick,
}: {
  activeGroup: string;
  changedByGroup: Map<string, number>;
  onPick: (group: (typeof GROUPS)[number]) => void;
}) {
  return (
    <nav className="mp-groups" aria-label="参数分组">
      {GROUPS.map((group) => (
        <button
          key={group.id}
          type="button"
          className={`mp-group-chip${activeGroup === group.id ? ' is-active' : ''}`}
          aria-current={activeGroup === group.id ? 'true' : undefined}
          onClick={() => onPick(group)}
        >
          {group.label}
          {changedByGroup.get(group.id) ? (
            <span className="mp-group-count">{changedByGroup.get(group.id)}</span>
          ) : null}
        </button>
      ))}
    </nav>
  );
}

export function PanelFooter({
  dangers,
  localError,
  ack,
  notice,
  dirtyCount,
  scope,
  session,
  busy,
  blocked,
  onAck,
  onClearSession,
  onDiscard,
  onSave,
}: {
  dangers: string[];
  localError: string;
  ack: boolean;
  notice: string;
  dirtyCount: number;
  scope: Scope;
  session: string;
  busy: boolean;
  blocked: boolean;
  onAck: (ack: boolean) => void;
  onClearSession: () => void;
  onDiscard: () => void;
  onSave: () => void;
}) {
  return (
    <footer className="mp-foot">
      {(dangers.length > 0 || localError) && (
        <div className="mp-danger">
          {localError ? (
            <p className="mp-danger-line">{localError}（服务端还会再校验一次）</p>
          ) : (
            <>
              {dangers.map((line) => (
                <p className="mp-danger-line" key={line}>
                  {line}
                </p>
              ))}
              <label className="mp-danger-ack">
                <input type="checkbox" checked={ack} onChange={(event) => onAck(event.target.checked)} />
                <span>我了解上面的影响</span>
              </label>
            </>
          )}
        </div>
      )}
      {notice && <p className="cfg-notice">{notice}</p>}
      <div className="cfg-actions">
        <span className="cfg-count">
          {dirtyCount > 0 ? `未保存 ${dirtyCount} 项` : '没有改动'}
        </span>
        {scope === 'session' && (
          <button type="button" className="ghost-btn" disabled={busy || !session} onClick={onClearSession}>
            清空本会话覆盖
          </button>
        )}
        <button type="button" className="ghost-btn" disabled={!dirtyCount} onClick={onDiscard}>
          放弃
        </button>
        <button type="button" className="primary-btn" disabled={!dirtyCount || blocked} onClick={onSave}>
          {scope === 'session' ? '保存到本次会话' : '保存为全局默认'}
        </button>
      </div>
    </footer>
  );
}
