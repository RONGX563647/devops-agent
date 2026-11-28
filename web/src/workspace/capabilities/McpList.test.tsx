// @vitest-environment jsdom
import { useState } from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { disableCapability, enableCapability } from '../../api/capabilities';
import type { CapabilityItem } from '../../types/capability';
import { McpList } from './McpList';

vi.mock('../../api/capabilities', () => ({
  enableCapability: vi.fn(),
  disableCapability: vi.fn(),
}));

const enableMock = vi.mocked(enableCapability);
const disableMock = vi.mocked(disableCapability);

function item(over: Partial<CapabilityItem> = {}): CapabilityItem {
  return {
    id: 'cap_1',
    kind: 'mcp',
    name: 'github-mcp',
    description: 'GitHub 只读查询',
    transport: 'stdio',
    placement: 'opensandbox',
    enabled: false,
    health: 'ready',
    last_error: '',
    last_probe_at: null,
    created_at: '2026-11-29T10:00:00',
    updated_at: '2026-11-29T10:00:00',
    tool_count: 12,
    write_tool_count: 4,
    tools: [],
    bindings: [],
    spec: {},
    effective: false,
    ...over,
  };
}

const ITEMS = [
  item(),
  item({ id: 'cap_2', name: 'filesystem', description: '文件系统', enabled: true, transport: 'http', placement: 'remote' }),
];

const onSelect = vi.fn();
const onCreate = vi.fn();
const onChanged = vi.fn(() => Promise.resolve());

function renderList(items = ITEMS) {
  return render(
    <McpList
      items={items}
      selectedId={null}
      onSelect={onSelect}
      onCreate={onCreate}
      onChanged={onChanged}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  enableMock.mockResolvedValue(item({ enabled: true }));
  disableMock.mockResolvedValue(item({ enabled: false }));
});

afterEach(() => {
  cleanup();
});

describe('启停失败回滚', () => {
  it('乐观翻转后失败会回滚并显示原因', async () => {
    enableMock.mockRejectedValue(new Error('探测失败：进程退出'));
    renderList();
    const toggle = screen.getByRole('switch', { name: '启用 github-mcp' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');

    fireEvent.click(toggle);
    // 乐观更新：先翻转，等接口结果
    expect(toggle.getAttribute('aria-checked')).toBe('true');

    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('探测失败'));
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    expect(onChanged).not.toHaveBeenCalled();
  });

  it('成功时保持开启并刷新列表', async () => {
    // 真实父级会用重取后的列表重渲染；这里用受控列表模拟同一条链路。
    function Harness() {
      const [items, setItems] = useState(ITEMS);
      return (
        <McpList
          items={items}
          selectedId={null}
          onSelect={onSelect}
          onCreate={onCreate}
          onChanged={() => {
            setItems((prev) =>
              prev.map((entry) => (entry.id === 'cap_1' ? { ...entry, enabled: true } : entry)),
            );
            return Promise.resolve();
          }}
        />
      );
    }
    render(<Harness />);
    fireEvent.click(screen.getByRole('switch', { name: '启用 github-mcp' }));
    await waitFor(() => expect(enableMock).toHaveBeenCalledWith('cap_1'));
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: '启用 github-mcp' }).getAttribute('aria-checked')).toBe(
        'true',
      ),
    );
  });

  it('已启用的行点击后走 disable', async () => {
    renderList();
    fireEvent.click(screen.getByRole('switch', { name: '启用 filesystem' }));
    await waitFor(() => expect(disableMock).toHaveBeenCalledWith('cap_2'));
  });
});

describe('搜索与选择', () => {
  it('按名称过滤，空结果给出提示', () => {
    renderList();
    const input = screen.getByLabelText('搜索');
    fireEvent.change(input, { target: { value: 'file' } });
    expect(screen.getByText('filesystem')).toBeTruthy();
    expect(screen.queryByText('github-mcp')).toBeNull();

    fireEvent.change(input, { target: { value: '不存在' } });
    expect(screen.getByText(/没有匹配/)).toBeTruthy();
  });

  it('点击行进入详情，点新增触发创建', () => {
    renderList();
    fireEvent.click(screen.getByText('github-mcp'));
    expect(onSelect).toHaveBeenCalledWith('cap_1');
    fireEvent.click(screen.getByRole('button', { name: '+ 新增 MCP' }));
    expect(onCreate).toHaveBeenCalled();
  });

  it('空列表提示新增', () => {
    renderList([]);
    expect(screen.getByText(/还没有 MCP/)).toBeTruthy();
  });
});
