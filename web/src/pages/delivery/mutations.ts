import {
  decideWorkflowApproval,
  createWorkflowDeploy,
  createWorkflowProject,
  createWorkflowService,
  createWorkflowTask,
  failWorkflowDeploy,
  moveWorkflowTask,
  probeWorkflowDeploy,
  rollbackWorkflowDeploy,
  startWorkflowDeploy,
  startWorkflowRun,
} from '../../api/workflow';
import type { EnvName, Priority, TaskStatus } from './types';

export async function createProject(input: {
  name: string;
  repo: string;
  branch: string;
  owner: string;
}): Promise<string> {
  const project = await createWorkflowProject({
    name: input.name,
    repo: input.repo,
    branch: input.branch,
    owner: input.owner,
  });
  await createWorkflowService(project.id, { name: 'app', image: `${input.name}:local`, ports: [8000], health_path: '/health' });
  return project.id;
}

export function createTask(input: {
  projectId: string;
  title: string;
  description: string;
  priority: Priority;
  assignee?: string;
}): Promise<void> {
  return createWorkflowTask({
    title: input.title,
    description: input.description,
    priority: input.priority,
    project_id: input.projectId,
    assignee: input.assignee ?? '',
  }).then(() => undefined);
}

export function createDraftTasks(
  projectId: string,
  drafts: { title: string; description: string; priority: Priority }[],
  sourceRef: string,
): Promise<void> {
  return Promise.all(
    drafts.map((draft) =>
      createWorkflowTask({
        title: draft.title,
        description: draft.description,
        priority: draft.priority,
        project_id: projectId,
        source: 'agent_pm',
        source_ref: sourceRef,
        assignee: 'agent:pm',
      }),
    ),
  ).then(() => undefined);
}

export function moveTask(id: string, status: TaskStatus): Promise<void> {
  return moveWorkflowTask(id, status).then(() => undefined);
}

export async function createDeployment(input: {
  projectId: string;
  env: EnvName;
  commit: string;
  image: string;
}): Promise<string> {
  const run = await startWorkflowRun({
    pipeline: 'single',
    input: `deploy ${input.env} ${input.commit}`,
  });
  const deploy = await createWorkflowDeploy({
    run_id: run.id,
    project_id: input.projectId,
    env: input.env,
    commit: input.commit,
    image: input.image,
  });
  return deploy.id;
}

export function startDeployment(id: string): Promise<void> {
  return startWorkflowDeploy(id).then(() => undefined);
}

export function failDeployment(id: string, reason: string): Promise<void> {
  return failWorkflowDeploy(id, reason).then(() => undefined);
}

export function rollbackDeployment(id: string): Promise<void> {
  return rollbackWorkflowDeploy(id, '人工回滚').then(() => undefined);
}

export function probeDeployment(id: string, baseUrl: string): Promise<string> {
  return probeWorkflowDeploy(id, { base_url: baseUrl }).then((check) => check.suggestion);
}

export function decideApproval(
  id: string,
  approved: boolean,
  decidedBy: string,
): Promise<string> {
  return decideWorkflowApproval(id, { approved, decided_by: decidedBy }).then(
    (approval) => approval.state,
  );
}
