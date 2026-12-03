// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { Assistant } from './Assistant';
import { Containers } from './Containers';
import { Deployments } from './Deployments';
import { Notifications } from './Notifications';
import { Projects } from './Projects';
import { resetDeliveryDemo } from './demoStore';
import { Tasks } from './Tasks';
import { Team } from './Team';

function renderPage(path: string, node: ReactNode) {
  return render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>);
}

beforeEach(() => {
  resetDeliveryDemo();
});
afterEach(() => {
  cleanup();
});

describe('交付控制台', () => {
  it('项目页列出仓库、服务清单与环境，并标注示例数据', () => {
    renderPage('/projects?project=proj-platform&env=test', <Projects />);
    expect(screen.getByRole('heading', { name: '项目' })).toBeTruthy();
    expect(screen.getByText('示例数据')).toBeTruthy();
    expect(screen.getByText('服务清单（仓库只读）')).toBeTruthy();
    expect(screen.getAllByText('平台覆盖').length).toBeGreaterThan(0);
  });

  it('部署页默认选中最新记录，右侧可切换详情并查看配置快照', () => {
    renderPage('/deployments?project=proj-platform&env=test', <Deployments />);
    expect(screen.getByRole('heading', { name: '部署' })).toBeTruthy();
    expect(screen.getByText('部署记录')).toBeTruthy();
    expect(screen.getByRole('region', { name: '部署单 dep-1047' })).toBeTruthy();
    expect(screen.getByText('sha256:snap-9f31')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: '配置快照' }));
    expect(screen.getByText('MODEL_BASE_URL')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /4e5d6f7/ }));
    expect(screen.getByRole('region', { name: '部署单 dep-1045' })).toBeTruthy();
  });

  it('容器页为服务列表 + 详情，日志与环境变量可切换', () => {
    renderPage('/containers?project=proj-order&env=test', <Containers />);
    expect(screen.getByRole('heading', { name: '容器' })).toBeTruthy();
    expect(screen.getByText('worker')).toBeTruthy();
    expect(screen.getByText('不健康')).toBeTruthy();
    expect(screen.getByRole('region', { name: '容器 api' })).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: '日志' }));
    expect(screen.getByText('下载日志')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: '环境变量' }));
    expect(screen.getByText('REDIS_URL')).toBeTruthy();
  });

  it('任务页四列看板与两条建单流水线入口', () => {
    renderPage('/tasks?project=proj-platform', <Tasks />);
    expect(screen.getByRole('heading', { name: '任务' })).toBeTruthy();
    expect(screen.getByText('登录页在 Safari 下白屏')).toBeTruthy();
    expect(screen.getByRole('region', { name: '任务看板' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '测试 Agent 跑一轮' }));
    expect(screen.getByText('测试 Agent · 跑一轮')).toBeTruthy();
  });

  it('编队页列出五角色与交接契约', () => {
    renderPage('/team', <Team />);
    expect(screen.getByRole('heading', { name: '编队' })).toBeTruthy();
    expect(screen.getAllByText('产品 Agent').length).toBeGreaterThan(0);
    expect(screen.getByText('只传产物，不传对话')).toBeTruthy();
  });

  it('通知页列出飞书通道与五类规则', () => {
    renderPage('/notifications', <Notifications />);
    expect(screen.getByRole('heading', { name: '通知' })).toBeTruthy();
    expect(screen.getByText('飞书通道')).toBeTruthy();
    expect(screen.getAllByText('每日汇总').length).toBeGreaterThan(0);
    expect(screen.getByText(/10 分钟内只发一次/)).toBeTruthy();
  });

  it('助手页展示上下文能力并给出对话入口', () => {
    renderPage('/assistant?project=proj-platform&env=prod', <Assistant />);
    expect(screen.getByRole('heading', { name: '助手' })).toBeTruthy();
    expect(screen.getByRole('link', { name: '打开对话' }).getAttribute('href')).toBe('/?tab=chat');
    expect(screen.getAllByText('执行动作').length).toBeGreaterThan(0);
    expect(screen.getByText('待确认 prod 单')).toBeTruthy();
  });
});
