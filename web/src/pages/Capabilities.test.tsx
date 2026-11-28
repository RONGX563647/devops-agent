// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  fetchCapabilities,
  fetchCapability,
  importSkill,
} from '../api/capabilities';
import { getJson } from '../api/http';
import type { CapabilityDetail, CapabilityItem } from '../types/capability';
import type { ToolSchema } from '../api/client';
import { Capabilities } from './Capabilities';

vi.mock('../api/capabilities', () => ({
  fetchCapabilities: vi.fn(),
  fetchCapability: vi.fn(),
  createCapability: vi.fn(),
  updateCapability: vi.fn(),
  deleteCapability: vi.fn(),
  probeCapability: vi.fn(),
  enableCapability: vi.fn(),
  disableCapability: vi.fn(),
  importSkill: vi.fn(),
}));

vi.mock('../api/http', () => ({
  getJson: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    detail: unknown;
    constructor(message: string, status: number, detail: unknown) {
      super(message);
      this.status = status;
      this.detail = detail;
    }
  },
}));

const listMock = vi.mocked(fetchCapabilities);
const detailMock = vi.mocked(fetchCapability);
const getJsonMock = vi.mocked(getJson);
const importMock = vi.mocked(importSkill);

function item(over: Partial<CapabilityItem> = {}): CapabilityItem {
  return {
    id: 'cap_1',
    kind: 'mcp',
    name: 'github-mcp',
    description: 'GitHub 只读查询',
    transport: 'stdio',
    placement: 'opensandbox',
    enabled: true,
    health: 'ready',
    last_error: '',
    last_probe_at: '2026-11-29T10:00:00',
    created_at: '2026-11-29T10:00:00',
    updated_at: '2026-11-29T10:00:00',
    tool_count: 1,
    write_tool_count: 0,
    tools: [{ name: 'search', exposed: 'mcp__github__search', description: '搜索', read_only: true }],
    bindings: [{ scope: 'global', scope_id: '', enabled: true, updated_at: 'now' }],
    spec: { command: 'npx' },
    effective: true,
    ...over,
  };
}

const MCP_READY = item();
const MCP_BAD = item({
  id: 'cap_2',
  name: 'filesystem',
  transport: 'http',
  placement: 'remote',
  health: 'unhealthy',
  last_error: '握手失败',
  tools: [],
  tool_count: 0,
  enabled: true,
});
const SKILL = item({
  id: 'cap_4',
  kind: 'skill',
  name: 'code-review',
  transport: null,
  placement: 'opensandbox',
  enabled: false,
  health: 'unknown',
  tool_count: 0,
  tools: [],
  spec: { file_manifest: ['SKILL.md', 'run.py'], has_scripts: true, required_tools: ['Bash'] },
});
const ALL = [MCP_READY, MCP_BAD, SKILL];

function detailOf(id: string): CapabilityDetail {
  const base = ALL.find((entry) => entry.id === id) ?? MCP_READY;
  return {
    ...base,
    audit: [{ id: 9, action: 'enable', actor: 'local', detail: {}, at: '2026-11-29T10:00:00' }],
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <Capabilities />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockImplementation((kind) =>
    Promise.resolve({
      items: kind === 'mcp' ? [MCP_READY, MCP_BAD] : kind === 'skill' ? [SKILL] : ALL,
    }),
  );
  detailMock.mockImplementation((id) => Promise.resolve(detailOf(id)));
  getJsonMock.mockResolvedValue([
    {
      type: 'function',
      function: { name: 'Bash', description: '执行命令', parameters: { type: 'object' } },
    },
  ] as ToolSchema[]);
  importMock.mockResolvedValue(SKILL);
});

afterEach(() => {
  cleanup();
});

describe('Capabilities 概览与工具', () => {
  it('概览计数由列表推导', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('总数')).toBeTruthy());
    await waitFor(() => {
      expect(screen.getByText('总数').closest('.cap-metric')?.textContent).toContain('3');
    });
    const total = screen.getByText('总数').closest('.cap-metric');
    const enabled = screen.getByText('已启用').closest('.cap-metric');
    expect(total?.textContent).toContain('3');
    expect(enabled?.textContent).toContain('2');
    expect(screen.getAllByText('沙箱').length).toBeGreaterThan(0);
  });

  it('工具页展示 /api/tools/schema 的名字、描述、参数', async () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /^工具/ }));
    await waitFor(() => expect(screen.getByText('Bash')).toBeTruthy());
    expect(getJsonMock).toHaveBeenCalledWith('/api/tools/schema');
    expect(screen.getByText('执行命令')).toBeTruthy();
  });
});

describe('MCP 列表与详情', () => {
  it('点击行加载详情、工具、绑定与审计', async () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /^MCP/ }));
    await waitFor(() => expect(screen.getByText('github-mcp')).toBeTruthy());

    fireEvent.click(screen.getByText('github-mcp'));
    await waitFor(() => expect(screen.getByText('工具清单')).toBeTruthy());
    expect(detailMock).toHaveBeenCalledWith('cap_1');
    expect(screen.getByText('mcp__github__search')).toBeTruthy();
    expect(screen.getByText('enable')).toBeTruthy();
    expect(screen.getByText('全局')).toBeTruthy();
  });

  it('新增按钮打开空表单，默认 stdio 显示命令', async () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /^MCP/ }));
    await waitFor(() => expect(screen.getByText('github-mcp')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: '+ 新增 MCP' }));
    expect(screen.getByRole('heading', { name: '新增 MCP' })).toBeTruthy();
    expect(screen.getByLabelText('命令')).toBeTruthy();
  });
});

describe('技能分区与导入', () => {
  it('列表展示文件数与含脚本标记，导入路径走 FormData 并预览', async () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /^技能/ }));
    await waitFor(() => expect(screen.getByText('code-review')).toBeTruthy());
    expect(screen.getByText('2 个文件')).toBeTruthy();
    expect(screen.getByText('含脚本')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '导入技能' }));
    fireEvent.click(screen.getByRole('radio', { name: '本地路径' }));
    fireEvent.change(screen.getByLabelText('服务器路径'), {
      target: { value: '/code/skills/review' },
    });
    fireEvent.click(screen.getByRole('button', { name: '导入并预览' }));

    await waitFor(() => expect(screen.getByText('导入预览')).toBeTruthy());
    const form = importMock.mock.calls[0][0] as FormData;
    expect(form.get('source')).toBe('path');
    expect(form.get('placement')).toBe('local');
    expect(form.get('path')).toBe('/code/skills/review');
    expect(screen.getByText(/含脚本的技能启用前需确认/)).toBeTruthy();
  });
});
