import { useId, useRef, useState, type KeyboardEvent } from 'react';
import { formatAgo } from '../../../workspace/time';
import type { Deployment, Task } from '../types';
import { useDeliveryActions } from '../useDeliveryActions';
import { DeployBadge, TaskBadge } from './StatusBadge';

const STAGES = [
  { key: 'queued', label: '排队', hint: '同环境串行' },
  { key: 'awaiting_confirm', label: '确认', hint: 'prod 15 分钟' },
  { key: 'building', label: '构建', hint: '产出 digest' },
  { key: 'deploying', label: '停旧起新', hint: '中断 10–30s' },
  { key: 'verifying', label: '探活', hint: '失败自动回滚' },
  { key: 'succeeded', label: '完成', hint: '当前版本' },
] as const;

const TABS = [
  { key: 'overview', label: '概览' },
  { key: 'log', label: '构建日志' },
  { key: 'snapshot', label: '配置快照' },
  { key: 'tasks', label: '关联任务' },
] as const;

type TabKey = (typeof TABS)[number]['key'];

function stageIndex(deployment: Deployment): number {
  if (deployment.state === 'failed') {
    return deployment.verify.attempts === 0 ? 2 : 4;
  }
  if (deployment.state === 'rolling_back' || deployment.state === 'rolled_back') return 4;
  const index = STAGES.findIndex((item) => item.key === deployment.state);
  return index >= 0 ? index : 0;
}

function finishedLabel(state: Deployment['state']): string {
  if (state === 'succeeded') return '探活通过，切换当前版本';
  if (state === 'failed') return '部署失败，保留失败现场';
  if (state === 'rolled_back') return '已回滚并恢复配置快照';
  return '部署单已结束';
}

