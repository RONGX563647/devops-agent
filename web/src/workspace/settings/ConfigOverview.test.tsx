// @vitest-environment jsdom
/**
 * 配置总览（SPEC-0027）：一张表回答「这个值哪来的、写在哪、谁能改」。
 *
 * 断言的是**契约**而不是像素：语义化表格（有 caption / scope）、来源列、
 * 密钥脱敏、筛选与搜索真的过滤了行。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchConfigTree } from '../../api/client';
import type { ConfigTree } from '../../types';
import { ConfigOverview } from './ConfigOverview';

vi.mock('../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../api/client')>('../../api/client');
  return { ...actual, fetchConfigTree: vi.fn() };
});

const treeMock = vi.mocked(fetchConfigTree);

const TREE: ConfigTree = {
  domains: ['sandbox', 'memory'],
  by_class: { runtime: 2, secret: 1 },
  warnings: [{ kind: 'invalid_env', name: 'DEVOPS_AGENT_SANDBOX_MODE' }],
  env: [],
  rows: [
    {
      key: 'sandbox.mode',
      class: 'runtime',
      domain: 'sandbox',
      value: 'local',
      source: 'default',
      storage: 'code-default',
      hot: 'restart',
      owner: 'execution',
      writable: true,
      env: 'DEVOPS_AGENT_SANDBOX_MODE',
      secret: false,
      drifted: false,
    },
    {
      key: 'secret.DEVOPS_AGENT_API_KEY',
      class: 'secret',
      domain: 'secret',
      value: '******',
      source: 'env',
      storage: 'env',
      hot: 'restart',
      owner: 'security',
      writable: false,
      env: 'DEVOPS_AGENT_API_KEY',
      secret: true,
      drifted: false,
    },
  ],
};

function renderOverview() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ConfigOverview />
    </QueryClientProvider>,
  );
}

describe('ConfigOverview', () => {
  beforeEach(() => {
    treeMock.mockResolvedValue(TREE);
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('列出每个配置键的来源与存储', async () => {
    renderOverview();
    await waitFor(() => expect(screen.getByText('sandbox.mode')).toBeTruthy());
    expect(screen.getByText('代码默认')).toBeTruthy();
    expect(screen.getByText('代码')).toBeTruthy();
    expect(screen.getAllByText('重启').length).toBe(2);
  });

  it('表格是语义化的：有 caption 与列头 scope', async () => {
    const { container } = renderOverview();
    await waitFor(() => expect(screen.getByText('sandbox.mode')).toBeTruthy());
    expect(container.querySelector('table caption')).toBeTruthy();
    expect(container.querySelectorAll('thead th[scope="col"]').length).toBe(7);
    expect(container.querySelectorAll('tbody th[scope="row"]').length).toBe(2);
  });

  it('密钥只显示脱敏值', async () => {
    renderOverview();
    await waitFor(() => expect(screen.getByText('sandbox.mode')).toBeTruthy());
    expect(screen.getByText('******')).toBeTruthy();
    expect(screen.queryByText(/sk-/)).toBeNull();
  });

  it('按分类筛选只留该类的行', async () => {
    renderOverview();
    await waitFor(() => expect(screen.getByText('sandbox.mode')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /密钥/ }));
    await waitFor(() => expect(screen.queryByText('sandbox.mode')).toBeNull());
    expect(screen.getByText('secret.DEVOPS_AGENT_API_KEY')).toBeTruthy();
  });

  it('搜索按配置键过滤', async () => {
    renderOverview();
    await waitFor(() => expect(screen.getByText('sandbox.mode')).toBeTruthy());
    fireEvent.change(screen.getByPlaceholderText(/搜索配置键/), {
      target: { value: 'sandbox' },
    });
    await waitFor(() => expect(screen.queryByText('secret.DEVOPS_AGENT_API_KEY')).toBeNull());
    expect(screen.getByText('sandbox.mode')).toBeTruthy();
  });

  it('非法环境变量出现在告警里', async () => {
    renderOverview();
    await waitFor(() => expect(screen.getByText('sandbox.mode')).toBeTruthy());
    expect(screen.getByText(/DEVOPS_AGENT_SANDBOX_MODE/)).toBeTruthy();
  });
});
