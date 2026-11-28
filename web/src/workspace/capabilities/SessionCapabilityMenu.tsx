/** 会话内「本轮能力」浮层：只做会话级覆盖，不提供新增/编辑（SPEC-0024 §5.5）。
 *
 * 用披露面板而不是 `role="menu"`：条目是可切换的开关，不是命令列表，
 * 菜单语义会把开关读成菜单项，键盘行为也会被劫持。
 */
import { useId, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import './capabilities.css';
import { Link } from 'react-router-dom';
import {
  fetchCapabilities,
  fetchEffectiveCapabilities,
  setCapabilityBinding,
} from '../../api/capabilities';
import type { CapabilityItem } from '../../types/capability';

interface Props {
  session: string;
  /** 当前权限档位：决定哪些写型工具会被藏掉。 */
  profile?: string;
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : '切换失败';
}

function sessionBinding(item: CapabilityItem, session: string) {
  return item.bindings.find(
    (binding) => binding.scope === 'session' && binding.scope_id === session,
  );
}

export function SessionCapabilityMenu({ session, profile = 'workspace' }: Props) {
  const panelId = useId();
  const [open, setOpen] = useState(false);
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const [pending, setPending] = useState<Record<string, boolean>>({});
  const [error, setError] = useState('');

  // 只有展开时才请求：对话页不该为常驻按钮多拉两组列表。
  const effective = useQuery({
    queryKey: ['capabilities', 'effective', session],
    queryFn: () => fetchEffectiveCapabilities(session, profile),
    enabled: open,
    retry: 0,
  });
  const mcp = useQuery({
    queryKey: ['capabilities', 'mcp'],
    queryFn: () => fetchCapabilities('mcp', '', session),
    enabled: open,
    retry: 0,
  });
  const skill = useQuery({
    queryKey: ['capabilities', 'skill'],
    queryFn: () => fetchCapabilities('skill', '', session),
    enabled: open,
    retry: 0,
  });

  const overridable = [...(mcp.data?.items ?? []), ...(skill.data?.items ?? [])].filter(
    (item) => item.enabled || item.effective,
  );

  const isOn = (item: CapabilityItem) =>
    overrides[item.id] ?? (sessionBinding(item, session)?.enabled ?? item.effective);

  async function toggle(item: CapabilityItem) {
    const next = !isOn(item);
    setOverrides((prev) => ({ ...prev, [item.id]: next }));
    setPending((prev) => ({ ...prev, [item.id]: true }));
    setError('');
    try {
      await setCapabilityBinding(item.id, { scope: 'session', scope_id: session, enabled: next });
      await Promise.all([
        effective.refetch(),
        mcp.refetch(),
        skill.refetch(),
      ]);
      setOverrides((prev) => {
        const rest = { ...prev };
        delete rest[item.id];
        return rest;
      });
    } catch (err) {
      setOverrides((prev) => ({ ...prev, [item.id]: !next }));
      setError(describe(err));
    } finally {
      setPending((prev) => {
        const rest = { ...prev };
        delete rest[item.id];
        return rest;
      });
    }
  }

  const tools = effective.data?.tools ?? [];
  const skills = effective.data?.skills ?? [];
  const hidden = effective.data?.hidden.length ?? 0;
  const loading = effective.isLoading || mcp.isLoading || skill.isLoading;

  return (
    <div
      className="cap-menu"
      onKeyDown={(event) => {
        if (event.key === 'Escape') setOpen(false);
      }}
    >
      <button
        type="button"
        className="cap-menu-trigger"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
      >
        能力
      </button>

      {open && (
        <div className="cap-menu-panel" id={panelId} role="group" aria-label="本轮能力">
          <p className="cap-menu-note" role="status">
            下一轮生效：只影响当前会话
          </p>
          <div className="cap-menu-head">
            <span>本轮能力</span>
            <Link to="/?tab=capabilities">管理全部 →</Link>
          </div>

          {loading && <p className="muted">正在读取…</p>}
          {!loading && tools.length === 0 && skills.length === 0 && (
            <p className="muted">当前会话没有可用的 MCP 工具或技能。</p>
          )}

          {tools.length > 0 && (
            <>
              <h4 className="cap-menu-title">工具</h4>
              <ul className="cap-menu-list">
                {tools.map((tool) => (
                  <li key={tool.name}>
                    <span className="mono cap-menu-name">{tool.name}</span>
                    <span className="cap-badge">{tool.read_only ? '只读' : '写'}</span>
                  </li>
                ))}
              </ul>
            </>
          )}

          {skills.length > 0 && (
            <>
              <h4 className="cap-menu-title">技能</h4>
              <ul className="cap-menu-list">
                {skills.map((item) => (
                  <li key={item.id}>
                    <span className="cap-menu-name">{item.name}</span>
                    <span className="cap-badge">{item.placement}</span>
                  </li>
                ))}
              </ul>
            </>
          )}

          <h4 className="cap-menu-title">会话覆盖</h4>
          {overridable.length === 0 && <p className="muted">没有可覆盖的能力。</p>}
          <ul className="cap-menu-list">
            {overridable.map((item) => {
              const on = isOn(item);
              const busy = Boolean(pending[item.id]);
              return (
                <li key={item.id}>
                  <span className="cap-menu-name">{item.name}</span>
                  <span className="cap-badge">{item.kind === 'mcp' ? 'MCP' : '技能'}</span>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={on}
                    aria-label={`本会话启用 ${item.name}`}
                    className="cap-switch"
                    disabled={busy}
                    onClick={() => void toggle(item)}
                  >
                    <span className="cap-switch-thumb" aria-hidden="true" />
                  </button>
                </li>
              );
            })}
          </ul>

          {hidden > 0 && <p className="cap-hint">另有 {hidden} 项被权限 / 健康 / 绑定隐藏。</p>}
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
