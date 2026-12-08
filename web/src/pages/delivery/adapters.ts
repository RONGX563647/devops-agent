import type {
  WorkflowDeploy,
  WorkflowProject,
  WorkflowRun,
  WorkflowService,
  WorkflowTask,
} from '../../types';
import type {
  Container,
  ContainerState,
  DeliveryState,
  DeployState,
  Deployment,
  EnvName,
  Priority,
  Project,
  Service,
  Task,
  TaskSource,
  TaskStatus,
} from './types';

const ENVS: EnvName[] = ['test', 'prod'];

function envOf(value: WorkflowDeploy['env']): EnvName {
  return value === 'prod' ? 'prod' : 'test';
}

function deployState(deploy: WorkflowDeploy): DeployState {
  switch (deploy.status) {
    case 'pending':
      return deploy.env === 'prod' ? 'awaiting_confirm' : 'queued';
    case 'approved':
      return 'queued';
    case 'deploying':
      return deploy.health_state === 'failing' ? 'failed' : 'deploying';
    case 'succeeded':
      return 'succeeded';
    case 'failed':
      return 'failed';
    case 'rolled_back':
      return 'rolled_back';
    default:
      return 'queued';
  }
}

function toService(service: WorkflowService): Service {
  return {
    name: service.name,
    image: service.image,
    ports: service.ports,
    dependsOn: service.depends_on,
    healthPath: service.health_path,
  };
}

function toProject(record: WorkflowProject, services: WorkflowService[]): Project {
  const mapped = services.map(toService);
  const variables = services.flatMap((service) =>
    Object.entries(service.env).map(([key, value]) => ({
      key,
      value,
      source: 'platform' as const,
    })),
  );
  return {
    id: record.id,
    name: record.name,
    repo: record.repo,
    branch: record.branch,
    owner: record.owner || '未指派',
    services: mapped,
    environments: ENVS.map((name) => ({
      name,
      domain: '',
      runtime: 'docker-compose' as const,
      variables,
    })),
  };
}

function shortCommit(commit: string): string {
  return commit.trim().slice(0, 7) || 'unknown';
}

function statusNote(deploy: WorkflowDeploy): string {
  if (deploy.health_state === 'passing') return '探活通过';
  if (deploy.health_state === 'failing') return '探活失败，等待运维介入';
  if (deploy.health_state === 'skipped') return '探活跳过：未配置探活基址';
  if (deploy.status === 'failed') return deploy.reason || '部署失败';
  if (deploy.status === 'rolled_back') return '已回滚';
  if (deploy.status === 'pending') return '等待人工确认';
  if (deploy.status === 'approved') return '已批准，等待执行';
  return '执行中';
}

function buildLog(deploy: WorkflowDeploy): string {
  return [
    `[deploy] id=${deploy.id} env=${deploy.env}`,
    `[deploy] commit=${deploy.commit} image=${deploy.image}`,
    deploy.reason ? `[deploy] reason=${deploy.reason}` : '',
    `[health] state=${deploy.health_state} path=${deploy.health_path}`,
    deploy.health_checked_at ? `[health] checked_at=${deploy.health_checked_at}` : '',
  ]
    .filter(Boolean)
    .join('\n');
}

function toDeployment(
  deploy: WorkflowDeploy,
  projectName: string,
  tasks: string[],
): Deployment {
  return {
    id: deploy.id,
    projectId: deploy.project_id,
    projectName,
    env: envOf(deploy.env),
    state: deployState(deploy),
    trigger: 'manual',
    version: shortCommit(deploy.commit),
    commit: deploy.commit,
    message: deploy.reason || statusNote(deploy),
    operator: 'platform',
    createdAt: deploy.created_at,
    finishedAt: deploy.ended_at ?? undefined,
    image: deploy.image,
    digest: '—',
    buildLog: buildLog(deploy),
    verify: {
      ok: deploy.health_state === 'passing',
      attempts: 0,
      note: statusNote(deploy),
    },
    snapshot: { repoServices: [], overrides: [], hash: deploy.rollback_point || '—' },
    tasks,
    rollbackOf: deploy.rollback_of || undefined,
    rollbackPoint: deploy.rollback_point || undefined,
    approvalId: deploy.approval_id || undefined,
    runId: deploy.run_id,
  };
}

