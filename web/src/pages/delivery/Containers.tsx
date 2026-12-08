import { useState } from 'react';
import { formatAgo } from '../../workspace/time';
import { ContainerDetailPanel } from './components/ContainerDetailPanel';
import { ContainerBadge } from './components/StatusBadge';
import { DeliveryShell } from './DeliveryShell';
import { useDeliveryContext } from './useDeliveryContext';
import { useDeliveryActions } from './useDeliveryActions';

export function Containers() {
  const ctx = useDeliveryContext();
  const actions = useDeliveryActions();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [onlyProblem, setOnlyProblem] = useState(false);
  const [query, setQuery] = useState('');

  const all = ctx.data.containers.filter(
    (item) => item.projectId === ctx.projectId && item.env === ctx.env,
  );
  const rows = all.filter((item) => {
    if (onlyProblem && item.state === 'running') return false;
    const text = `${item.service} ${item.image} ${item.sha}`.toLowerCase();
    return text.includes(query.trim().toLowerCase());
  });
  const running = all.filter((item) => item.state === 'running').length;
  const unhealthy = all.filter(
    (item) => item.state === 'unhealthy' || item.state === 'exited',
  ).length;
  const restarts = all.reduce((sum, item) => sum + item.restarts, 0);
  const environment = ctx.project?.environments.find((item) => item.name === ctx.env);
  const active = rows.find((item) => item.id === selectedId) ?? rows[0];

  return (
    <DeliveryShell
      title="容器"
      subtitle="按项目与环境聚合；日志最近 2000 行，test 直接重启、prod 需确认，删除只有显式操作"
    >
      <div className="cockpit-summary">
        <div className="cockpit-summary-main">
          <span className="cockpit-summary-label">运行状态</span>
          <strong className="cockpit-summary-version mono">
            {running}/{all.length}
          </strong>
          <span className="cockpit-summary-meta">
            {ctx.project?.name ?? '未选项目'} · {ctx.env} · {environment?.domain ?? '入口未配置'}
          </span>
        </div>
        <dl className="cockpit-summary-metrics">
          <div>
            <dt>异常</dt>
            <dd className="mono">{unhealthy}</dd>
          </div>
          <div>
            <dt>累计重启</dt>
            <dd className="mono">{restarts}</dd>
          </div>
          <div>
            <dt>服务数</dt>
            <dd className="mono">{all.length}</dd>
          </div>
        </dl>
      </div>

      <div className="cockpit-split">
        <aside className="cockpit-rail" aria-label="服务列表">
          <div className="cockpit-rail-head">
            <div className="cockpit-rail-title">
              <h2>服务</h2>
              <span className="mono">{rows.length}</span>
            </div>
            <div className="cockpit-rail-filters">
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索服务 / 镜像"
                aria-label="搜索容器"
              />
            </div>
            <label className="deliver-check cockpit-rail-toggle">
              <input
                type="checkbox"
                checked={onlyProblem}
                onChange={(event) => setOnlyProblem(event.target.checked)}
              />
              <span>只看异常</span>
            </label>
          </div>
          <div className="cockpit-rail-body">
            {rows.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`cockpit-item${active?.id === item.id ? ' is-active' : ''}${item.state === 'unhealthy' ? ' is-attention' : ''}`}
                aria-current={active?.id === item.id ? 'true' : undefined}
                onClick={() => setSelectedId(item.id)}
              >
                <span className="cockpit-item-top">
                  <span className="cockpit-item-version">{item.service}</span>
                  <ContainerBadge state={item.state} />
                </span>
                <span className="cockpit-item-sub mono">
                  {item.image} · {item.sha}
                </span>
                <span className="cockpit-item-meta">
                  重启 {item.restarts} · {formatAgo(item.startedAt)}
                  {item.ports.length > 0 ? ` · ${item.ports.join('/')}` : ''}
                </span>
              </button>
            ))}
            {rows.length === 0 && <p className="deliver-empty">当前筛选没有容器。</p>}
          </div>
        </aside>

        {active ? (
          <ContainerDetailPanel
            container={active}
            variables={environment?.variables ?? []}
            probing={actions.probe.isPending}
            onProbe={(container) =>
              actions.probe.mutate({ id: container.id.split('-')[0], baseUrl: '' })
            }
          />
        ) : (
          <section className="cockpit-detail is-empty">
            <p>还没有容器；部署成功后会自动出现。</p>
          </section>
        )}
      </div>
    </DeliveryShell>
  );
}
