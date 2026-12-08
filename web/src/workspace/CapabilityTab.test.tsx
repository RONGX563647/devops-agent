// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { CapabilityItem } from '../types';
import type { ToolSchema } from '../api/client';
import { CapabilityTab } from './CapabilityTab';

vi.mock('../api/client', () => ({
  fetchContext: vi.fn(),
  fetchToolSchemas: vi.fn(),
}));
vi.mock('../api/capabilities', () => ({
  fetchCapabilities: vi.fn(),
  fetchEffectiveCapabilities: vi.fn(),
  fetchToolPreflight: vi.fn(),
  fetchCapabilityDetail: vi.fn(),
  createMcp: vi.fn(),
  importSkill: vi.fn(),
  importCapabilityLink: vi.fn(),
  setCapabilityEnabled: vi.fn(),
  setCapabilityBinding: vi.fn(),
  clearCapabilityBinding: vi.fn(),
  probeCapability: vi.fn(),
  deleteCapability: vi.fn(),
}));

import { fetchContext, fetchToolSchemas } from '../api/client';
import {
  fetchCapabilities,
  fetchCapabilityDetail,
  fetchEffectiveCapabilities,
  fetchToolPreflight,
} from '../api/capabilities';

const tool = (name: string, description = ''): ToolSchema => ({
  type: 'function',
  function: { name, description },
});

function capabilityOf(over: Partial<CapabilityItem>): CapabilityItem {
  return {
    id: 'cap-1',
    kind: 'skill',
    name: 'demo',
    description: '',
    transport: null,
    placement: 'local',
    enabled: true,
    health: 'ready',
    last_error: '',
    last_probe_at: null,
    created_at: '',
    updated_at: '',
    tool_count: 0,
    write_tool_count: 0,
    tools: [],
    builtin: false,
    bindings: [],
    spec: {},
    effective: true,
    ...over,
  };
}

function skillDetailOf(over: Partial<CapabilityItem> = {}) {
  return {
    ...capabilityOf({ kind: 'skill', ...over }),
    kind: 'skill',
    detail: {
      local_path: '/tmp/demo',
      entry: 'SKILL.md',
      source: 'path',
      has_scripts: false,
      required_tools: [],
      files: [],
      content: '# demo',
      content_truncated: false,
      readable: true,
    },
  } as never;
}

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CapabilityTab session="sess-1" />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  window.localStorage.clear();
});

