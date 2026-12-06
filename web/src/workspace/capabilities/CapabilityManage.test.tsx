// @vitest-environment jsdom
/** 能力页的「改」这一半：开关、会话覆盖、删除顺序、三种添加入口。
 *
 * 写操作是悲观更新：`enable` 先探测、成功才落库，所以用例断言的是请求本身
 * （方法与入参），不是「点完就变绿」。失败路径由后端落 `last_error`，界面靠刷新接住。
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import type { CapabilityItem } from '../../types';
import { AddCapability } from './AddCapability';
import { CapabilityCard } from './CapabilityCard';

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

import {
  clearCapabilityBinding,
  createMcp,
  deleteCapability,
  importCapabilityLink,
  importSkill,
  probeCapability,
  setCapabilityBinding,
  setCapabilityEnabled,
} from '../../api/capabilities';

function capabilityOf(over: Partial<CapabilityItem> = {}): CapabilityItem {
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
    write_tool_count: 1,
    tools: [{ name: 'search', exposed: 'mcp__github__search', description: '搜', read_only: false }],
    builtin: false,
    bindings: [],
    spec: {},
    effective: true,
    ...over,
  };
}

function wrap(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

/** 卡片默认折叠：操作条在 body 里，得先点开名字按钮。 */
function openCard(name: string) {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(name) }));
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('能力卡片的管理操作', () => {
  it('开关直接打全局启用/停用，不等本地状态翻转', async () => {
    vi.mocked(setCapabilityEnabled).mockResolvedValue(capabilityOf({ enabled: false }));
    wrap(<CapabilityCard item={capabilityOf()} effective session="sess-1" />);

    const toggle = screen.getByRole('switch', { name: /已启用/ });
    expect(toggle.getAttribute('aria-checked')).toBe('true');

    fireEvent.click(toggle);

    await waitFor(() => expect(setCapabilityEnabled).toHaveBeenCalledWith('cap-1', false));
    // 悲观更新：请求返回前仍是旧值，避免「显示已停用但其实还在总线上」
    expect(toggle.getAttribute('aria-checked')).toBe('true');
  });

  it('会话覆盖走 binding 接口，撤销覆盖走 DELETE', async () => {
    vi.mocked(setCapabilityBinding).mockResolvedValue(capabilityOf());
    wrap(<CapabilityCard item={capabilityOf()} effective session="sess-1" />);

    openCard('github');
    fireEvent.click(screen.getByRole('button', { name: '仅本会话关闭' }));

    await waitFor(() =>
      expect(setCapabilityBinding).toHaveBeenCalledWith('cap-1', 'session', 'sess-1', false),
    );

    cleanup();
    vi.mocked(clearCapabilityBinding).mockResolvedValue(capabilityOf());
    wrap(
      <CapabilityCard
        item={capabilityOf({ bindings: [{ scope: 'session', scope_id: 'sess-1', enabled: false }] })}
        effective={false}
        session="sess-1"
      />,
    );
    openCard('github');
    expect(screen.getByText('单独关闭')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '恢复跟随全局' }));

    await waitFor(() =>
      expect(clearCapabilityBinding).toHaveBeenCalledWith('cap-1', 'session', 'sess-1'),
    );
  });

  it('删除前先停用（顺序固定），二次确认才真的删', async () => {
    vi.mocked(setCapabilityEnabled).mockResolvedValue(capabilityOf({ enabled: false }));
    vi.mocked(deleteCapability).mockResolvedValue(undefined);
    wrap(<CapabilityCard item={capabilityOf()} effective session="sess-1" />);

    openCard('github');
    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    expect(deleteCapability).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));

    await waitFor(() => expect(deleteCapability).toHaveBeenCalledWith('cap-1'));
    const stopped = vi.mocked(setCapabilityEnabled).mock.invocationCallOrder[0];
    const removed = vi.mocked(deleteCapability).mock.invocationCallOrder[0];
    expect(stopped).toBeLessThan(removed);
  });

  it('内置能力不给删除入口，但可以停用与重新探测', async () => {
    vi.mocked(probeCapability).mockResolvedValue({ tools: [] });
    wrap(<CapabilityCard item={capabilityOf({ builtin: true })} effective session="sess-1" />);

    openCard('github');
    expect(screen.queryByRole('button', { name: '删除' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重新探测' }));
    await waitFor(() => expect(probeCapability).toHaveBeenCalledWith('cap-1'));
  });
});

describe('添加能力', () => {
  it('MCP 表单把参数按行拆开，只提交显式填过的字段', async () => {
    vi.mocked(createMcp).mockResolvedValue(capabilityOf({ id: 'new-1', name: 'fs' }));
    wrap(<AddCapability session="sess-1" />);

    fireEvent.click(screen.getByRole('button', { name: '添加…' }));
    fireEvent.change(screen.getByLabelText('名称'), { target: { value: 'fs' } });
    fireEvent.change(screen.getByLabelText('命令'), { target: { value: 'npx' } });
    fireEvent.change(screen.getByLabelText('参数'), {
      target: { value: '-y\n@modelcontextprotocol/server-filesystem\n/tmp' },
    });
    fireEvent.click(screen.getByRole('button', { name: '添加并探测' }));

    await waitFor(() => expect(createMcp).toHaveBeenCalled());
    const draft = vi.mocked(createMcp).mock.calls[0][0];
    expect(draft.name).toBe('fs');
    expect(draft.transport).toBe('stdio');
    expect(draft.args).toEqual(['-y', '@modelcontextprotocol/server-filesystem', '/tmp']);
    expect(draft.url).toBe('');
  });

  it('必填缺失时不出请求，只给一句原因', () => {
    wrap(<AddCapability session="sess-1" />);
    fireEvent.click(screen.getByRole('button', { name: '添加…' }));
    fireEvent.change(screen.getByLabelText('名称'), { target: { value: 'fs' } });
    fireEvent.click(screen.getByRole('button', { name: '添加并探测' }));

    expect(createMcp).not.toHaveBeenCalled();
    expect(screen.getByText('stdio 传输必须填启动命令')).toBeTruthy();
  });

  it('技能上传把文件放进 multipart，路径只在没选文件时使用', async () => {
    vi.mocked(importSkill).mockResolvedValue(capabilityOf({ id: 's-1', kind: 'skill', name: 'xmind' }));
    wrap(<AddCapability session="sess-1" />);

    fireEvent.click(screen.getByRole('button', { name: '添加…' }));
    fireEvent.click(screen.getByRole('button', { name: '技能包' }));
    fireEvent.change(screen.getByLabelText('技能 zip'), {
      target: { files: [new File(['zip'], 'xmind.zip', { type: 'application/zip' })] },
    });
    fireEvent.click(screen.getByRole('button', { name: '导入技能' }));

    await waitFor(() => expect(importSkill).toHaveBeenCalled());
    const [options, placement] = vi.mocked(importSkill).mock.calls[0];
    expect('file' in options).toBe(true);
    expect(placement).toBe('local');
  });

  it('链接安装按逐项回执展示，单项失败不冒充整体成功', async () => {
    vi.mocked(importCapabilityLink).mockResolvedValue({
      kind: 'mcp',
      host: 'example.com',
      items: [{ id: 'a', name: 'ok-server' }, { name: 'bad-server', error: '探测失败' }],
    });
    wrap(<AddCapability session="sess-1" />);

    fireEvent.click(screen.getByRole('button', { name: '添加…' }));
    fireEvent.click(screen.getByRole('button', { name: '从链接安装' }));
    fireEvent.change(screen.getByLabelText('链接'), {
      target: { value: 'mcp+https://example.com/mcp.json' },
    });
    fireEvent.click(screen.getByRole('button', { name: '安装' }));

    await waitFor(() => expect(screen.getByText('ok-server')).toBeTruthy());
    expect(screen.getByText('已安装')).toBeTruthy();
    expect(screen.getByText('探测失败')).toBeTruthy();
    expect(vi.mocked(importCapabilityLink).mock.calls[0][0]).toBe(
      'mcp+https://example.com/mcp.json',
    );
  });
});
