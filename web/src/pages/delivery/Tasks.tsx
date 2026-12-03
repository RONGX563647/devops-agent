/** 项目管理（M3）：四态看板 + 两条建单流水线（测试自动 / 产品确认后）。 */
import { useState } from 'react';
import { ProductDocModal } from './components/ProductDocModal';
import { TaskCreateModal } from './components/TaskCreateModal';
import { TaskDetailModal } from './components/TaskDetailModal';
import { TestAgentModal } from './components/TestAgentModal';
import { PriorityBadge } from './components/StatusBadge';
import { DeliveryShell } from './DeliveryShell';
import { useDeliveryContext } from './useDeliveryContext';
import type { Task, TaskStatus } from './types';

const COLUMNS: { status: TaskStatus; label: string; hint: string }[] = [
  { status: 'todo', label: '待办', hint: '建单即进入' },
  { status: 'doing', label: '进行中', hint: '有人接单或建了分支' },
  { status: 'review', label: '待验收', hint: '关联 test 部署成功' },
  { status: 'done', label: '已发布', hint: '关联 prod 部署成功' },
];

const SOURCE_LABEL: Record<Task['source'], string> = {
  manual: '手工',
  agent_test: 'agent:test',
  agent_pm: 'agent:pm',
  import: '导入',
};

export function Tasks() {
  const ctx = useDeliveryContext();
  const [creating, setCreating] = useState(false);
  const [testing, setTesting] = useState(false);
  const [productDoc, setProductDoc] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState('');

  const scoped = ctx.data.tasks.filter((task) => task.projectId === ctx.projectId);
  const filtered = scoped.filter((task) =>
    `${task.id} ${task.title} ${task.assignee}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const testContainers = ctx.data.containers.filter(
    (item) => item.projectId === ctx.projectId && item.env === 'test',
  );
  const active = selected ? ctx.data.tasks.find((item) => item.id === selected) : undefined;
  const linked = active
    ? ctx.data.deployments.filter((item) => active.deployments.includes(item.id))
    : [];

  return (
    <DeliveryShell
      title="任务"
      subtitle="M3 规划预览：四态看板，状态由部署推进；测试自动建单，产品文档需人确认"
      showEnv={false}
      actions={
        <div className="delivery-head-actions">
          <button type="button" className="d-btn" onClick={() => setCreating(true)}>
            手工建单
          </button>
          <button type="button" className="d-btn" onClick={() => setTesting(true)}>
            测试 Agent 跑一轮
          </button>
          <button type="button" className="d-btn is-primary" onClick={() => setProductDoc(true)}>
            产品文档拆单
          </button>
        </div>
      }
    >
      <div className="delivery-stats">
        {COLUMNS.map((column) => (
          <div key={column.status} className="delivery-stat">
            <span>{column.label}</span>
            <strong className="mono">
              {scoped.filter((task) => task.status === column.status).length}
            </strong>
            <small>{column.hint}</small>
          </div>
        ))}
      </div>

      <div className="deliver-toolbar">
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索任务 / 负责人"
          aria-label="搜索任务"
        />
        <span className="deliver-muted">
          Agent 建单必带证据；同一用例 + commit 已有未关闭单时不重复建单。
        </span>
      </div>

      <div className="task-board" role="region" aria-label="任务看板">
        {COLUMNS.map((column) => {
          const tasks = filtered.filter((task) => task.status === column.status);
          return (
            <section key={column.status} className="task-col" aria-label={`${column.label}任务`}>
              <header className="task-col-head">
                <h3>{column.label}</h3>
                <span className="mono">{tasks.length}</span>
              </header>
              <div className="task-col-body">
                {tasks.map((task) => (
                  <button
                    key={task.id}
                    type="button"
                    className="task-card"
                    onClick={() => setSelected(task.id)}
                  >
                    <span className="task-card-top">
                      <PriorityBadge priority={task.priority} />
                      <span className={`delivery-chip${task.source === 'agent_test' ? ' is-info' : ''}`}>
                        {SOURCE_LABEL[task.source]}
                      </span>
                    </span>
                    <strong className="task-card-title">{task.title}</strong>
                    <span className="task-card-meta">
                      {task.assignee}
                      {task.branch ? ` · ${task.branch}` : ''}
                    </span>
                    <span className="task-card-foot">
                      <span className="mono">{task.id}</span>
                      {task.deployments.length > 0 && (
                        <span className="deliver-muted">{task.deployments.length} 次部署</span>
                      )}
                    </span>
                  </button>
                ))}
                {tasks.length === 0 && <p className="deliver-empty">这一列暂时没有任务。</p>}
              </div>
            </section>
          );
        })}
      </div>

      <TaskCreateModal
        open={creating}
        projectId={ctx.projectId}
        onClose={() => setCreating(false)}
      />
      <TestAgentModal
        open={testing}
        projectId={ctx.projectId}
        projectName={ctx.project?.name ?? '当前项目'}
        testContainers={testContainers}
        onClose={() => setTesting(false)}
      />
      <ProductDocModal
        open={productDoc}
        projectId={ctx.projectId}
        onClose={() => setProductDoc(false)}
      />
      {active && (
        <TaskDetailModal task={active} deployments={linked} onClose={() => setSelected(null)} />
      )}
    </DeliveryShell>
  );
}