describe('会话能力页', () => {
  it('分别列出工具、技能与 MCP，并给出本轮档位', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '工作区档' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Bash', '执行命令行'), tool('Read')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({
      items: [
        capabilityOf({ id: 's1', kind: 'skill', name: 'modern-web-guidance' }),
        capabilityOf({ id: 'm1', kind: 'mcp', name: 'github', transport: 'stdio', tool_count: 2 }),
      ],
    });
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({
      tools: [],
      skills: [{ id: 's1', name: 'modern-web-guidance', placement: 'local' }],
      hidden: [],
    });

    renderTab();

    const nav = await screen.findByRole('navigation', { name: '能力清单' });
    expect(await within(nav).findByText('Bash')).toBeTruthy();
    expect(await within(nav).findByText('modern-web-guidance')).toBeTruthy();
    expect(await within(nav).findByText('github')).toBeTruthy();
    expect(screen.getByText('2 个工具')).toBeTruthy();
    expect(screen.getByText('1 个技能')).toBeTruthy();
    expect(screen.getByText('1 个 MCP')).toBeTruthy();
    expect(screen.getByText('工作区档')).toBeTruthy();
  });

  it('左侧列表 / 右侧详情：选中技能后右栏切换', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Bash', '执行命令行')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({
      items: [capabilityOf({ id: 's1', kind: 'skill', name: 'demo', description: '演示技能' })],
    });
    vi.mocked(fetchCapabilityDetail).mockResolvedValue(skillDetailOf({ id: 's1', name: 'demo' }));
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({ tools: [], skills: [], hidden: [] });

    renderTab();

    const nav = await screen.findByRole('navigation', { name: '能力清单' });
    const toolButton = await within(nav).findByRole('button', { name: /Bash/ });
    expect(toolButton.getAttribute('aria-current')).toBe('true');
    expect(screen.getByRole('region', { name: 'Bash' })).toBeTruthy();
    expect(screen.getByText('执行命令行')).toBeTruthy();

    const demoButton = await within(nav).findByRole('button', { name: /demo/ });
    fireEvent.click(demoButton);
    await waitFor(() =>
      expect(screen.getByRole('region', { name: 'demo' })).toBeTruthy(),
    );
    expect(screen.getByText('演示技能')).toBeTruthy();
  });

  it('详情响应缺少 detail 块时显示占位，不把整页打成错误边界', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({
      items: [capabilityOf({ id: 's1', kind: 'skill', name: 'xmind' })],
    });
    vi.mocked(fetchCapabilityDetail).mockResolvedValue({ kind: 'skill' } as never);
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({ tools: [], skills: [], hidden: [] });

    renderTab();

    expect(await screen.findByText(/详情暂不可用/)).toBeTruthy();
  });

  it('缺依赖的工具标出缺哪个二进制，并说明装完即可恢复', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Grep', '检索内容')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({
      ok: false,
      tools: [
        { tool: 'grep', binary: 'rg', available: false, path: null, install_hint: 'brew install ripgrep' },
      ],
      missing: ['rg'],
    });
    vi.mocked(fetchCapabilities).mockResolvedValue({ items: [] });
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({ tools: [], skills: [], hidden: [] });

    renderTab();

    expect((await screen.findAllByText(/缺 rg/)).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('brew install ripgrep')).toBeTruthy();
    expect(screen.getByText(/装上可执行文件/)).toBeTruthy();
  });

  it('MCP 工具在工具表里带来源徽章，未生效的能力说明原因', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'readonly', profile_label: '只读档' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Bash'), tool('mcp__github__search')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({
      items: [capabilityOf({ id: 'm1', kind: 'mcp', name: 'github', effective: false })],
    });
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({
      tools: [
        { name: 'mcp__github__search', description: '搜仓库', read_only: true, source: 'm1' },
      ],
      skills: [],
      hidden: [{ id: 'm1', reason: 'permission' }],
    });

    renderTab();

    expect((await screen.findAllByText('github')).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('本会话未生效')).toBeTruthy();
    expect(await screen.findByText('当前权限档不允许')).toBeTruthy();
  });

  it('只有技能时默认选中，右栏直接显示详情', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({
      items: [
        capabilityOf({ id: 's1', kind: 'skill', name: 'xmind', description: '画脑图', builtin: true }),
      ],
    });
    vi.mocked(fetchCapabilityDetail).mockResolvedValue(
      skillDetailOf({ id: 's1', name: 'xmind', description: '画脑图', builtin: true }),
    );
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({ tools: [], skills: [], hidden: [] });

    renderTab();

    const nav = await screen.findByRole('navigation', { name: '能力清单' });
    const button = await within(nav).findByRole('button', { name: /xmind/ });
    expect(button.getAttribute('aria-current')).toBe('true');
    expect(screen.getByRole('region', { name: 'xmind' })).toBeTruthy();
    expect(screen.getByText('内置')).toBeTruthy();
    expect(screen.getByText('画脑图')).toBeTruthy();
  });

  it('分栏手柄可用键盘调宽，双击恢复默认', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Bash')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({ items: [] });
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({ tools: [], skills: [], hidden: [] });

    renderTab();

    const handle = await screen.findByRole('separator', { name: '调整能力列表宽度' });
    expect(handle.getAttribute('aria-valuenow')).toBe('300');

    fireEvent.keyDown(handle, { key: 'ArrowRight' });
    expect(handle.getAttribute('aria-valuenow')).toBe('316');

    fireEvent.doubleClick(handle);
    expect(handle.getAttribute('aria-valuenow')).toBe('300');
  });

  it('能力中心不可用时只降级技能与 MCP，工具照常可用', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Bash')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockRejectedValue(new Error('请求失败 503: /api/capabilities'));
    vi.mocked(fetchEffectiveCapabilities).mockRejectedValue(new Error('请求失败 503'));

    renderTab();

    expect(await screen.findByText(/能力中心不可用/)).toBeTruthy();
    expect((await screen.findAllByText('Bash')).length).toBeGreaterThanOrEqual(1);
  });
});
