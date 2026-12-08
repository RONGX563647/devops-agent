import { useDeliveryActions } from '../useDeliveryActions';
import type { Deployment, Task } from '../types';
import { DeployBadge, PriorityBadge, TaskBadge } from './StatusBadge';
import { Modal } from './Modal';

const SOURCE_LABEL: Record<Task['source'], string> = {
  manual: '手工建单',
  agent_test: '测试 Agent 自动建单',
  agent_pm: '产品 Agent 确认后建单',
  import: '导入',
};

export function TaskDetailModal({
  task,
  deployments,
  onClose,
}: {
  task: Task;
  deployments: Deployment[];
  onClose: () => void;
}) {
  const actions = useDeliveryActions();
  return (
    <Modal open title={`任务 ${task.id}`} onClose={onClose} wide>
      <div className="delivery-detail-head">
        <div>
          <h3>{task.title}</h3>
          <p className="deliver-muted">
            {SOURCE_LABEL[task.source]} · created_by={task.createdById} · {task.assignee}
          </p>
        </div>
        <div className="delivery-head-actions">
          <PriorityBadge priority={task.priority} />
          <TaskBadge status={task.status} />
        </div>
      </div>

      <div className="delivery-kv">
        <div>
          <span>负责人</span>
          <span>
            {task.assignee}（{task.assigneeType === 'agent' ? 'Agent' : '人'}）
          </span>
        </div>
        <div>
          <span>分支 / commit</span>
          <span className="mono">
            {task.branch ?? '—'} / {task.commit ?? '—'}
          </span>
        </div>
        <div>
          <span>截止日期</span>
          <span>{task.due ?? '—'}</span>
        </div>
        <div>
          <span>原始证据</span>
          <span className="mono">{task.sourceRef ?? '—'}</span>
        </div>
      </div>

      <h4 className="deliver-section-title">描述</h4>
      <p className="deliver-pre">{task.description}</p>

      {task.evidence && (
        <>
          <h4 className="deliver-section-title">证据（Agent 建单必填）</h4>
          <pre className="deliver-log">{task.evidence}</pre>
        </>
      )}

      <h4 className="deliver-section-title">关联部署（多对多）</h4>
      {deployments.length > 0 ? (
        <ul className="deliver-recent">
          {deployments.map((item) => (
            <li key={item.id}>
              <span className="mono">{item.id}</span>
              <span>
                {item.env} · {item.version}
              </span>
              <DeployBadge state={item.state} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="deliver-muted">还没有关联部署；部署成功后按 commit 自动关联。</p>
      )}

      <p className="deliver-muted">
        状态由部署推进：test 部署成功 → 待验收；prod 部署成功 → 已发布；回滚会自动退回上一态。
        人只需要在待办与进行中之间切换。
      </p>

      <div className="deliver-form-actions">
        <button type="button" className="d-btn" onClick={onClose}>
          关闭
        </button>
        {task.status === 'todo' && (
          <button type="button" className="d-btn is-primary" onClick={() => actions.moveTask.mutate({ id: task.id, status: 'doing' })}>
            开始处理
          </button>
        )}
        {task.status === 'doing' && (
          <button type="button" className="d-btn" onClick={() => actions.moveTask.mutate({ id: task.id, status: 'todo' })}>
            退回待办
          </button>
        )}
      </div>
    </Modal>
  );
}
