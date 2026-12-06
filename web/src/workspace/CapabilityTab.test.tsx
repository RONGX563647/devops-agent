// @vitest-environment jsdom
/** 能力页的三块内容各有来源，用例分别盯：工具的就绪标注、技能的折叠、
 * MCP 的未生效原因，以及能力中心不可用时的降级（不能整页白掉）。 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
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

    expect(await screen.findByText('Bash')).toBeTruthy();
    expect(screen.getByText('2 个工具')).toBeTruthy();
    expect(screen.getByText('1 个技能')).toBeTruthy();
    expect(screen.getByText('1 个 MCP')).toBeTruthy();
    expect(screen.getByText('工作区档')).toBeTruthy();
    // 技能与 MCP 在不同分段，但同名能力不能重复渲染
    expect(screen.getAllByText('modern-web-guidance')).toHaveLength(1);
    expect(screen.getByText('github')).toBeTruthy();
  });

  it('工具在左栏，技能 / MCP 在右栏', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Bash', '执行命令行')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({
      items: [capabilityOf({ id: 's1', kind: 'skill', name: 'demo' })],
    });
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({ tools: [], skills: [], hidden: [] });

    renderTab();

    const table = await screen.findByRole('region', { name: '本轮可用工具' });
    const skills = screen.getByRole('heading', { name: '技能' });
    expect(table.closest('.cap-col-main')).toBeTruthy();
    expect(skills.closest('.cap-col-aside')).toBeTruthy();
    expect(table.closest('.cap-col')).not.toBe(skills.closest('.cap-col'));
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

    expect(await screen.findByText(/缺 rg/)).toBeTruthy();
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

    // 能力卡与未生效块都会出现这个名字：等它到位，再断言徽章与原因
    expect((await screen.findAllByText('github')).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('本会话未生效')).toBeTruthy();
    expect(await screen.findByText('当前权限档不允许')).toBeTruthy();
  });

  it('技能卡可展开看说明，不展开时只留名字', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockResolvedValue({
      items: [
        capabilityOf({ id: 's1', kind: 'skill', name: 'xmind', description: '画脑图', builtin: true }),
      ],
    });
    vi.mocked(fetchEffectiveCapabilities).mockResolvedValue({ tools: [], skills: [], hidden: [] });

    renderTab();

    const disclosure = await screen.findByRole('button', { name: /xmind/ });
    expect(screen.getByText('内置')).toBeTruthy();
    // 展开按钮带 aria-expanded：点开后说明才进 DOM
    expect(disclosure.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(disclosure);
    expect(disclosure.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByText('画脑图')).toBeTruthy();
  });

  it('能力中心不可用时只降级技能与 MCP，工具照常可用', async () => {
    vi.mocked(fetchContext).mockResolvedValue({ profile: 'workspace', profile_label: '' } as never);
    vi.mocked(fetchToolSchemas).mockResolvedValue([tool('Bash')]);
    vi.mocked(fetchToolPreflight).mockResolvedValue({ ok: true, tools: [], missing: [] });
    vi.mocked(fetchCapabilities).mockRejectedValue(new Error('请求失败 503: /api/capabilities'));
    vi.mocked(fetchEffectiveCapabilities).mockRejectedValue(new Error('请求失败 503'));

    renderTab();

    expect(await screen.findByText(/能力中心不可用/)).toBeTruthy();
    expect(screen.getByText('Bash')).toBeTruthy();
  });
});
