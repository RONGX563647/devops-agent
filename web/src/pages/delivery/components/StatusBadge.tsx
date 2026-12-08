import type { ContainerState, DeployState, Priority, TaskStatus } from '../types';

type Tone = 'ok' | 'warn' | 'danger' | 'info' | 'muted';

const DEPLOY: Record<DeployState, { label: string; tone: Tone }> = {
  queued: { label: '排队中', tone: 'muted' },
  awaiting_confirm: { label: '待确认', tone: 'warn' },
  building: { label: '构建中', tone: 'info' },
  deploying: { label: '部署中', tone: 'info' },
  verifying: { label: '探活中', tone: 'info' },
  succeeded: { label: '成功', tone: 'ok' },
  failed: { label: '失败', tone: 'danger' },
  rolling_back: { label: '回滚中', tone: 'warn' },
  rolled_back: { label: '已回滚', tone: 'warn' },
  cancelled: { label: '已取消', tone: 'muted' },
};

const CONTAINER: Record<ContainerState, { label: string; tone: Tone }> = {
  running: { label: '运行中', tone: 'ok' },
  restarting: { label: '重启中', tone: 'warn' },
  unhealthy: { label: '不健康', tone: 'danger' },
  exited: { label: '已退出', tone: 'muted' },
};

const TASK: Record<TaskStatus, { label: string; tone: Tone }> = {
  todo: { label: '待办', tone: 'muted' },
  doing: { label: '进行中', tone: 'info' },
  review: { label: '待验收', tone: 'warn' },
  done: { label: '已发布', tone: 'ok' },
  blocked: { label: '阻塞', tone: 'danger' },
};

const PRIORITY: Record<Priority, Tone> = {
  P0: 'danger',
  P1: 'warn',
  P2: 'info',
  P3: 'muted',
};

function Badge({ label, tone }: { label: string; tone: Tone }) {
  return <span className={`delivery-badge is-${tone}`}>{label}</span>;
}

export function DeployBadge({ state }: { state: DeployState }) {
  const item = DEPLOY[state];
  return <Badge label={item.label} tone={item.tone} />;
}

export function ContainerBadge({ state }: { state: ContainerState }) {
  const item = CONTAINER[state];
  return <Badge label={item.label} tone={item.tone} />;
}

export function TaskBadge({ status }: { status: TaskStatus }) {
  const item = TASK[status];
  return <Badge label={item.label} tone={item.tone} />;
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  return <Badge label={priority} tone={PRIORITY[priority]} />;
}
