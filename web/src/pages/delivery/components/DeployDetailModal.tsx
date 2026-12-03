/** 部署单详情：状态机、构建日志、探活结果、配置快照与回滚入口。 */
import { formatAgo, formatDateTime } from '../../../workspace/time';
import { cancelDeployment, confirmDeployment, rollbackDeployment } from '../demoStore';
import type { Deployment, Task } from '../types';
import { Modal } from './Modal';
import { DeployBadge } from './StatusBadge';

const STEPS = [
  { key: 'queued', label: '排队' },
  { key: 'awaiting_confirm', label: '等待确认' },
  { key: 'building', label: '构建' },
  { key: 'deploying', label: '停旧起新' },
  { key: 'verifying', label: '探活' },
  { key: 'succeeded', label: '成功' },
];

function stepIndex(state: Deployment['state']): number {
  if (state === 'failed') return 2;
  if (state === 'rolling_back' || state === 'rolled_back') return 5;
  const index = STEPS.findIndex((item) => item.key === state);
  return index >= 0 ? index : 0;
}

interface Props {
  deployment: Deployment;
  tasks: Task[];
  onClose: () => void;
}

export function DeployDetailModal({ deployment, tasks, onClose }: Props) {
  const current = stepIndex(deployment.state);
  const active = deployment.state !== 'failed' && deployment.state !== 'cancelled' && deployment.state !== 'rolled_back';
  const linked = tasks.filter((task) => deployment.tasks.includes(task.id));
  const canConfirm = deployment.state === 'awaiting_confirm';
  const canCancel =
    deployment.state === 'queued' ||
    deployment.state === 'awaiting_confirm' ||
    deployment.state === 'building';
  const canRollback =
    deployment.state === 'succeeded' ||
    deployment.state === 'failed' ||
    deployment.state === 'rolled_back';
  const expiresAt = new Date(new Date(deployment.createdAt).getTime() + 15 * 60_000);

  const footer = (
    <div className="deliver-form-actions">
      <button type="button" className="d-btn" onClick={onClose}>
        关闭
      </button>
      {canCancel && (
        <button type="button" className="d-btn" onClick={() => cancelDeployment(deployment.id)}>
          取消部署单
        </button>
      )}
      {canRollback && (
        <button
          type="button"
          className="d-btn is-danger"
          onClick={() => rollbackDeployment(deployment.id)}
        >
          回滚到上一成功版本
        </button>
      )}
      {canConfirm && (
        <button
          type="button"
          className="d-btn is-primary"
          onClick={() => confirmDeployment(deployment.id)}
        >
          确认执行
        </button>
      )}
    </div>
  );

  return (
    <Modal open title={`部署单 ${deployment.id}`} onClose={onClose} wide footer={footer}>
      <div className="delivery-detail-head">
        <div>
          <h3>
            {deployment.projectName} · {deployment.env} · {deployment.version}
          </h3>
          <p className="deliver-muted">
            {deployment.trigger} · commit {deployment.commit} · {formatAgo(deployment.createdAt)}
          </p>
        </div>
        <DeployBadge state={deployment.state} />
      </div>

      <ol className="delivery-steps" aria-label="部署状态机">
        {STEPS.map((step, index) => {
          const done = index < current || (active && index === current && deployment.state === 'succeeded');
          const failed = deployment.state === 'failed' && index === current;
          return (
            <li
              key={step.key}
              className={`delivery-step${done ? ' is-done' : ''}${index === current && active ? ' is-active' : ''}${failed ? ' is-failed' : ''}`}
            >
              <span className="delivery-step-dot" aria-hidden="true" />
              <span>{step.label}</span>
            </li>
          );
        })}
      </ol>

      {deployment.state === 'awaiting_confirm' && (
        <p className="deliver-muted">
          有效至 {formatDateTime(expiresAt.toISOString())} · 15 分钟内未确认自动过期，不自动放行
        </p>
      )}

      <div className="delivery-kv">
        <div>
          <span>镜像</span>
          <code>{deployment.image}</code>
        </div>
        <div>
          <span>Digest</span>
          <code>{deployment.digest}</code>
        </div>
        <div>
          <span>耗时 / 中断</span>
          <span className="mono">
            {deployment.durationSec ? `${deployment.durationSec}s` : '—'} /{' '}
            {deployment.interruptSec ? `${deployment.interruptSec}s` : '—'}
          </span>
        </div>
        <div>
          <span>探活</span>
          <span>
            {deployment.verify.ok ? '通过' : '未通过'} · {deployment.verify.note}
          </span>
        </div>
      </div>

      <h4 className="deliver-section-title">构建日志（最后 200 行）</h4>
      <pre className="deliver-log" aria-label="构建日志">
        {deployment.buildLog}
      </pre>

      <h4 className="deliver-section-title">配置快照 · 回滚时一并恢复</h4>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="配置快照">
        <table className="data-table">
          <thead>
            <tr>
              <th>键</th>
              <th>本次生效</th>
              <th>仓库原值</th>
            </tr>
          </thead>
          <tbody>
            {deployment.snapshot.overrides.map((item) => (
              <tr key={item.key}>
                <th scope="row" className="mono">
                  {item.key}
                </th>
                <td className="mono">{item.value}</td>
                <td className="mono deliver-muted">{item.repoValue || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="deliver-muted mono">快照哈希 {deployment.snapshot.hash}</p>

      <h4 className="deliver-section-title">关联任务</h4>
      {linked.length > 0 ? (
        <ul className="deliver-recent">
          {linked.map((task) => (
            <li key={task.id}>
              <span className="mono">{task.id}</span>
              <span>{task.title}</span>
              <span className="deliver-muted">{task.assignee}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="deliver-muted">没有关联任务；部署成功后不会推进任何单。</p>
      )}

    </Modal>
  );
}
