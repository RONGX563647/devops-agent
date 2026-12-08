import { describe, expect, it } from 'vitest';
import type { WorkflowDeploy, WorkflowProject, WorkflowService, WorkflowTask } from '../../types';
import { buildDeliveryState } from './adapters';

const project: WorkflowProject = {
  id: 'wfp-1',
  name: 'devops-agent',
  repo: 'github.com/example/devops-agent',
  branch: 'main',
  owner: 'rongx',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const service: WorkflowService = {
  id: 'wfs-1',
  project_id: 'wfp-1',
  name: 'platform',
  image: 'devops-agent:local',
  ports: [8000],
  depends_on: [],
  health_path: '/health',
  env: { MODEL_BASE_URL: 'https://llm.internal/v1' },
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

function deploy(overrides: Partial<WorkflowDeploy> = {}): WorkflowDeploy {
  return {
    id: 'wfd-1',
    run_id: 'wfr-1',
    project_id: 'wfp-1',
    env: 'test',
    status: 'succeeded',
    commit: 'a1b2c3d4',
    image: 'devops-agent:a1b2c3d4',
    rollback_point: 'wfd-0',
    rollback_of: '',
    approval_id: '',
    reason: '',
    health_path: '/health',
    health_state: 'passing',
    health_checked_at: null,
    created_at: '2026-12-08T00:00:00Z',
    ended_at: '2026-12-08T00:01:00Z',
    ...overrides,
  };
}

const task: WorkflowTask = {
  id: 'wft-1',
  workspace_id: '',
  project_id: 'wfp-1',
  title: '登录页白屏',
  description: '',
  status: 'review',
  priority: 'P1',
  source: 'agent_test',
  source_ref: 'report#1',
  assignee: 'agent:test',
  created_at: '2026-12-08T00:00:00Z',
  updated_at: '2026-12-08T00:00:00Z',
};

const run = {
  id: 'wfr-1',
  task_id: 'wft-1',
  pipeline: 'single',
  agent_key: 'dev',
  status: 'succeeded' as const,
  input: '',
  output: '',
  error: '',
  created_at: '2026-12-08T00:00:00Z',
  started_at: null,
  ended_at: null,
};

describe('交付域适配层', () => {
  it('把项目与服务映射成两环境视图', () => {
    const state = buildDeliveryState(
      { projects: [project], services: [service], tasks: [], deploys: [], runs: [] },
      [],
    );
    expect(state.projects[0].environments.map((item) => item.name)).toEqual(['test', 'prod']);
    expect(state.projects[0].services[0].dependsOn).toEqual([]);
    expect(state.projects[0].environments[0].variables[0].key).toBe('MODEL_BASE_URL');
  });

  it('部署状态由接口状态与探活结论共同决定', () => {
    const state = buildDeliveryState(
      {
        projects: [project],
        services: [service],
        tasks: [],
        deploys: [
          deploy({ id: 'wfd-ok' }),
          deploy({ id: 'wfd-bad', status: 'deploying', health_state: 'failing' }),
          deploy({ id: 'wfd-prod', env: 'prod', status: 'pending', health_state: 'unknown' }),
        ],
        runs: [],
      },
      [],
    );
    const byId = new Map(state.deployments.map((item) => [item.id, item]));
    expect(byId.get('wfd-ok')?.state).toBe('succeeded');
    expect(byId.get('wfd-bad')?.state).toBe('failed');
    expect(byId.get('wfd-prod')?.state).toBe('awaiting_confirm');
  });

  it('容器只取每个项目 + 环境最新的成功或执行中部署', () => {
    const state = buildDeliveryState(
      {
        projects: [project],
        services: [service],
        tasks: [],
        deploys: [
          deploy({ id: 'wfd-old', created_at: '2026-12-07T00:00:00Z' }),
          deploy({ id: 'wfd-new', created_at: '2026-12-08T00:00:00Z', health_state: 'failing' }),
        ],
        runs: [],
      },
      [],
    );
    expect(state.containers).toHaveLength(1);
    expect(state.containers[0].state).toBe('unhealthy');
    expect(state.containers[0].healthPath).toBe('/health');
  });

  it('任务通过运行把部署单关联回来', () => {
    const state = buildDeliveryState(
      {
        projects: [project],
        services: [service],
        tasks: [task],
        deploys: [deploy()],
        runs: [run],
      },
      [],
    );
    expect(state.tasks[0].deployments).toEqual(['wfd-1']);
    expect(state.tasks[0].status).toBe('review');
    expect(state.tasks[0].createdByType).toBe('agent');
  });
});
