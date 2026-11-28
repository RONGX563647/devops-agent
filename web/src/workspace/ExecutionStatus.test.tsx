// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SandboxStatus } from '../types';
import { ExecutionStatus } from './ExecutionStatus';

const fetchSandboxStatus = vi.fn();
const runSandboxCheck = vi.fn();
const retrySandbox = vi.fn();

vi.mock('../api/sandbox', () => ({
  fetchSandboxStatus: () => fetchSandboxStatus(),
  runSandboxCheck: () => runSandboxCheck(),
  retrySandbox: () => retrySandbox(),
}));

function status(overrides: Partial<SandboxStatus> = {}): SandboxStatus {
  return {
    requested: 'auto',
    mode: 'auto',
    effective: 'docker',
    provider: 'docker',
    isolation: 'container',
    state: 'ready',
    required: false,
    degraded: false,
    reason: '',
    code: '',
    message: '',
    hint: '',
    retryable: true,
    init_ms: 1200,
    containers: 1,
    progress: { stage: 'ready', elapsed_ms: 0 },
    workspaces: [],
    ...overrides,
  };
}

function renderStatus(): void {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const ui: ReactElement = (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ExecutionStatus />
      </MemoryRouter>
    </QueryClientProvider>
  );
  render(ui);
}

beforeEach(() => {
  fetchSandboxStatus.mockReset();
  runSandboxCheck.mockReset();
  retrySandbox.mockReset();
});

afterEach(cleanup);

describe('ExecutionStatus', () => {
  it('就绪时只显示模式与隔离级别', async () => {
    fetchSandboxStatus.mockResolvedValue(status());
    renderStatus();
    expect(await screen.findByText(/Docker · 容器隔离/)).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('降级时显示原因、原因码与重试入口', async () => {
    fetchSandboxStatus.mockResolvedValue(
      status({
        effective: 'local',
        isolation: 'none',
        state: 'degraded',
        degraded: true,
        code: 'docker_unavailable',
        message: 'Docker daemon 未启动',
        hint: '启动 Docker Desktop 后重试',
      }),
    );
    renderStatus();
    expect(await screen.findByText('已回退到本机执行（无隔离）')).toBeTruthy();
    expect(screen.getByText(/Docker daemon 未启动/)).toBeTruthy();
    expect(screen.getAllByText(/docker_unavailable/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByText('重试连接'));
    await waitFor(() => expect(retrySandbox).toHaveBeenCalled());
  });

  it('本次继续可以收起降级横幅', async () => {
    fetchSandboxStatus.mockResolvedValue(
      status({ effective: 'local', isolation: 'none', state: 'degraded', degraded: true }),
    );
    renderStatus();
    fireEvent.click(await screen.findByText('本次继续'));
    await waitFor(() =>
      expect(screen.queryByText('已回退到本机执行（无隔离）')).toBeNull(),
    );
  });

  it('失败时用 alert 阻断并展示原因码', async () => {
    fetchSandboxStatus.mockResolvedValue(
      status({
        effective: 'local',
        isolation: 'none',
        state: 'failed',
        degraded: true,
        code: 'sandbox_image_build_failed',
        message: '镜像构建失败',
      }),
    );
    renderStatus();
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText('执行环境不可用，已阻止发送')).toBeTruthy();
    expect(screen.getAllByText(/sandbox_image_build_failed/).length).toBeGreaterThan(0);
  });

  it('诊断面板列出检查项与可复制的修复命令', async () => {
    fetchSandboxStatus.mockResolvedValue(
      status({ effective: 'local', isolation: 'none', state: 'degraded', degraded: true }),
    );
    runSandboxCheck.mockResolvedValue({
      checked_at: '2026-11-29T10:00:00+08:00',
      checks: [
        { id: 'docker_cli', label: 'Docker CLI', status: 'pass' },
        {
          id: 'docker_image',
          label: '基础镜像',
          status: 'fail',
          detail: '本地不存在',
          fix: 'docker pull python:3.11-slim',
        },
      ],
    });
    renderStatus();
    fireEvent.click(await screen.findByText('查看诊断'));
    expect(await screen.findByText(/docker pull python:3\.11-slim/)).toBeTruthy();
    expect(screen.getByText('Docker CLI')).toBeTruthy();
    expect(screen.getByLabelText(/复制命令/)).toBeTruthy();
  });
});