const TASK_STATUS: Record<WorkflowTask['status'], TaskStatus> = {
  todo: 'todo',
  doing: 'doing',
  review: 'review',
  done: 'done',
  blocked: 'blocked',
};

const PRIORITIES: Priority[] = ['P0', 'P1', 'P2', 'P3'];

const TASK_SOURCE: Record<string, TaskSource> = {
  manual: 'manual',
  agent_test: 'agent_test',
  agent_pm: 'agent_pm',
  import: 'import',
};

function toTask(record: WorkflowTask, deploys: string[]): Task {
  const source = TASK_SOURCE[record.source] ?? 'manual';
  const agent = record.assignee.startsWith('agent');
  return {
    id: record.id,
    projectId: record.project_id,
    title: record.title,
    description: record.description,
    status: TASK_STATUS[record.status] ?? 'todo',
    priority: PRIORITIES.includes(record.priority as Priority)
      ? (record.priority as Priority)
      : 'P2',
    assignee: record.assignee || '未指派',
    assigneeType: agent ? 'agent' : 'human',
    createdByType: source === 'manual' || source === 'import' ? 'human' : 'agent',
    createdById: source === 'manual' ? 'human' : source,
    source,
    sourceRef: record.source_ref || undefined,
    deployments: deploys,
    createdAt: record.created_at,
  };
}

function containerState(deploy: WorkflowDeploy): ContainerState {
  if (deploy.health_state === 'failing') return 'unhealthy';
  if (deploy.status === 'failed' || deploy.status === 'rolled_back') return 'exited';
  if (deploy.status === 'deploying') return 'restarting';
  return 'running';
}

function toContainer(
  deploy: WorkflowDeploy,
  project: Project | undefined,
  service: Service,
): Container {
  const state = containerState(deploy);
  return {
    id: `${deploy.id}-${service.name}`,
    projectId: deploy.project_id,
    projectName: project?.name ?? deploy.project_id,
    env: envOf(deploy.env),
    service: service.name,
    state,
    image: service.image || deploy.image,
    sha: shortCommit(deploy.commit),
    startedAt: deploy.created_at,
    restarts: 0,
    cpu: '—',
    memory: '—',
    ports: service.ports,
    healthPath: service.healthPath || deploy.health_path,
    healthNote: statusNote(deploy),
    logs: buildLog(deploy),
  };
}

function containersOf(deploys: WorkflowDeploy[], projects: Project[]): Container[] {
  const active = new Map<string, WorkflowDeploy>();
  for (const deploy of deploys) {
    if (deploy.status !== 'succeeded' && deploy.status !== 'deploying') continue;
    const key = `${deploy.project_id}:${deploy.env}`;
    const current = active.get(key);
    if (!current || current.created_at < deploy.created_at) active.set(key, deploy);
  }
  return [...active.values()].flatMap((deploy) => {
    const project = projects.find((item) => item.id === deploy.project_id);
    return (project?.services ?? []).map((service) => toContainer(deploy, project, service));
  });
}

export interface DeliverySource {
  projects: WorkflowProject[];
  services: WorkflowService[];
  tasks: WorkflowTask[];
  deploys: WorkflowDeploy[];
  runs: WorkflowRun[];
}

export function buildDeliveryState(source: DeliverySource, roles: DeliveryState['roles']): DeliveryState {
  const projects = source.projects.map((record) =>
    toProject(
      record,
      source.services.filter((service) => service.project_id === record.id),
    ),
  );
  const deploys = source.deploys.filter((deploy) => deploy.project_id);
  const deployments = deploys.map((deploy) => {
    const linked = source.runs
      .filter((run) => run.id === deploy.run_id && run.task_id)
      .map((run) => run.task_id);
    const project = projects.find((item) => item.id === deploy.project_id);
    return toDeployment(deploy, project?.name ?? deploy.project_id, linked);
  });
  const tasks = source.tasks.map((record) =>
    toTask(
      record,
      deploys
        .filter((deploy) => source.runs.some(
          (run) => run.id === deploy.run_id && run.task_id === record.id,
        ))
        .map((deploy) => deploy.id),
    ),
  );
  return {
    projects,
    deployments,
    containers: containersOf(deploys, projects),
    tasks,
    roles,
  };
}