function OverviewPane({
  deployment,
  linked,
  versions,
}: {
  deployment: Deployment;
  linked: Task[];
  versions: Deployment[];
}) {
  const pending = deployment.state === 'queued' || deployment.state === 'awaiting_confirm';
  return (
    <div className="deploy-overview">
      <dl className="cockpit-facts">
        <div>
          <dt>镜像</dt>
          <dd className="mono">{deployment.image}</dd>
        </div>
        <div>
          <dt>Digest</dt>
          <dd className="mono">{deployment.digest}</dd>
        </div>
        <div>
          <dt>耗时 / 中断</dt>
          <dd className="mono">
            {deployment.durationSec ? `${deployment.durationSec}s` : '—'} /{' '}
            {deployment.interruptSec ? `${deployment.interruptSec}s` : '—'}
          </dd>
        </div>
        <div>
          <dt>探活</dt>
          <dd>
            {deployment.verify.ok ? '通过' : '未通过'} · {deployment.verify.note}
          </dd>
        </div>
        <div>
          <dt>快照</dt>
          <dd className="mono">{deployment.snapshot.hash}</dd>
        </div>
        <div>
          <dt>操作人</dt>
          <dd>{deployment.operator}</dd>
        </div>
      </dl>
      <p className="cockpit-note">
        回滚会恢复本次生效的配置快照，而不是当前配置；任务状态由 test / prod 部署结果自动推进。
      </p>
      <div className="deploy-overview-cols">
        <div>
          <h4>构建日志 · 末尾</h4>
          {pending ? (
            <p className="cockpit-note">
              确认后开始构建，日志会在这里滚动出现；当前还没有构建输出。
            </p>
          ) : (
            <pre className="deliver-log is-compact" aria-label="构建日志摘要">
              {deployment.buildLog.split('\n').slice(-6).join('\n')}
            </pre>
          )}
        </div>
        <div>
          <h4>关联任务 · {linked.length}</h4>
          {linked.length > 0 ? (
            <ul className="cockpit-task-list">
              {linked.slice(0, 4).map((task) => (
                <li key={task.id}>
                  <span className="mono">{task.id}</span>
                  <span className="cockpit-task-title">{task.title}</span>
                  <TaskBadge status={task.status} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="cockpit-note">没有关联任务。</p>
          )}
          <h4>操作日志</h4>
          <ul className="deploy-events">
            <li>
              <span className="deploy-event-dot" aria-hidden="true" />
              创建部署单 · {deployment.trigger}
              <time>{formatAgo(deployment.createdAt)}</time>
            </li>
            {!pending && (
              <li>
                <span className="deploy-event-dot" aria-hidden="true" />
                开始构建
                <time>{formatAgo(deployment.startedAt ?? deployment.createdAt)}</time>
              </li>
            )}
            {deployment.finishedAt && (
              <li>
                <span className="deploy-event-dot" aria-hidden="true" />
                {finishedLabel(deployment.state)}
                <time>{formatAgo(deployment.finishedAt)}</time>
              </li>
            )}
          </ul>
          <h4>可回滚版本</h4>
          {versions.length > 0 ? (
            <ul className="deploy-versions">
              {versions.map((item) => (
                <li key={item.id}>
                  <span className="mono">{item.version}</span>
                  <span className="deliver-muted">{formatAgo(item.createdAt)}</span>
                  {item.id === deployment.id && <span className="delivery-badge is-info">当前</span>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="cockpit-note">这个环境还没有成功版本。</p>
          )}
        </div>
      </div>
    </div>
  );
}

function PipelineStages({
  current,
  failed,
  rolled,
}: {
  current: number;
  failed: boolean;
  rolled: boolean;
}) {
  return (
    <ol className="deploy-pipeline" aria-label="部署阶段">
      {STAGES.map((stage, index) => {
        const state =
          index < current ? 'is-done' : index === current ? (failed || rolled ? 'is-bad' : 'is-active') : '';
        return (
          <li key={stage.key} className={`deploy-stage ${state}`.trim()}>
            <span className="deploy-stage-dot" aria-hidden="true" />
            <strong>{stage.label}</strong>
            <small>{stage.hint}</small>
          </li>
        );
      })}
    </ol>
  );
}

function DeployCallouts({
  deployment,
  canConfirm,
  failed,
  rolled,
  actions,
}: {
  deployment: Deployment;
  canConfirm: boolean;
  failed: boolean;
  rolled: boolean;
  actions: ReturnType<typeof useDeliveryActions>;
}) {
  return (
    <>
      {canConfirm && (
        <div className="cockpit-callout is-warn" role="note">
          <div>
            <strong>等待人工确认</strong>
            <span>
              注意：审批单会按服务端 TTL 过期，过期后需重新发起；平台不会自动放行。
            </span>
          </div>
          <button type="button" className="d-btn is-primary" onClick={() =>
            deployment.approvalId
              ? actions.approve.mutate({
                  id: deployment.approvalId,
                  approved: true,
                  decidedBy: 'console',
                })
              : actions.startDeploy.mutate(deployment.id)
          }>
            确认执行
          </button>
        </div>
      )}
      {failed && (
        <div className="cockpit-callout is-danger" role="note">
          <div>
            <strong>部署失败</strong>
            <span>{deployment.verify.note} · 旧容器保持原状，失败现场已保留。</span>
          </div>
          <button type="button" className="d-btn is-danger" onClick={() => actions.rollback.mutate(deployment.id)}>
            回滚到上一版本
          </button>
        </div>
      )}
      {rolled && (
        <div className="cockpit-callout is-warn" role="note">
          <div>
            <strong>已回滚</strong>
            <span>{deployment.verify.note} · 配置快照已一并恢复。</span>
          </div>
        </div>
      )}
    </>
  );
}

function TabBar({
  tab,
  linkedCount,
  panelId,
  onSelect,
}: {
  tab: TabKey;
  linkedCount: number;
  panelId: string;
  onSelect: (key: TabKey) => void;
}) {
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  function onTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number | null = null;
    if (event.key === 'ArrowRight') next = (index + 1) % TABS.length;
    else if (event.key === 'ArrowLeft') next = (index - 1 + TABS.length) % TABS.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = TABS.length - 1;
    if (next === null) return;
    event.preventDefault();
    onSelect(TABS[next].key);
    tabRefs.current[next]?.focus();
  }

  return (
    <div className="cockpit-tabs" role="tablist" aria-label="部署单视图">
      {TABS.map((item, index) => {
        const active = tab === item.key;
        return (
          <button
            key={item.key}
            ref={(node) => {
              tabRefs.current[index] = node;
            }}
            type="button"
            role="tab"
            id={`${panelId}-${item.key}`}
            aria-selected={active}
            aria-controls={`${panelId}-panel`}
            tabIndex={active ? 0 : -1}
            className={`cockpit-tab${active ? ' is-active' : ''}`}
            onClick={() => onSelect(item.key)}
            onKeyDown={(event) => onTabKey(event, index)}
          >
            {item.label}
            {item.key === 'tasks' && linkedCount > 0 ? ` ${linkedCount}` : ''}
          </button>
        );
      })}
    </div>
  );
}

export function DeployDetailPanel({
  deployment,
  tasks,
  versions,
}: {
  deployment: Deployment;
  tasks: Task[];
  versions: Deployment[];
}) {
  const actions = useDeliveryActions();
  const [tab, setTab] = useState<TabKey>('overview');
  const panelId = useId();
  const current = stageIndex(deployment);
  const failed = deployment.state === 'failed';
  const rolled = deployment.state === 'rolled_back';
  const linked = tasks.filter((task) => deployment.tasks.includes(task.id));
  const canConfirm = deployment.state === 'awaiting_confirm';
  const canCancel =
    deployment.state === 'queued' ||
    deployment.state === 'awaiting_confirm' ||
    deployment.state === 'building';
  const canRollbackHeader = deployment.state === 'succeeded';

  return (
    <section className="cockpit-detail" aria-label={`部署单 ${deployment.id}`}>
      <header className="cockpit-detail-head">
        <div className="cockpit-detail-title">
          <span className="cockpit-detail-id mono">{deployment.id}</span>
          <DeployBadge state={deployment.state} />
          <strong className="cockpit-detail-version">{deployment.version}</strong>
          <span className="cockpit-detail-meta mono">
            {deployment.env} · {deployment.trigger} · {deployment.commit} ·{' '}
            {formatAgo(deployment.createdAt)}
          </span>
        </div>
        <div className="cockpit-detail-actions">
          {canCancel && (
            <button
              type="button"
              className="d-btn is-sm"
              onClick={() => actions.failDeploy.mutate({ id: deployment.id, reason: '人工取消' })}
            >
              取消
            </button>
          )}
          {canRollbackHeader && (
            <button
              type="button"
              className="d-btn is-sm is-danger"
              onClick={() => actions.rollback.mutate(deployment.id)}
            >
              回滚
            </button>
          )}
        </div>
      </header>

      <PipelineStages current={current} failed={failed} rolled={rolled} />

      <DeployCallouts
        deployment={deployment}
        canConfirm={canConfirm}
        failed={failed}
        rolled={rolled}
        actions={actions}
      />

      <TabBar tab={tab} linkedCount={linked.length} panelId={panelId} onSelect={setTab} />

      <div
        className="cockpit-tabpanel"
        role="tabpanel"
        id={`${panelId}-panel`}
        aria-labelledby={`${panelId}-${tab}`}
      >
        {tab === 'overview' && <OverviewPane deployment={deployment} linked={linked} versions={versions} />}

        {tab === 'log' && (
          <pre className="deliver-log is-tall" aria-label="构建日志">
            {deployment.buildLog}
          </pre>
        )}

        {tab === 'snapshot' && (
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
            <p className="cockpit-note mono">服务清单：{deployment.snapshot.repoServices.join(' · ')}</p>
          </div>
        )}

        {tab === 'tasks' && (
          <>
            {linked.length > 0 ? (
              <ul className="cockpit-task-list">
                {linked.map((task) => (
                  <li key={task.id}>
                    <span className="mono">{task.id}</span>
                    <span className="cockpit-task-title">{task.title}</span>
                    <TaskBadge status={task.status} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="cockpit-note">没有关联任务；这张部署单不会推进任何任务状态。</p>
            )}
          </>
        )}
      </div>
    </section>
  );
}
