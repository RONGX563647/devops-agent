import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  confirmDeployment,
  confirmProductDrafts,
  createDeployment,
  createTask,
  getDeliveryState,
  restartContainer,
  resetDeliveryDemo,
  runTestAgent,
} from './demoStore';

beforeEach(() => {
  vi.useFakeTimers();
  resetDeliveryDemo();
});
afterEach(() => {
  vi.useRealTimers();
});

describe('部署状态机', () => {
  it('prod 部署先进入待确认，确认后推进到成功', () => {
    const deployment = createDeployment({
      projectId: 'proj-platform',
      env: 'prod',
      version: 'v1.0.0',
      commit: 'abc1234',
      trigger: 'tag',
      tasks: [],
    });
    expect(deployment?.state).toBe('awaiting_confirm');

    confirmDeployment(deployment!.id);
    vi.advanceTimersByTime(3000);
    expect(getDeliveryState().deployments.find((item) => item.id === deployment!.id)?.state).toBe(
      'succeeded',
    );
  });

  it('test 部署成功把关联任务推进到待验收', () => {
    const deployment = createDeployment({
      projectId: 'proj-platform',
      env: 'test',
      version: 'abc1234',
      commit: 'abc1234',
      trigger: 'main',
      tasks: ['t-30'],
    });
    expect(deployment).toBeTruthy();

    vi.advanceTimersByTime(3200);
    expect(getDeliveryState().tasks.find((item) => item.id === 't-30')?.status).toBe('review');
  });

  it('feature 分支只构建校验，不推进任务', () => {
    createDeployment({
      projectId: 'proj-platform',
      env: 'test',
      version: 'feature-x',
      commit: 'abc1234',
      trigger: 'feature',
      tasks: ['t-30'],
    });
    vi.advanceTimersByTime(1200);
    const [latest] = getDeliveryState().deployments;
    expect(latest.state).toBe('succeeded');
    expect(latest.verify.note).toContain('未部署');
    expect(getDeliveryState().tasks.find((item) => item.id === 't-30')?.status).toBe('doing');
  });
});

describe('测试 Agent 建单', () => {
  it('环境可用时生成待办单，重复跑一轮只追加复现记录', () => {
    const before = getDeliveryState().tasks.length;
    expect(runTestAgent('proj-platform')).toBe(2);
    expect(getDeliveryState().tasks.length).toBe(before + 2);
    expect(runTestAgent('proj-platform')).toBe(0);
    expect(getDeliveryState().tasks.length).toBe(before + 2);
  });

  it('test 环境不健康时不建单', () => {
    const before = getDeliveryState().tasks.length;
    expect(runTestAgent('proj-order')).toBe(0);
    expect(getDeliveryState().tasks.length).toBe(before);
  });
});

describe('容器与任务动作', () => {
  it('重启容器先进入重启中再回到运行中并累加重启次数', () => {
    const target = getDeliveryState().containers[0];
    restartContainer(target.id);
    expect(getDeliveryState().containers.find((item) => item.id === target.id)?.state).toBe(
      'restarting',
    );
    vi.advanceTimersByTime(900);
    const after = getDeliveryState().containers.find((item) => item.id === target.id);
    expect(after?.state).toBe('running');
    expect(after?.restarts).toBe(target.restarts + 1);
  });

  it('手工建单进入待办', () => {
    const task = createTask({
      projectId: 'proj-platform',
      title: '验证回滚',
      description: '手动回滚一次',
      priority: 'P2',
    });
    expect(task.status).toBe('todo');
    expect(getDeliveryState().tasks[0].id).toBe(task.id);
  });

  it('产品文档确认后以 agent:pm 身份批量建单', () => {
    confirmProductDrafts(
      'proj-platform',
      [
        {
          title: '登录页在 Safari 下白屏',
          description: '验收标准：可正常渲染',
          priority: 'P1',
        },
      ],
      'feishu-doc:demo',
    );
    const created = getDeliveryState().tasks[0];
    expect(created.createdById).toBe('agent:pm');
    expect(created.source).toBe('agent_pm');
    expect(created.sourceRef).toBe('feishu-doc:demo');
  });
});
