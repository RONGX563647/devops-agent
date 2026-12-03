/** 部署：按项目 / 环境列出部署单，覆盖排队、确认、构建、探活、回滚全状态。 */
import { useState } from 'react';
import { formatAgo } from '../../workspace/time';
import { DeployCreateModal } from './components/DeployCreateModal';
import { DeployDetailModal } from './components/DeployDetailModal';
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

export function Deployments() {
  const ctx = useDeliveryContext();
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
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
  const stats = { currentVersion, today: today.length, rollbacks: rollbacks.length, avgInterrupt };

  const active = selected ? ctx.data.deployments.find((item) => item.id === selected) : undefined;
  const allProjectTasks = ctx.data.tasks.filter((task) => task.projectId === ctx.projectId);
  const projectTasks = allProjectTasks.filter(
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
      <div className="delivery-stats">
        <div className="delivery-stat">
          <span>当前版本</span>
          <strong className="mono">{stats.currentVersion}</strong>
          <small>{ctx.project?.name ?? '未选项目'} · {ctx.env}</small>
        </div>
        <div className="delivery-stat">
          <span>今日部署</span>
          <strong className="mono">{stats.today}</strong>
          <small>当前环境</small>
        </div>
        <div className="delivery-stat">
          <span>自动回滚</span>
          <strong className="mono">{stats.rollbacks}</strong>
          <small>探活失败或人工回滚</small>
        </div>
        <div className="delivery-stat">
          <span>平均中断</span>
          <strong className="mono">{stats.avgInterrupt}</strong>
          <small>单服务 10–30s</small>
        </div>
      </div>

      <div className="deliver-toolbar">
        <label>
          <span className="deliver-muted">状态</span>
          <select value={filter} onChange={(event) => setFilter(event.target.value as DeployState | 'all')}>
            {FILTERS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索部署单 / 版本 / commit"
          aria-label="搜索部署单"
        />
        <span className="deliver-muted">
          共 {rows.length} 条 · 同环境串行，可取消排队单
        </span>
      </div>

      <div className="table-scroll" tabIndex={0} role="region" aria-label="部署单列表">
        <table className="data-table">
          <thead>
            <tr>
              <th>部署单</th>
              <th>时间</th>
              <th>状态</th>
              <th>触发</th>
              <th>版本 / commit</th>
              <th>耗时 / 中断</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item) => (
              <tr
                key={item.id}
                className={item.state === 'awaiting_confirm' ? 'is-attention' : undefined}
              >
                <th scope="row" className="mono">
                  {item.id}
                  <span className="deliver-row-sub">{item.message}</span>
                </th>
                <td>{formatAgo(item.createdAt)}</td>
                <td>
                  <DeployBadge state={item.state} />
                </td>
                <td>{item.trigger}</td>
                <td className="mono">
                  {item.version}
                  <span className="deliver-row-sub">{item.commit}</span>
                </td>
                <td className="mono">
                  {item.durationSec ? `${item.durationSec}s` : '—'} /{' '}
                  {item.interruptSec ? `${item.interruptSec}s` : '—'}
                </td>
                <td>
                  <button type="button" className="d-btn is-sm" onClick={() => setSelected(item.id)}>
                    查看
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="deliver-empty">当前筛选没有部署单。</p>}
      </div>

      {active && (
        <DeployDetailModal
          deployment={active}
          tasks={allProjectTasks}
          onClose={() => setSelected(null)}
        />
      )}
      <DeployCreateModal
        open={creating}
        project={ctx.project}
        env={ctx.env}
        tasks={projectTasks}
        onClose={() => setCreating(false)}
        onCreated={(id) => setSelected(id)}
      />
    </DeliveryShell>
  );
}
