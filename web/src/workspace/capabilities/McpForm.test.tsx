// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createCapability, probeCapability, updateCapability } from '../../api/capabilities';
import type { CapabilityItem } from '../../types/capability';
import { McpForm } from './McpForm';

vi.mock('../../api/capabilities', () => ({
  createCapability: vi.fn(),
  updateCapability: vi.fn(),
  probeCapability: vi.fn(),
}));

const createMock = vi.mocked(createCapability);
const updateMock = vi.mocked(updateCapability);
const probeMock = vi.mocked(probeCapability);

function item(over: Partial<CapabilityItem> = {}): CapabilityItem {
  return {
    id: 'cap_1',
    kind: 'mcp',
    name: 'github-mcp',
    description: '',
    transport: 'stdio',
    placement: 'local',
    enabled: false,
    health: 'unknown',
    last_error: '',
    last_probe_at: null,
    created_at: '2026-11-29T10:00:00',
    updated_at: '2026-11-29T10:00:00',
    tool_count: 0,
    write_tool_count: 0,
    tools: [],
    bindings: [],
    spec: {},
    effective: false,
    ...over,
  };
}

const onSaved = vi.fn();
const onCancel = vi.fn();

function renderForm() {
  return render(<McpForm onSaved={onSaved} onCancel={onCancel} />);
}

/** 填最小可提交的 stdio 配置。 */
function fillStdio() {
  fireEvent.change(screen.getByLabelText('名称'), { target: { value: 'github-mcp' } });
  fireEvent.change(screen.getByLabelText('命令'), { target: { value: 'npx' } });
}

beforeEach(() => {
  vi.clearAllMocks();
  createMock.mockResolvedValue(item());
  updateMock.mockResolvedValue(item());
  probeMock.mockResolvedValue({ tools: [] });
});

afterEach(() => {
  cleanup();
});

describe('McpForm 条件渲染', () => {
  it('stdio 显示命令与执行位置，不显示 URL', () => {
    renderForm();
    expect(screen.getByLabelText('命令')).toBeTruthy();
    expect(screen.getByLabelText('参数')).toBeTruthy();
    expect(screen.getByText('执行位置')).toBeTruthy();
    expect(screen.queryByLabelText('URL')).toBeNull();
  });

  it('切到 http 显示 URL 与请求头，隐藏命令与执行位置', () => {
    renderForm();
    fireEvent.click(screen.getByRole('radio', { name: 'http' }));
    expect(screen.getByLabelText('URL')).toBeTruthy();
    expect(screen.getByText('请求头')).toBeTruthy();
    expect(screen.queryByLabelText('命令')).toBeNull();
    expect(screen.queryByText('执行位置')).toBeNull();
  });

  it('sse 同样按远程渲染', () => {
    renderForm();
    fireEvent.click(screen.getByRole('radio', { name: 'sse' }));
    expect(screen.getByLabelText('URL')).toBeTruthy();
    expect(screen.queryByLabelText('命令')).toBeNull();
  });
});

describe('保存前的探测闸门', () => {
  it('未测试连接时保存禁用，探测成功后才可保存', async () => {
    renderForm();
    fillStdio();
    const save = screen.getByRole('button', { name: '保存' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: '创建并测试连接' }));
    await waitFor(() => expect(probeMock).toHaveBeenCalledWith('cap_1'));
    await waitFor(() => expect(save.disabled).toBe(false));
  });

  it('探测后修改任一字段，保存重新禁用', async () => {
    renderForm();
    fillStdio();
    fireEvent.click(screen.getByRole('button', { name: '创建并测试连接' }));
    const save = screen.getByRole('button', { name: '保存' }) as HTMLButtonElement;
    await waitFor(() => expect(save.disabled).toBe(false));

    fireEvent.change(screen.getByLabelText('参数'), { target: { value: '--debug' } });
    expect(save.disabled).toBe(true);
  });

  it('探测失败展示错误且不允许保存', async () => {
    probeMock.mockRejectedValue(new Error('连接超时'));
    renderForm();
    fillStdio();
    fireEvent.click(screen.getByRole('button', { name: '创建并测试连接' }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('连接超时'));
    expect((screen.getByRole('button', { name: '保存' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('表单必填校验走 aria-describedby', async () => {
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: '创建并测试连接' }));
    const name = screen.getByLabelText('名称');
    expect(name.getAttribute('aria-invalid')).toBe('true');
    expect(name.getAttribute('aria-describedby')).toBeTruthy();
    expect(createMock).not.toHaveBeenCalled();
  });
});

describe('键值对与环境变量', () => {
  it('添加的环境变量进入请求体', async () => {
    renderForm();
    fillStdio();
    fireEvent.click(screen.getByRole('button', { name: '添加环境变量' }));
    fireEvent.change(screen.getByLabelText('环境变量名 1'), {
      target: { value: 'GITHUB_TOKEN' },
    });
    fireEvent.change(screen.getByLabelText('环境变量值 1'), {
      target: { value: 'vault://github-token' },
    });
    fireEvent.click(screen.getByRole('button', { name: '创建并测试连接' }));
    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(createMock.mock.calls[0][0]).toMatchObject({
      env: { GITHUB_TOKEN: 'vault://github-token' },
      transport: 'stdio',
      placement: 'local',
    });
  });
});
