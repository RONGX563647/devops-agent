/** 交付控制台的本地演示 store：让项目 / 部署 / 容器 / 任务的流程能真的点起来。
 *
 * 后端接口尚未实现；动作只改内存中的示例数据，并统一弹「演示」提示。
 * 接入 `/api/delivery/*` 时，把这里替换成 query + mutation 即可。
 */
import { useSyncExternalStore } from 'react';
import { toast } from '../../components/Toast';
import { initialState } from './demoData';
import type {
  DeliveryState,
  DeployState,
  Deployment,
  EnvName,
  Environment,
  Priority,
  Project,
  Task,
  TaskDraft,
  TaskStatus,
  TriggerKind,
} from './types';

let state: DeliveryState = initialState;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

function set(next: DeliveryState) {
  state = next;
  emit();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useDeliveryData(): DeliveryState {
  return useSyncExternalStore(subscribe, () => state);
}

export function resetDeliveryDemo() {
  state = initialState;
  emit();
}

/** 给测试与非 React 调用点读当前快照。 */
export function getDeliveryState(): DeliveryState {
  return state;
}

function projectOf(id: string): Project | undefined {
  return state.projects.find((item) => item.id === id);
}

function environmentOf(project: Project, env: EnvName): Environment {
  return project.environments.find((item) => item.name === env) ?? project.environments[0];
}

function nextId(prefix: string, existing: { id: string }[]): string {
  const max = existing.reduce((best, item) => {
    const value = Number(item.id.replace(/\D/g, ''));
    return Number.isFinite(value) ? Math.max(best, value) : best;
  }, 0);
  return max > 0 ? `${prefix}-${max + 1}` : `${prefix}-${Date.now()}`;
}

function updateDeployment(id: string, patch: Partial<Deployment>) {
  set({
    ...state,
    deployments: state.deployments.map((item) =>
      item.id === id ? { ...item, ...patch } : item,
    ),
  });
}

function updateTask(id: string, patch: Partial<Task>) {
  set({ ...state, tasks: state.tasks.map((item) => (item.id === id ? { ...item, ...patch } : item)) });
}

const demoLog = (version: string) =>
  `[build] pulled source ${version}
[build] docker build -t demo:${version} .
[build] Successfully tagged demo:${version}
[deploy] stopping old container
[deploy] starting new container
[verify] waiting for health check
[verify] attempt 1: 200 OK`;

/** 按状态机推进：building → deploying → verifying → 成功 / 失败 / 回滚。 */
function runMachine(id: string, env: EnvName, failMode: boolean) {
  updateDeployment(id, { state: 'building', startedAt: new Date().toISOString() });
  globalThis.setTimeout(() => updateDeployment(id, { state: 'deploying' }), 900);
  globalThis.setTimeout(() => updateDeployment(id, { state: 'verifying' }), 1700);
  globalThis.setTimeout(() => {
    if (failMode) {
      updateDeployment(id, {
        state: 'failed',
        finishedAt: new Date().toISOString(),
        durationSec: 41,
        verify: { ok: false, attempts: 3, statusCode: 503, note: '探活连续 3 次 503' },
      });
      toast('演示：部署失败，构建日志已保留', 'error');
      return;
    }
    const deployment = state.deployments.find((item) => item.id === id);
    updateDeployment(id, {
      state: 'succeeded',
      finishedAt: new Date().toISOString(),
      durationSec: 86,
      interruptSec: 13,
      digest: `sha256:demo-${id}`,
      buildLog: demoLog(deployment?.version ?? id),
      verify: { ok: true, attempts: 1, statusCode: 200, note: '/health 200 · 42ms' },
    });
    if (deployment) {
      const project = projectOf(deployment.projectId);
      if (project) {
        const startedAt = new Date().toISOString();
        const services = project.services.map((service) => ({
          id: `ct-${project.id}-${env}-${service.name}`,
          projectId: project.id,
          projectName: project.name,
          env,
          service: service.name,
          state: 'running' as const,
          image: `${project.name}:${deployment.commit}`,
          sha: deployment.commit,
          startedAt,
          restarts: 0,
          cpu: '1.2%',
          memory: '128 MB',
          ports: service.ports,
          healthPath: service.healthPath,
          healthNote: '200 · 42ms',
        }));
        set({
          ...state,
          containers: [
            ...state.containers.filter(
              (item) => !(item.projectId === project.id && item.env === env),
            ),
            ...services,
          ],
        });
      }
      const nextStatus: TaskStatus = env === 'test' ? 'review' : 'done';
      set({
        ...state,
        tasks: state.tasks.map((task) =>
          deployment.tasks.includes(task.id) && task.status !== 'done'
            ? { ...task, status: nextStatus }
            : task,
        ),
      });
    }
    toast(env === 'prod' ? '演示：生产部署成功，任务已推进到已发布' : '演示：test 部署成功');
  }, 2600);
}

export function createProject(input: {
  name: string;
  repo: string;
  branch: string;
  owner: string;
  testDomain: string;
  prodDomain: string;
}) {
  const id = `proj-${Date.now()}`;
  const services = [
    {
      name: 'app',
      image: `${input.name}:local`,
      ports: [8000],
      dependsOn: [],
      healthPath: '/health',
    },
  ];
  const variables = [{ key: 'APP_ENV', value: input.name, source: 'platform' as const }];
  const project: Project = {
    id,
    name: input.name,
    repo: input.repo,
    branch: input.branch,
    owner: input.owner,
    services,
    environments: [
      { name: 'test', domain: input.testDomain, runtime: 'docker-compose', variables },
      { name: 'prod', domain: input.prodDomain, runtime: 'docker-compose', variables },
    ],
  };
  set({ ...state, projects: [...state.projects, project] });
  toast(`演示：已接入项目 ${input.name}`);
  return project;
}

export function createDeployment(input: {
  projectId: string;
  env: EnvName;
  version: string;
  commit: string;
  trigger: TriggerKind;
  tasks: string[];
}) {
  const project = projectOf(input.projectId);
  if (!project) return null;
  const env = environmentOf(project, input.env);
  const id = nextId('dep', state.deployments);
  const prod = input.env === 'prod';
  const deployment: Deployment = {
    id,
    projectId: project.id,
    projectName: project.name,
    env: input.env,
    state: prod ? 'awaiting_confirm' : 'queued',
    trigger: input.trigger,
    version: input.version,
    commit: input.commit,
    tag: input.trigger === 'tag' ? input.version : undefined,
    message: prod ? '生产部署单：等待人工确认' : '手动发起的部署',
    operator: 'demo',
    createdAt: new Date().toISOString(),
    image: `${project.name}:${input.commit}`,
    digest: '—',
    buildLog: demoLog(input.version),
    verify: { ok: false, attempts: 0, note: prod ? '等待人工确认' : '排队中' },
    snapshot: {
      repoServices: project.services.map((item) => item.name),
      overrides: env.variables
        .filter((item) => item.source === 'platform')
        .map((item) => ({ key: item.key, value: item.value, repoValue: item.repoValue ?? '' })),
      hash: `sha256:snap-${id}`,
    },
    tasks: input.tasks,
  };
  set({ ...state, deployments: [deployment, ...state.deployments] });
  if (input.trigger === 'feature') {
    // feature 分支只做构建校验，不部署、不推进任务。
    toast('演示：feature 分支只构建校验，不部署');
    globalThis.setTimeout(() => {
      updateDeployment(id, {
        state: 'succeeded',
        finishedAt: new Date().toISOString(),
        durationSec: 34,
        verify: { ok: true, attempts: 0, note: '只构建校验，未部署；无容器变更' },
      });
    }, 700);
  } else if (!prod) {
    toast('演示：部署单已创建，开始构建');
    globalThis.setTimeout(() => runMachine(id, input.env, input.version.includes('fail')), 200);
  } else {
    toast('演示：生产部署单已创建，15 分钟内确认有效');
  }
  return deployment;
}

export function confirmDeployment(id: string) {
  const deployment = state.deployments.find((item) => item.id === id);
  if (!deployment || deployment.state !== 'awaiting_confirm') return;
  toast('演示：已确认，开始构建');
  runMachine(id, deployment.env, false);
}

export function cancelDeployment(id: string) {
  const deployment = state.deployments.find((item) => item.id === id);
  if (!deployment) return;
  updateDeployment(id, { state: 'cancelled', finishedAt: new Date().toISOString() });
  toast('演示：部署单已取消');
}

export function rollbackDeployment(id: string) {
  const deployment = state.deployments.find((item) => item.id === id);
  if (!deployment) return;
  updateDeployment(id, { state: 'rolling_back' });
  globalThis.setTimeout(() => {
    updateDeployment(id, {
      state: 'rolled_back',
      finishedAt: new Date().toISOString(),
      verify: { ok: false, attempts: 1, note: '人工回滚，已恢复到上一成功版本' },
    });
    const fallback: TaskStatus = deployment.env === 'prod' ? 'review' : 'doing';
    set({
      ...state,
      tasks: state.tasks.map((task) =>
        deployment.tasks.includes(task.id) && task.status !== 'todo'
          ? { ...task, status: fallback }
          : task,
      ),
    });
    toast('演示：已回滚到上一成功版本，配置快照一并恢复');
  }, 900);
}

export function restartContainer(id: string) {
  const container = state.containers.find((item) => item.id === id);
  if (!container) return;
  set({
    ...state,
    containers: state.containers.map((item) =>
      item.id === id ? { ...item, state: 'restarting' } : item,
    ),
  });
  globalThis.setTimeout(() => {
    set({
      ...state,
      containers: state.containers.map((item) =>
        item.id === id
          ? {
              ...item,
              state: 'running',
              restarts: item.restarts + 1,
              startedAt: new Date().toISOString(),
              healthNote: '200 · 39ms',
            }
          : item,
      ),
    });
    toast('演示：容器已重启，操作已记入日志');
  }, 800);
}

export function deleteContainer(id: string) {
  set({ ...state, containers: state.containers.filter((item) => item.id !== id) });
  toast('演示：容器已删除（仅显式操作）');
}

export function createTask(input: {
  projectId: string;
  title: string;
  description: string;
  priority: Priority;
  assignee?: string;
}) {
  const task: Task = {
    id: nextId('t', state.tasks),
    projectId: input.projectId,
    title: input.title,
    description: input.description,
    status: 'todo',
    priority: input.priority,
    assignee: input.assignee || '未指派',
    assigneeType: 'human',
    createdByType: 'human',
    createdById: 'demo',
    source: 'manual',
    deployments: [],
    createdAt: new Date().toISOString(),
  };
  set({ ...state, tasks: [task, ...state.tasks] });
  toast('演示：任务已创建');
  return task;
}

export function moveTask(id: string, status: TaskStatus) {
  updateTask(id, { status });
  toast(`演示：任务已移到 ${status}`);
}

/** 测试 Agent：环境不可用时不建单；同一用例 + commit 已有未关闭单时只追加证据。 */
export function runTestAgent(projectId: string) {
  const project = projectOf(projectId);
  if (!project) return 0;
  const envContainers = state.containers.filter(
    (item) => item.projectId === projectId && item.env === 'test',
  );
  if (envContainers.some((item) => item.state === 'unhealthy' || item.state === 'exited')) {
    toast('演示：test 环境不可用，本轮不建单（避免环境问题变成假单）', 'error');
    return 0;
  }
  const cases = [
    {
      title: '移动端订单详情页错位',
      description: '复现步骤：390px 视口打开订单详情，表头与金额列重叠。期望单列堆叠，实际横向溢出。',
    },
    {
      title: '健康检查页刷新后 404',
      description: '复现步骤：在 /health 页面直接刷新，Caddy 返回 404。期望保持 200，实际未命中 SPA fallback。',
    },
  ];
  let created = 0;
  const next = [...state.tasks];
  for (const item of cases) {
    const open = next.find((task) => task.title === item.title && task.status !== 'done');
    if (open) {
      next[next.indexOf(open)] = {
        ...open,
        evidence: `${open.evidence ?? ''}\n追加复现：${new Date().toLocaleString('zh-CN')} · 同一 commit`,
      };
      continue;
    }
    next.unshift({
      id: nextId('t', next),
      projectId,
      title: item.title,
      description: item.description,
      status: 'todo',
      priority: 'P1',
      assignee: '测试 Agent',
      assigneeType: 'agent',
      createdByType: 'agent',
      createdById: 'agent:test',
      source: 'agent_test',
      sourceRef: `test-report-${new Date().toISOString().slice(0, 10)}#case-${created + 1}`,
      branch: `test/${project.name}`,
      commit: 'demo',
      deployments: [],
      evidence: '响应码 200；日志片段已附在测试报告；环境判定通过',
      createdAt: new Date().toISOString(),
    });
    created += 1;
  }
  set({ ...state, tasks: next });
  toast(
    created > 0 ? `演示：测试 Agent 生成 ${created} 张待办单` : '演示：同类失败已存在，已追加复现记录',
  );
  return created;
}

export function confirmProductDrafts(
  projectId: string,
  drafts: TaskDraft[],
  sourceRef: string,
) {
  if (drafts.length === 0) return;
  const next = [...state.tasks];
  for (const draft of drafts) {
    next.unshift({
      id: nextId('t', next),
      projectId,
      title: draft.title,
      description: draft.description,
      status: 'todo',
      priority: draft.priority,
      assignee: '未指派',
      assigneeType: 'human',
      createdByType: 'agent',
      createdById: 'agent:pm',
      source: 'agent_pm',
      sourceRef,
      deployments: [],
      createdAt: new Date().toISOString(),
    });
  }
  set({ ...state, tasks: next });
  toast(`演示：已批量建单 ${drafts.length} 张（created_by=agent:pm）`);
}

export const DEPLOY_STATE_ORDER: DeployState[] = [
  'queued',
  'awaiting_confirm',
  'building',
  'deploying',
  'verifying',
  'succeeded',
];
