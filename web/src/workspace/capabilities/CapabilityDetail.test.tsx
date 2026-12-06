// @vitest-environment jsdom
/** 能力详情面板：技能看「装在哪、有哪些文件、说明书写了什么」，
 * MCP 看「怎么起来的、要什么凭据、工具收什么参数」。
 *
 * 这几块只在展开时拉（`GET /api/capabilities/{id}`），用例都从点开卡片开始。
 * 详情失败不能拖垮卡片：基础信息与操作仍然可用。
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import type { CapabilityDetail, CapabilityItem } from '../../types';
import { CapabilityCard } from './CapabilityCard';
import { formatBytes } from './CapabilityDetail';

vi.mock('../../api/capabilities', () => ({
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

import { fetchCapabilityDetail } from '../../api/capabilities';

function itemOf(over: Partial<CapabilityItem> = {}): CapabilityItem {
  return {
    id: 'cap-1',
    kind: 'mcp',
    name: 'github',
    description: '仓库工具',
    transport: 'stdio',
    placement: 'local',
    enabled: true,
    health: 'ready',
    last_error: '',
    last_probe_at: '2026-12-06T10:00:00',
    created_at: '',
    updated_at: '',
    tool_count: 1,
    write_tool_count: 0,
    tools: [],
    builtin: false,
    bindings: [],
    spec: {},
    effective: true,
    ...over,
  };
}

function skillDetail(over: Partial<Extract<CapabilityDetail, { kind: 'skill' }>> = {}) {
  const base: CapabilityDetail = {
    ...itemOf({ id: 's-1', kind: 'skill', name: 'code-review', transport: null }),
    tools: [],
    kind: 'skill',
    detail: {
      local_path: 'E:/tmp/capabilities/skills/code-review',
      entry: 'SKILL.md',
      source: 'upload',
      has_scripts: true,
      required_tools: ['read'],
      files: [
        { path: 'SKILL.md', sha256: 'aa', size: 120 },
        { path: 'scripts/run.sh', sha256: 'bb', size: 2048 },
      ],
      content: '# 代码评审\n按清单过一遍。',
      content_truncated: false,
      readable: true,
    },
  };
  return { ...base, ...over } as CapabilityDetail;
}

function mcpDetail(): CapabilityDetail {
  return {
    ...itemOf({ tool_count: 1, write_tool_count: 1 }),
    kind: 'mcp',
    tools: [
      {
        name: 'search',
        exposed: 'mcp__github__search',
        description: '搜仓库',
        read_only: false,
        input_schema: {
          type: 'object',
          properties: { query: { type: 'string', description: '关键词' } },
          required: ['query'],
        },
      },
    ],
    detail: {
      command: 'npx',
      args: ['-y', 'server-fs', '/tmp'],
      url: '',
      env_keys: ['GITHUB_TOKEN'],
      header_keys: [],
    },
  };
}

function wrap(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('能力详情', () => {
  it('技能展开后给出宿主目录、文件清单与 SKILL.md 正文', async () => {
    vi.mocked(fetchCapabilityDetail).mockResolvedValue(skillDetail());
    wrap(<CapabilityCard item={itemOf({ kind: 'skill', name: 'code-review' })} effective session={null} />);

    fireEvent.click(screen.getByRole('button', { name: /code-review/ }));

    expect(await screen.findByText('E:/tmp/capabilities/skills/code-review')).toBeTruthy();
    expect(screen.getByText('scripts/run.sh')).toBeTruthy();
    expect(screen.getByText('2.0 KB')).toBeTruthy();
    expect(screen.getByText(/按清单过一遍/)).toBeTruthy();
    // 含脚本要说清「不会自动运行」，否则容易被读成「导入即执行」
    expect(screen.getByText(/不会自动运行/)).toBeTruthy();
    expect(fetchCapabilityDetail).toHaveBeenCalledWith('cap-1');
  });

  it('MCP 展开后给出启动命令、凭据名与工具入参', async () => {
    vi.mocked(fetchCapabilityDetail).mockResolvedValue(mcpDetail());
    wrap(<CapabilityCard item={itemOf()} effective session={null} />);

    fireEvent.click(screen.getByRole('button', { name: /github/ }));

    expect(await screen.findByText('npx -y server-fs /tmp')).toBeTruthy();
    expect(screen.getByText('GITHUB_TOKEN')).toBeTruthy();
    expect(screen.getByText('mcp__github__search')).toBeTruthy();
    expect(screen.getByText('query')).toBeTruthy();
    expect(screen.getByText('string')).toBeTruthy();
    expect(screen.getByText('必填')).toBeTruthy();
  });

  it('读不到 SKILL.md 时说明原因，不假装是空文件', async () => {
    vi.mocked(fetchCapabilityDetail).mockResolvedValue(
      skillDetail({
        detail: {
          local_path: 'E:/tmp/capabilities/skills/code-review',
          entry: 'SKILL.md',
          source: 'upload',
          has_scripts: false,
          required_tools: [],
          files: [],
          content: '',
          content_truncated: false,
          readable: false,
        },
      } as Partial<Extract<CapabilityDetail, { kind: 'skill' }>>),
    );
    wrap(<CapabilityCard item={itemOf({ kind: 'skill', name: 'code-review' })} effective session={null} />);

    fireEvent.click(screen.getByRole('button', { name: /code-review/ }));

    expect(await screen.findByText(/读不到 SKILL.md/)).toBeTruthy();
  });

  it('详情请求失败时保留基础信息与操作', async () => {
    vi.mocked(fetchCapabilityDetail).mockRejectedValue(new Error('boom'));
    wrap(<CapabilityCard item={itemOf()} effective session={null} />);

    fireEvent.click(screen.getByRole('button', { name: /github/ }));

    await waitFor(() => expect(screen.getByText(/详情读取失败/)).toBeTruthy());
    expect(screen.getByText('stdio')).toBeTruthy();
    expect(screen.getByRole('button', { name: '重新探测' })).toBeTruthy();
  });

  it('文件大小格式化：未知不写成 0', () => {
    expect(formatBytes(null)).toBe('—');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB');
  });
});
