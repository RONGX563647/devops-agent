/** 容器：按项目 / 环境聚合服务实例，提供状态、日志、重启与显式删除。 */
import { useState } from 'react';
import { formatAgo } from '../../workspace/time';
import { ContainerDetailModal } from './components/ContainerDetailModal';
import { ContainerBadge } from './components/StatusBadge';
import { DeliveryShell } from './DeliveryShell';
import { useDeliveryContext } from './useDeliveryContext';

export function Containers() {
  const ctx = useDeliveryContext();
  const [selected, setSelected] = useState<string | null>(null);
  const [onlyProblem, setOnlyProblem] = useState(false);

  const rows = ctx.data.containers.filter((item) => {
    if (item.projectId !== ctx.projectId || item.env !== ctx.env) return false;
    if (onlyProblem && item.state !== 'unhealthy' && item.state !== 'exited') return false;
    return true;
  });
  const all = ctx.data.containers.filter(
    (item) => item.projectId === ctx.projectId && item.env === ctx.env,
  );
  const running = all.filter((item) => item.state === 'running').length;
  const unhealthy = all.filter((item) => item.state === 'unhealthy' || item.state === 'exited').length;
  const restarts = all.reduce((sum, item) => sum + item.restarts, 0);
  const environment = ctx.project?.environments.find((item) => item.name === ctx.env);
  const active = selected ? ctx.data.containers.find((item) => item.id === selected) : undefined;

  return (
    <DeliveryShell
      title="容器"
      subtitle="按项目与环境聚合；日志最近 2000 行，重启需确认（prod），删除只有显式操作"
    >
      <div className="delivery-stats">
        <div className="delivery-stat">
          <span>运行中</span>
          <strong className="mono">{running}</strong>
          <small>共 {all.length} 个服务</small>
        </div>
        <div className="delivery-stat">
          <span>异常</span>
          <strong className="mono">{unhealthy}</strong>
          <small>不健康或已退出</small>
        </div>
        <div className="delivery-stat">
          <span>累计重启</span>
          <strong className="mono">{restarts}</strong>
          <small>当前环境</small>
        </div>
        <div className="delivery-stat">
          <span>入口</span>
          <strong className="mono">{environment?.domain ?? '—'}</strong>
          <small>Caddy 反代 · 自动证书</small>
        </div>
      </div>

      <div className="deliver-toolbar">
        <label className="deliver-check">
          <input
            type="checkbox"
            checked={onlyProblem}
            onChange={(event) => setOnlyProblem(event.target.checked)}
          />
          <span>只看异常</span>
        </label>
        <span className="deliver-muted">
          {ctx.project?.name ?? '未选项目'} · {ctx.env} · 容器按服务聚合
        </span>
      </div>

      <div className="table-scroll" tabIndex={0} role="region" aria-label="容器列表">
        <table className="data-table">
          <thead>
            <tr>
              <th>服务</th>
              <th>状态</th>
              <th>镜像 / sha</th>
              <th>启动时间</th>
              <th>重启</th>
              <th>资源</th>
              <th>端口</th>
              <th>健康检查</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item) => (
              <tr key={item.id}>
                <th scope="row">{item.service}</th>
                <td>
                  <ContainerBadge state={item.state} />
                </td>
                <td className="mono">
                  {item.image}
                  <span className="deliver-row-sub">{item.sha}</span>
                </td>
                <td>{formatAgo(item.startedAt)}</td>
                <td className="mono">{item.restarts}</td>
                <td className="mono">
                  {item.cpu} · {item.memory}
                </td>
                <td className="mono">{item.ports.join(', ') || '—'}</td>
                <td>
                  {item.healthPath}
                  <span className="deliver-row-sub">{item.healthNote}</span>
                </td>
                <td>
                  <button type="button" className="d-btn is-sm" onClick={() => setSelected(item.id)}>
                    详情
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="deliver-empty">当前筛选没有容器。</p>}
      </div>

      {active && (
        <ContainerDetailModal
          container={active}
          variables={environment?.variables ?? []}
          onClose={() => setSelected(null)}
        />
      )}
    </DeliveryShell>
  );
}
