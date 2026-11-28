/** 概览：只从列表推导计数，不额外请求 `/api/capabilities/health`，避免两个口径打架。 */
import type { CapabilityItem, CapabilityPlacement } from '../../types/capability';

const PLACEMENT_LABELS: Record<CapabilityPlacement, string> = {
  local: '本机',
  opensandbox: '沙箱',
  auto: '自动',
  remote: '远程',
};

interface Props {
  items: CapabilityItem[];
}

export function Overview({ items }: Props) {
  const enabled = items.filter((item) => item.enabled);
  const ready = enabled.filter((item) => item.health === 'ready').length;
  const unhealthy = enabled.length - ready;
  const byPlacement = enabled.reduce<Record<string, number>>((acc, item) => {
    acc[item.placement] = (acc[item.placement] ?? 0) + 1;
    return acc;
  }, {});

  return (
    <section className="cap-overview" aria-label="能力概览">
      <div className="cap-metrics">
        <div className="cap-metric">
          <span className="cap-metric-value">{items.length}</span>
          <span className="cap-metric-label">总数</span>
        </div>
        <div className="cap-metric">
          <span className="cap-metric-value">{enabled.length}</span>
          <span className="cap-metric-label">已启用</span>
        </div>
        <div className="cap-metric">
          <span className="cap-metric-value is-ok">{ready}</span>
          <span className="cap-metric-label">就绪</span>
        </div>
        <div className="cap-metric">
          <span className="cap-metric-value is-warn">{unhealthy}</span>
          <span className="cap-metric-label">异常</span>
        </div>
      </div>

      <h3 className="cap-section-title">放置分布（已启用）</h3>
      {enabled.length === 0 ? (
        <p className="muted">还没有启用任何能力。</p>
      ) : (
        <ul className="cap-bars">
          {(Object.keys(byPlacement) as CapabilityPlacement[]).map((placement) => (
            <li className="cap-bar-row" key={placement}>
              <span className="cap-bar-label">{PLACEMENT_LABELS[placement]}</span>
              <span className="cap-bar-track" aria-hidden="true">
                <span
                  className="cap-bar-fill"
                  style={{ width: `${(byPlacement[placement] / enabled.length) * 100}%` }}
                />
              </span>
              <span className="cap-bar-value">{byPlacement[placement]}</span>
            </li>
          ))}
        </ul>
      )}

      <h3 className="cap-section-title">按类型</h3>
      <ul className="cap-plain-list">
        <li>
          <span>MCP</span>
          <span>{items.filter((item) => item.kind === 'mcp').length}</span>
        </li>
        <li>
          <span>技能</span>
          <span>{items.filter((item) => item.kind === 'skill').length}</span>
        </li>
      </ul>
    </section>
  );
}
