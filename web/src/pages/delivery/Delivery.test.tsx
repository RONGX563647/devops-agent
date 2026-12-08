// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  decideWorkflowApproval,
  fetchWorkflowDeploys,
  fetchWorkflowProjects,
  fetchWorkflowRuns,
  fetchWorkflowServices,
  fetchWorkflowTasks,
} from '../../api/workflow';
import type { WorkflowDeploy, WorkflowProject, WorkflowTask } from '../../types';
import { Assistant } from './Assistant';
import { Containers } from './Containers';
import { Deployments } from './Deployments';
import { Notifications } from './Notifications';
import { Projects } from './Projects';
import { Tasks } from './Tasks';
import { Team } from './Team';

vi.mock('../../api/workflow', () => ({
  decideWorkflowApproval: vi.fn(),
  createWorkflowDeploy: vi.fn(),
  createWorkflowProject: vi.fn(),
  createWorkflowService: vi.fn(),
  createWorkflowTask: vi.fn(),
  deleteWorkflowService: vi.fn(),
  fetchWorkflowDeploys: vi.fn(),
  fetchWorkflowProjects: vi.fn(),
  fetchWorkflowRuns: vi.fn(),
  fetchWorkflowServices: vi.fn(),
  fetchWorkflowTasks: vi.fn(),
  moveWorkflowTask: vi.fn(),
  probeWorkflowDeploy: vi.fn(),
  rollbackWorkflowDeploy: vi.fn(),
  startWorkflowDeploy: vi.fn(),
  startWorkflowRun: vi.fn(),
}));

const project: WorkflowProject = {
  id: 'wfp-1',
  name: 'devops-agent',
  repo: 'github.com/example/devops-agent',
  branch: 'main',
  owner: 'rongx',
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
    rollback_point: '',
    rollback_of: '',
    approval_id: '',
    reason: '',
    health_path: '/health',
    health_state: 'passing',
    health_checked_at: '2026-12-08T00:00:00Z',
    created_at: '2026-12-08T00:00:00Z',
    ended_at: '2026-12-08T00:01:00Z',
    ...overrides,
  };
}

function task(overrides: Partial<WorkflowTask> = {}): WorkflowTask {
  return {
    id: 'wft-1',
    workspace_id: '',
    project_id: 'wfp-1',
    title: '登录页在 Safari 下白屏',
    description: '复现步骤：Safari 17 打开登录页白屏。',
    status: 'todo',
    priority: 'P1',
    source: 'manual',
    source_ref: '',
    assignee: '',
    created_at: '2026-12-08T00:00:00Z',
    updated_at: '2026-12-08T00:00:00Z',
    ...overrides,
  };
}

function seed() {
  vi.mocked(fetchWorkflowProjects).mockResolvedValue([project]);
  vi.mocked(fetchWorkflowServices).mockResolvedValue([
    {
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
    },
  ]);
  vi.mocked(fetchWorkflowTasks).mockResolvedValue([task()]);
  vi.mocked(fetchWorkflowDeploys).mockResolvedValue([
    deploy(),
    deploy({ id: 'wfd-2', env: 'prod', status: 'pending', commit: 'f0e1d2c', approval_id: 'wfa-9' }),
  ]);
  vi.mocked(fetchWorkflowRuns).mockResolvedValue([
    {
      id: 'wfr-1',
      task_id: 'wft-1',
      pipeline: 'single',
      agent_key: 'dev',
      status: 'succeeded',
      input: 'ship',
      output: '',
      error: '',
      created_at: '2026-12-08T00:00:00Z',
      started_at: '2026-12-08T00:00:00Z',
      ended_at: '2026-12-08T00:01:00Z',
    },
  ]);
}

function renderPage(path: string, node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  seed();
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('交付控制台接真数据', () => {
  it('项目页读取接口，展示仓库、服务清单与实时数据标记', async () => {
    renderPage('/projects?project=wfp-1&env=test', <Projects />);
    expect(await screen.findByText('服务清单（仓库只读）')).toBeTruthy();
    expect(screen.getByText('实时数据')).toBeTruthy();
    expect(screen.getAllByText(/github.com\/example\/devops-agent/).length).toBeGreaterThan(0);
    expect(screen.queryByText('示例数据')).toBeNull();
  });

  it('部署页展示接口返回的部署单并按探活状态判定成功', async () => {
    renderPage('/deployments?project=wfp-1&env=test', <Deployments />);
    expect(await screen.findByRole('region', { name: '部署单 wfd-1' })).toBeTruthy();
    expect(screen.getByText('探活通过')).toBeTruthy();
    expect(screen.queryByText('dep-1047')).toBeNull();
  });

  it('prod 待确认部署单走审批接口而不是本地状态机', async () => {
    vi.mocked(decideWorkflowApproval).mockResolvedValue({
      id: 'wfa-9',
      run_id: 'wfr-1',
      stage_id: '',
      gate: 'prod',
      state: 'approved',
      requested_at: '2026-12-08T00:00:00Z',
      expires_at: null,
      decided_at: '2026-12-08T00:02:00Z',
      decided_by: 'console',
      note: '',
    });
    renderPage('/deployments?project=wfp-1&env=prod', <Deployments />);
    const button = await screen.findByRole('button', { name: '确认执行' });
    button.click();
    await waitFor(() =>
      expect(decideWorkflowApproval).toHaveBeenCalledWith('wfa-9', {
        approved: true,
        decided_by: 'console',
      }),
    );
  });

  it('容器页只由已成功的部署派生，日志来自部署单而非写死文本', async () => {
    renderPage('/containers?project=wfp-1&env=test', <Containers />);
    expect(await screen.findByRole('region', { name: '容器 platform' })).toBeTruthy();
    expect(screen.getAllByText('运行中').length).toBeGreaterThan(0);
    expect(screen.queryByText('不健康')).toBeNull();
  });

  it('任务页列出接口任务', async () => {
    renderPage('/tasks?project=wfp-1', <Tasks />);
    expect(await screen.findByText('登录页在 Safari 下白屏')).toBeTruthy();
    expect(screen.getByRole('region', { name: '任务看板' })).toBeTruthy();
  });

  it('编队页保留角色契约说明', () => {
    renderPage('/team', <Team />);
    expect(screen.getByRole('heading', { name: '编队' })).toBeTruthy();
    expect(screen.getByText('只传产物，不传对话')).toBeTruthy();
  });

  it('通知页保留五类规则', () => {
    renderPage('/notifications', <Notifications />);
    expect(screen.getByText('飞书通道')).toBeTruthy();
    expect(screen.getByText(/10 分钟内只发一次/)).toBeTruthy();
  });

  it('助手页基于接口上下文给出提问入口', async () => {
    renderPage('/assistant?project=wfp-1&env=prod', <Assistant />);
    expect(screen.getByRole('heading', { name: '助手' })).toBeTruthy();
    expect(screen.getByRole('link', { name: '打开对话' }).getAttribute('href')).toBe('/?tab=chat');
    expect(await screen.findByText('wfd-2')).toBeTruthy();
  });

  it('接口不可达时展示空态与错误提示，而不是示例数据', async () => {
    vi.mocked(fetchWorkflowProjects).mockRejectedValue(new Error('Failed to fetch'));
    renderPage('/projects', <Projects />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/没有可展示的项目/)).toBeTruthy();
  });
});
