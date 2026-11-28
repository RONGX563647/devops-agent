// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  fetchCapabilities,
  fetchEffectiveCapabilities,
  setCapabilityBinding,
} from '../../api/capabilities';
import type { CapabilityItem } from '../../types/capability';
import { SessionCapabilityMenu } from './SessionCapabilityMenu';

vi.mock('../../api/capabilities', () => ({
  fetchCapabilities: vi.fn(),
  fetchEffectiveCapabilities: vi.fn(),
  setCapabilityBinding: vi.fn(),
}));

const listMock = vi.mocked(fetchCapabilities);
const effectiveMock = vi.mocked(fetchEffectiveCapabilities);
const bindingMock = vi.mocked(setCapabilityBinding);

function item(over: Partial<CapabilityItem> = {}): CapabilityItem {
  return {
    id: 'cap_1',
    kind: 'mcp',
    name: 'github-mcp',
    description: '',
    transport: 'stdio',
    placement: 'local',
    enabled: true,
    health: 'ready',
    last_error: '',
    last_probe_at: null,
    created_at: '2026-11-29T10:00:00',
    updated_at: '2026-11-29T10:00:00',
    tool_count: 1,
    write_tool_count: 0,
    tools: [],
    bindings: [],
    spec: {},
    effective: true,
    ...over,
  };
}

const ON = item();
const SESSION_OFF = item({
  id: 'cap_2',
  name: 'filesystem',
  bindings: [{ scope: 'session', scope_id: 's-1', enabled: false, updated_at: 'now' }],
});
/** 全局关闭：不在浮层里出现。 */
const GLOBAL_OFF = item({ id: 'cap_3', name: 'sentry', enabled: false, effective: false });
const SKILL = item({
  id: 'cap_4',
  kind: 'skill',
  name: 'code-review',
  transport: null,
  placement: 'opensandbox',
});

function renderMenu() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SessionCapabilityMenu session="s-1" profile="readonly" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function open() {
  fireEvent.click(screen.getByRole('button', { name: '能力' }));
  // 列表与 effective 都是异步的：等到开关出现才算面板就绪。
  await waitFor(() =>
    expect(screen.getByRole('switch', { name: '本会话启用 github-mcp' })).toBeTruthy(),
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockImplementation((kind) =>
    Promise.resolve({ items: kind === 'skill' ? [SKILL] : [ON, SESSION_OFF, GLOBAL_OFF] }),
  );
  effectiveMock.mockResolvedValue({
    tools: [
      { name: 'mcp__github__search', description: '搜索', read_only: true, source: 'cap_1' },
    ],
    skills: [{ id: 'cap_4', name: 'code-review', placement: 'opensandbox' }],
    hidden: [],
  });
  bindingMock.mockResolvedValue(ON);
});

afterEach(() => {
  cleanup();
});

describe('SessionCapabilityMenu', () => {
  it('展开后才请求，并固定提示「下一轮生效」', async () => {
    renderMenu();
    expect(listMock).not.toHaveBeenCalled();
    await open();
    expect(screen.getByText(/下一轮生效/)).toBeTruthy();
    expect(effectiveMock).toHaveBeenCalledWith('s-1', 'readonly');
  });

  it('列出生效工具与技能，只保留可覆盖项', async () => {
    renderMenu();
    await open();
    expect(screen.getByText('mcp__github__search')).toBeTruthy();
    expect(screen.getAllByText('code-review').length).toBeGreaterThan(0);
    expect(screen.queryByText('sentry')).toBeNull();
    expect(screen.getByText('github-mcp')).toBeTruthy();
    expect(screen.getByText('filesystem')).toBeTruthy();
  });

  it('aria-checked 反映会话覆盖：未覆盖跟随 effective，覆盖关闭为 false', async () => {
    renderMenu();
    await open();
    expect(
      screen.getByRole('switch', { name: '本会话启用 github-mcp' }).getAttribute('aria-checked'),
    ).toBe('true');
    expect(
      screen.getByRole('switch', { name: '本会话启用 filesystem' }).getAttribute('aria-checked'),
    ).toBe('false');
  });

  it('切换写 session 绑定', async () => {
    renderMenu();
    await open();
    fireEvent.click(screen.getByRole('switch', { name: '本会话启用 github-mcp' }));
    await waitFor(() =>
      expect(bindingMock).toHaveBeenCalledWith('cap_1', {
        scope: 'session',
        scope_id: 's-1',
        enabled: false,
      }),
    );
  });

  it('写入失败回滚开关并显示错误', async () => {
    bindingMock.mockRejectedValue(new Error('绑定失败'));
    renderMenu();
    await open();
    const toggle = screen.getByRole('switch', { name: '本会话启用 github-mcp' });
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('绑定失败'));
    expect(toggle.getAttribute('aria-checked')).toBe('true');
  });

  it('按 Escape 收起面板', async () => {
    renderMenu();
    await open();
    fireEvent.keyDown(screen.getByRole('button', { name: '能力' }), { key: 'Escape' });
    expect(screen.queryByText('本轮能力')).toBeNull();
  });
});
