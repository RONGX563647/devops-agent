/** 部署：左侧时间线 + 右侧常驻详情。先看队列，再看一张单的完整证据。 */
import { useState } from 'react';
import { formatAgo } from '../../workspace/time';
import { DeployCreateModal } from './components/DeployCreateModal';
import { DeployDetailPanel } from './components/DeployDetailPanel';
import { DeployBadge } from './components/StatusBadge';
import { DeliveryShell } from './DeliveryShell';
import { useDeliveryContext } from './useDeliveryContext';
import type { DeployState } from './types';

const TODAY = new Date().toDateString();

const FILTERS: { value: DeployState | 'all'; label: string }[] = [
  { value: 'all', label: '全部状态' },
  { value: 'awaiting_confirm', label: '待确认' },
  { value: 'building', label: '构建中' },
  { value: 'succeeded', label: '成功' },
  { value: 'failed', label: '失败' },
  { value: 'rolled_back', label: '已回滚' },
  { value: 'cancelled', label: '已取消' },
];

const ACTIVE_STATES: DeployState[] = [
  'queued',
  'awaiting_confirm',
  'building',
  'deploying',
  'verifying',
  'rolling_back',
];

export function Deployments() {
  const ctx = useDeliveryContext();
  const [creating, setCreating] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filter, setFilter] = useState<DeployState | 'all'>('all');
  const [query, setQuery] = useState('');

  const scoped = ctx.data.deployments.filter(
    (item) => item.projectId === ctx.projectId && item.env === ctx.env,
  );
  const rows = scoped.filter((item) => {
    if (filter !== 'all' && item.state !== filter) return false;
    const text = `${item.id} ${item.version} ${item.commit} ${item.message}`.toLowerCase();
    return text.includes(query.trim().toLowerCase());
  });

  const succeeded = scoped.filter((item) => item.state === 'succeeded');
  const currentVersion = succeeded[0]?.version ?? '—';
  const today = scoped.filter((item) => new Date(item.createdAt).toDateString() === TODAY);
  const rollbacks = scoped.filter((item) => item.state === 'rolled_back');
  const interrupts = scoped
    .map((item) => item.interruptSec)
    .filter((value): value is number => typeof value === 'number');
  const avgInterrupt = interrupts.length
    ? `${Math.round(interrupts.reduce((sum, value) => sum + value, 0) / interrupts.length)}s`
    : '—';
  const queued = scoped.filter((item) => ACTIVE_STATES.includes(item.state)).length;
  const active = rows.find((item) => item.id === selectedId) ?? rows[0];
  const allProjectTasks = ctx.data.tasks.filter((task) => task.projectId === ctx.projectId);
  const openTasks = allProjectTasks.filter(
    (task) => task.status !== 'done' && task.status !== 'review',
  );

  return (
    <DeliveryShell
      title="部署"
      subtitle="同环境串行；test 自动部署，prod 只认 tag 且需人工确认，探活失败自动回滚"
      actions={
        <button type="button" className="d-btn is-primary" onClick={() => setCreating(true)}>
          发起部署
        </button>
      }
    >
      <div className="cockpit-summary">
        <div className="cockpit-summary-main">
          <span className="cockpit-summary-label">当前版本</span>
          <strong className="cockpit-summary-version mono">{currentVersion}</strong>
          <span className="cockpit-summary-meta">
            {ctx.project?.name ?? '未选项目'} · {ctx.env} · 最近一次成功部署
          </span>
        </div>
        <dl className="cockpit-summary-metrics">
          <div>
            <dt>今日部署</dt>
            <dd className="mono">{today.length}</dd>
          </div>
          <div>
            <dt>平均中断</dt>
            <dd className="mono">{avgInterrupt}</dd>
          </div>
          <div>
            <dt>自动回滚</dt>
            <dd className="mono">{rollbacks.length}</dd>
          </div>
          <div>
            <dt>队列中</dt>
            <dd className="mono">{queued}</dd>
          </div>
        </dl>
      </div>

      <div className="cockpit-split">
        <aside className="cockpit-rail" aria-label="部署记录">
          <div className="cockpit-rail-head">
            <div className="cockpit-rail-title">
              <h2>部署记录</h2>
              <span className="mono">{rows.length}</span>
            </div>
            <div className="cockpit-rail-filters">
              <select
                aria-label="按状态筛选"
                value={filter}
                onChange={(event) => setFilter(event.target.value as DeployState | 'all')}
              >
                {FILTERS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索单号 / 版本"
                aria-label="搜索部署单"
              />
            </div>
          </div>
          <div className="cockpit-rail-body">
            {rows.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`cockpit-item${active?.id === item.id ? ' is-active' : ''}${item.state === 'awaiting_confirm' ? ' is-attention' : ''}`}
                aria-current={active?.id === item.id ? 'true' : undefined}
                onClick={() => setSelectedId(item.id)}
              >
                <span className="cockpit-item-top">
                  <span className="cockpit-item-version mono">{item.version}</span>
                  <DeployBadge state={item.state} />
                </span>
                <span className="cockpit-item-sub">
                  {item.trigger} · {formatAgo(item.createdAt)}
                  {item.durationSec ? ` · ${item.durationSec}s` : ''}
                </span>
                <span className="cockpit-item-commit mono">{item.commit}</span>
                <span className="cockpit-item-message">{item.message}</span>
              </button>
            ))}
            {rows.length === 0 && <p className="deliver-empty">当前筛选没有部署单。</p>}
          </div>
        </aside>

        {active ? (
          <DeployDetailPanel
            deployment={active}
            tasks={allProjectTasks}
            versions={succeeded.slice(0, 5)}
          />
        ) : (
          <section className="cockpit-detail is-empty">
            <p>先发起一次部署，或调整筛选条件。</p>
          </section>
        )}
      </div>

      <DeployCreateModal
        open={creating}
        project={ctx.project}
        env={ctx.env}
        tasks={openTasks}
        onClose={() => setCreating(false)}
        onCreated={(id) => setSelectedId(id)}
      />
    </DeliveryShell>
  );
}
