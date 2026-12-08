import type {
  WorkflowApproval,
  WorkflowDeploy,
  WorkflowDeployDraft,
  WorkflowEnv,
  WorkflowHealthCheck,
  WorkflowProject,
  WorkflowRun,
  WorkflowRunDetail,
  WorkflowService,
  WorkflowTask,
  WorkflowTaskStatus,
} from '../types';
import { getJson, sendJson, sendVoid } from './http';

const BASE = '/api/workflow';

function query(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value);
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

export function fetchWorkflowProjects(): Promise<WorkflowProject[]> {
  return getJson<WorkflowProject[]>(`${BASE}/projects`);
}

export function createWorkflowProject(body: {
  name: string;
  repo?: string;
  branch?: string;
  owner?: string;
}): Promise<WorkflowProject> {
  return sendJson<WorkflowProject>(`${BASE}/projects`, 'POST', body);
}

export function fetchWorkflowServices(projectId: string): Promise<WorkflowService[]> {
  return getJson<WorkflowService[]>(`${BASE}/projects/${encodeURIComponent(projectId)}/services`);
}

export function createWorkflowService(
  projectId: string,
  body: {
    name: string;
    image?: string;
    ports?: number[];
    depends_on?: string[];
    health_path?: string;
    env?: Record<string, string>;
  },
): Promise<WorkflowService> {
  return sendJson<WorkflowService>(
    `${BASE}/projects/${encodeURIComponent(projectId)}/services`,
    'POST',
    body,
  );
}

export function deleteWorkflowService(serviceId: string): Promise<void> {
  return sendVoid(`${BASE}/services/${encodeURIComponent(serviceId)}`, 'DELETE');
}

export function fetchWorkflowTasks(params: {
  status?: WorkflowTaskStatus;
  projectId?: string;
} = {}): Promise<WorkflowTask[]> {
  return getJson<WorkflowTask[]>(`${BASE}/tasks${query({ status: params.status, project_id: params.projectId })}`);
}

export function createWorkflowTask(body: {
  title: string;
  description?: string;
  priority?: string;
  project_id?: string;
  source?: string;
  source_ref?: string;
  assignee?: string;
}): Promise<WorkflowTask> {
  return sendJson<WorkflowTask>(`${BASE}/tasks`, 'POST', body);
}

export function moveWorkflowTask(
  taskId: string,
  status: WorkflowTaskStatus,
): Promise<WorkflowTask> {
  return sendJson<WorkflowTask>(`${BASE}/tasks/${encodeURIComponent(taskId)}`, 'PATCH', {
    status,
  });
}

export function fetchWorkflowRuns(taskId?: string): Promise<WorkflowRun[]> {
  return getJson<WorkflowRun[]>(`${BASE}/runs${query({ task_id: taskId })}`);
}

export function fetchWorkflowRun(runId: string): Promise<WorkflowRunDetail> {
  return getJson<WorkflowRunDetail>(`${BASE}/runs/${encodeURIComponent(runId)}`);
}

export function startWorkflowRun(body: {
  task_id?: string;
  pipeline: 'single' | 'team' | 'goal';
  agent_key?: string;
  input?: string;
}): Promise<WorkflowRun> {
  return sendJson<WorkflowRun>(`${BASE}/runs`, 'POST', body);
}

export function fetchWorkflowApprovals(params: {
  runId?: string;
  state?: string;
} = {}): Promise<WorkflowApproval[]> {
  return getJson<WorkflowApproval[]>(
    `${BASE}/approvals${query({ run_id: params.runId, state: params.state })}`,
  );
}

export function decideWorkflowApproval(
  approvalId: string,
  body: { approved: boolean; decided_by: string; note?: string },
): Promise<WorkflowApproval> {
  return sendJson<WorkflowApproval>(
    `${BASE}/approvals/${encodeURIComponent(approvalId)}/decision`,
    'POST',
    body,
  );
}

export function fetchWorkflowDeploys(params: {
  runId?: string;
  env?: WorkflowEnv;
} = {}): Promise<WorkflowDeploy[]> {
  return getJson<WorkflowDeploy[]>(
    `${BASE}/deploys${query({ run_id: params.runId, env: params.env })}`,
  );
}

export function createWorkflowDeploy(body: WorkflowDeployDraft): Promise<WorkflowDeploy> {
  return sendJson<WorkflowDeploy>(`${BASE}/deploys`, 'POST', body);
}

export function startWorkflowDeploy(deployId: string): Promise<WorkflowDeploy> {
  return sendJson<WorkflowDeploy>(`${BASE}/deploys/${encodeURIComponent(deployId)}/start`, 'POST');
}

export function failWorkflowDeploy(deployId: string, reason: string): Promise<WorkflowDeploy> {
  return sendJson<WorkflowDeploy>(`${BASE}/deploys/${encodeURIComponent(deployId)}/fail`, 'POST', {
    reason,
  });
}

export function rollbackWorkflowDeploy(
  deployId: string,
  reason = '',
): Promise<WorkflowDeploy> {
  return sendJson<WorkflowDeploy>(
    `${BASE}/deploys/${encodeURIComponent(deployId)}/rollback`,
    'POST',
    { reason },
  );
}

export function probeWorkflowDeploy(
  deployId: string,
  body: { base_url?: string; path?: string; timeout_s?: number } = {},
): Promise<WorkflowHealthCheck> {
  return sendJson<WorkflowHealthCheck>(
    `${BASE}/deploys/${encodeURIComponent(deployId)}/health`,
    'POST',
    body,
  );
}
