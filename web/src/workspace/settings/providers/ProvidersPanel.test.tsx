// @vitest-environment jsdom
/**
 * 网关页（SPEC-0022 §6）：列表、增删改、探活、草稿试连。
 *
 * 这一层能看见的约定：
 * - 密钥可以直接粘贴：默认来源就是「直接填密钥」，粘进来的密钥不会被当成变量名拒掉；
 * - 「测试连接」在保存前就能用，结果用一句话说清下一步该改什么；
 * - 删默认网关必须指定接任者，否则会话会指向一个不存在的家；
 * - 服务端 code 翻成人话，同时不吞掉认不出的码。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as client from '../../../api/client';
import {
  checkProvider,
  createProvider,
  deleteProvider,
  fetchProviderDraft,
  fetchProviders,
  probeProvider,
  updateProvider,
} from '../../../api/client';
import { PROVIDERS } from '../fixtures';
import { ProvidersPanel } from './ProvidersPanel';

const { ApiError } = client;
vi.mock('../../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../../api/client')>('../../../api/client');
  return {
    ...actual,
    fetchProviders: vi.fn(),
    fetchProviderDraft: vi.fn(),
    createProvider: vi.fn(),
    updateProvider: vi.fn(),
    deleteProvider: vi.fn(),
    checkProvider: vi.fn(),
    probeProvider: vi.fn(),
  };
});

const listMock = vi.mocked(fetchProviders);
const draftMock = vi.mocked(fetchProviderDraft);
const createMock = vi.mocked(createProvider);
const updateMock = vi.mocked(updateProvider);
const deleteMock = vi.mocked(deleteProvider);
const checkMock = vi.mocked(checkProvider);
const probeMock = vi.mocked(probeProvider);

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const dirty = vi.fn();
  render(
    <QueryClientProvider client={client}>
      <ProvidersPanel onDirtyChange={dirty} />
    </QueryClientProvider>,
  );
  return dirty;
}

beforeEach(() => {
  listMock.mockReset();
  draftMock.mockReset();
  createMock.mockReset();
  updateMock.mockReset();
  deleteMock.mockReset();
  checkMock.mockReset();
  probeMock.mockReset();

  listMock.mockResolvedValue(PROVIDERS);
  draftMock.mockResolvedValue({
    id: 'dashscope',
    kind: 'openai_chat',
    label: '百炼',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    api_key_ref: 'DASHSCOPE_API_KEY',
    discover: 'models',
  });
  checkMock.mockResolvedValue({
    id: 'dashscope',
    code: 'ok',
    http_status: 200,
    total: 3,
    latency_ms: 123,
  });
  probeMock.mockResolvedValue({
    code: 'ok',
    http_status: 200,
    latency_ms: 87,
    total: 42,
    sample: ['qwen3.8-flash', 'qwen3.8-max'],
  });
  deleteMock.mockResolvedValue({ version: 'a1b2c3d4e5f6' });
});

afterEach(cleanup);

describe('网关清单', () => {
  it('列出网关，标出默认、缺 key 与模型数', async () => {
    renderPanel();
    expect(await screen.findByText('百炼')).toBeTruthy();
    expect(screen.getByText('默认')).toBeTruthy();
    expect(screen.getByText('已配 key')).toBeTruthy();
    expect(screen.getByText('缺 key')).toBeTruthy();
    expect(screen.getByText(/53 个模型/)).toBeTruthy();
    expect(screen.getByText(/还没有模型列表/)).toBeTruthy();
  });

  it('明说保存会重排文件，密钥只写进本地 .env', async () => {
    renderPanel();
    await screen.findByText('百炼');
    expect(screen.getByText(/手写注释会丢失/)).toBeTruthy();
    expect(screen.getByText(/只会写进本地/)).toBeTruthy();
  });

  it('探活只读：显示状态与耗时', async () => {
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getAllByRole('button', { name: '探活' })[0]);
    await waitFor(() => expect(checkMock).toHaveBeenCalledWith('dashscope'));
    expect(await screen.findByText(/探活 可达 123ms \/ 3 个/)).toBeTruthy();
  });
});

describe('新增与编辑', () => {
  it('新增时打开表单，并把未保存状态报给外壳', async () => {
    const dirty = renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getByRole('button', { name: '新增网关' }));
    expect(await screen.findByRole('heading', { name: '新增网关' })).toBeTruthy();
    expect(dirty).toHaveBeenCalledWith(true);

    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    await waitFor(() => expect(dirty).toHaveBeenCalledWith(false));
  });

  it('新增默认「直接填密钥」：粘一把密钥就能存，不必先配环境变量（回归）', async () => {
    createMock.mockResolvedValue({
      version: 'v2',
      key_env: 'DEVOPS_AGENT_KEY_WORKBUDDY',
    });
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getByRole('button', { name: '新增网关' }));
    await screen.findByRole('heading', { name: '新增网关' });

    const secret = screen.getByRole('radio', { name: '直接填密钥' }) as HTMLInputElement;
    expect(secret.checked).toBe(true);

    fireEvent.change(document.querySelector('input[pattern]') as HTMLInputElement, {
      target: { value: 'workbuddy' },
    });
    fireEvent.change(screen.getByLabelText('密钥'), {
      target: { value: 'wbk_test-0123456789abcdef0123456789abcdef' },
    });
    // 变量名会明说是哪一个，不让用户去猜
    expect(screen.getByText(/DEVOPS_AGENT_KEY_WORKBUDDY/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '保存到 providers.yaml' }));
    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1));
    expect(createMock.mock.calls[0][0].provider).toMatchObject({
      id: 'workbuddy',
      api_key_ref: 'wbk_test-0123456789abcdef0123456789abcdef',
      api_key_source: 'secret',
    });
    expect(await screen.findByText(/已新增网关 workbuddy/)).toBeTruthy();
  });

  it('粘密钥时自动把来源从「环境变量名」切到「直接填密钥」', async () => {
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getByRole('button', { name: '新增网关' }));
    await screen.findByRole('heading', { name: '新增网关' });

    fireEvent.click(screen.getByRole('radio', { name: '环境变量名' }));
    const envInput = screen.getByLabelText('变量名');
    fireEvent.change(envInput, {
      target: { value: 'wbk_test-0123456789abcdef0123456789abcdef' },
    });

    const secret = screen.getByRole('radio', { name: '直接填密钥' }) as HTMLInputElement;
    expect(secret.checked).toBe(true);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('「测试连接」在保存前就能用，并说清结果（含模型样例）', async () => {
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getByRole('button', { name: '新增网关' }));
    await screen.findByRole('heading', { name: '新增网关' });

    fireEvent.change(screen.getByPlaceholderText(/^https:\/\/…\/v1/), {
      target: { value: 'https://api.rxng.top/v1' },
    });
    fireEvent.change(screen.getByLabelText('密钥'), { target: { value: 'wbk_0123456789abcdef' } });
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));

    await waitFor(() => expect(probeMock).toHaveBeenCalledTimes(1));
    expect(probeMock.mock.calls[0][0]).toMatchObject({
      base_url: 'https://api.rxng.top/v1',
      api_key_source: 'secret',
    });
    expect(await screen.findByRole('status')).toHaveProperty(
      'textContent',
      expect.stringContaining('连接成功 · 42 个模型'),
    );
    expect(createMock).not.toHaveBeenCalled();
  });

  it('探活失败给出可执行的下一步（401 → 换密钥）', async () => {
    probeMock.mockResolvedValue({
      code: 'unauthorized',
      http_status: 401,
      latency_ms: 60,
      total: 0,
      sample: [],
    });
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getByRole('button', { name: '新增网关' }));
    await screen.findByRole('heading', { name: '新增网关' });
    fireEvent.change(screen.getByPlaceholderText(/^https:\/\/…\/v1/), {
      target: { value: 'https://api.rxng.top/v1' },
    });
    fireEvent.change(screen.getByLabelText('密钥'), { target: { value: 'wbk_0123456789abcdef' } });
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));

    expect(await screen.findByText(/密钥被拒（HTTP 401）/)).toBeTruthy();
  });

  it('服务端 409 翻成「文件被别处改过」，不暴露 code', async () => {
    createMock.mockRejectedValue(
      new ApiError('conflict', 409, { code: 'providers_version_conflict' }),
    );
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getByRole('button', { name: '新增网关' }));
    await screen.findByRole('heading', { name: '新增网关' });
    fireEvent.change(document.querySelector('input[pattern]') as HTMLInputElement, {
      target: { value: 'proxy' },
    });
    fireEvent.change(screen.getByLabelText('密钥'), {
      target: { value: 'wbk_0123456789abcdef' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存到 providers.yaml' }));

    expect(await screen.findByText(/文件已被别处改过/)).toBeTruthy();
  });

  it('编辑时带上内容版本号做乐观锁（id 不可改）', async () => {
    updateMock.mockResolvedValue(PROVIDERS);
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getAllByRole('button', { name: '编辑' })[0]);
    const idInput = (await screen.findByDisplayValue('dashscope')) as HTMLInputElement;
    expect(idInput.disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '保存到 providers.yaml' }));
    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
    expect(updateMock.mock.calls[0][1].expected_version).toBe('1f3a9c2b7e04');
  });
});

describe('删除', () => {
  it('删默认网关必须先选接任者，且把接任者一起发出去（A-7）', async () => {
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getAllByRole('button', { name: '删除' })[0]);
    expect(await screen.findByText(/这是默认网关，删除后默认项交给/)).toBeTruthy();
    const picker = (await screen.findByLabelText('接任的默认网关')) as HTMLSelectElement;
    expect(picker.value).toBe('vllm');

    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
    await waitFor(() =>
      expect(deleteMock).toHaveBeenCalledWith('dashscope', '1f3a9c2b7e04', 'vllm'),
    );
  });

  it('删非默认网关不带 reassign', async () => {
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getAllByRole('button', { name: '删除' })[1]);
    expect(await screen.findByText(/文件会立即重写/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith('vllm', '1f3a9c2b7e04', undefined));
  });

  it('取消删除不动文件', async () => {
    renderPanel();
    await screen.findByText('百炼');
    fireEvent.click(screen.getAllByRole('button', { name: '删除' })[1]);
    fireEvent.click(await screen.findByRole('button', { name: '取消' }));
    expect(screen.queryByRole('button', { name: '确认删除' })).toBeNull();
    expect(deleteMock).not.toHaveBeenCalled();
  });
});
