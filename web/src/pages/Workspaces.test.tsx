// @vitest-environment jsdom
/** 工作区页：列表 → 详情 → 新建的交互契约。
 *
 * 这些用例盯的是「界面有没有把能力说清楚」：
 * - 列表按来源区分本地 / Git，进页面默认选中第一条；
 * - 本地新建走目录浏览，选中哪一层就提交哪一层，名称跟着末段自动带出；
 * - Git 新建只发远端地址，分支为空时不下发空串；
 * - 白名单为空时本地入口直接禁用，而不是让人填完表单才收到 400。
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkspaceControl, WorkspaceSummary } from '../types';
import { Workspaces } from './Workspaces';

const listWorkspaces = vi.fn();
const loadControl = vi.fn();
const loadWorkspace = vi.fn();
const createWorkspace = vi.fn();
const archive = vi.fn();
const restore = vi.fn();
const remove = vi.fn();
const browse = vi.fn();
const loadMemory = vi.fn();
const syncSandbox = vi.fn();
const rebuildSandbox = vi.fn();
const loadArtifacts = vi.fn();
const applyArtifact = vi.fn();

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>();
  return {
    ...actual,
    fetchWorkspaces: (...args: unknown[]) => listWorkspaces(...args),
    fetchWorkspaceControl: (...args: unknown[]) => loadControl(...args),
    fetchWorkspace: (...args: unknown[]) => loadWorkspace(...args),
    createWorkspace: (...args: unknown[]) => createWorkspace(...args),
    archiveWorkspace: (...args: unknown[]) => archive(...args),
    restoreWorkspace: (...args: unknown[]) => restore(...args),
    deleteWorkspace: (...args: unknown[]) => remove(...args),
    browseWorkspaceDirs: (...args: unknown[]) => browse(...args),
    fetchWorkspaceMemory: (...args: unknown[]) => loadMemory(...args),
    syncWorkspaceSandbox: (...args: unknown[]) => syncSandbox(...args),
    rebuildWorkspaceSandbox: (...args: unknown[]) => rebuildSandbox(...args),
    fetchWorkspaceArtifacts: (...args: unknown[]) => loadArtifacts(...args),
    applyWorkspaceArtifact: (...args: unknown[]) => applyArtifact(...args),
  };
});

const CONTROL: WorkspaceControl = {
  enabled: true,
  allow_local_import: true,
  allow_git_import: true,
  allowed_local_roots: ['/srv/code'],
  git_available: true,
  max_workspaces: 10,
  default_profile: 'workspace',
};

const LOCAL: WorkspaceSummary = {
  id: 'ws-local',
  name: 'webpanel',
  owner: 'local',
  root_path: '/srv/code/webpanel',
  default_profile: 'workspace',
  status: 'active',
  created_at: '2026-11-01T08:00:00Z',
  updated_at: '2026-11-28T06:00:00Z',
  archived_at: null,
  source: 'local',
  managed: false,
  remote_url: '',
  branch: 'main',
  base_commit: 'abc1234567',
  detected_git: true,
  session_count: 4,
  long_term_count: 12,
};

const GIT: WorkspaceSummary = {
  ...LOCAL,
  id: 'ws-git',
  name: 'devops-agent',
  root_path: '/srv/managed/devops-agent',
  source: 'git',
  managed: true,
  remote_url: 'https://github.com/acme/devops-agent.git',
  branch: 'main',
  session_count: 0,
  long_term_count: 2,
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Workspaces />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  // jsdom 31 还没有 HTMLDialogElement.showModal/close：补最小实现，让「取消」走 close 事件。
  HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
    this.removeAttribute('open');
    this.dispatchEvent(new Event('close'));
  };
  loadControl.mockResolvedValue(CONTROL);
  listWorkspaces.mockResolvedValue({ items: [LOCAL, GIT] });
  loadWorkspace.mockImplementation((id: string) =>
    Promise.resolve(id === GIT.id ? GIT : LOCAL),
  );
  browse.mockImplementation((path: string) =>
    Promise.resolve(
      path === '/srv/code/repo-a'
        ? { root: '/srv/code/repo-a', items: [], parent: '/srv/code', roots: ['/srv/code'] }
        : {
            root: '/srv/code',
            items: [{ name: 'repo-a', path: '/srv/code/repo-a' }],
            parent: null,
            roots: ['/srv/code'],
          },
    ),
  );
  createWorkspace.mockResolvedValue(GIT);
  loadMemory.mockResolvedValue({
    workspace_id: LOCAL.id,
    scope: 'workspace',
    scope_id: `workspace:${LOCAL.id}`,
    items: [
      {
        id: 7,
        kind: 'decision',
        text: '时间一律按 UTC 存、展示时转本地时区',
        hits: 3,
        created_at: '2026-11-20T08:00:00Z',
      },
    ],
    total: 12,
    limit: 5,
    offset: 0,
  });
  syncSandbox.mockResolvedValue({ path: '/artifacts/manual.patch', bytes: 10, truncated: false, committed: true });
  rebuildSandbox.mockResolvedValue({ rebuilt: true, sandbox_id: 'sbx-2', state: 'lost' });
  loadArtifacts.mockResolvedValue({ items: [] });
  applyArtifact.mockResolvedValue({ name: 'manual.patch', applied: true, bytes: 10 });
  archive.mockResolvedValue({ ...LOCAL, status: 'archived' });
  restore.mockResolvedValue(LOCAL);
  remove.mockResolvedValue(undefined);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('工作区页', () => {
  it('列表区分本地与 Git，进页面默认选中第一条', async () => {
    renderPage();
    expect(await screen.findByText('原地引用 · 4 个会话')).toBeTruthy();
    expect(screen.getByText('受管克隆 · main · 0 个会话')).toBeTruthy();
    await waitFor(() => expect(loadWorkspace).toHaveBeenCalledWith(LOCAL.id));
    expect(await screen.findByRole('heading', { name: /webpanel/ })).toBeTruthy();
    expect(await screen.findByText('时间一律按 UTC 存、展示时转本地时区')).toBeTruthy();
    expect(screen.getByText('决策')).toBeTruthy();
    expect(screen.getByText('最近 1 条 / 共 12 条')).toBeTruthy();
  });

  it('本地新建：选中子目录后提交该路径，名称自动带出', async () => {
    renderPage();
    await screen.findByText('原地引用 · 4 个会话');
    fireEvent.click(screen.getByTitle('新建工作区'));
    expect(await screen.findByRole('heading', { name: '新建工作区' })).toBeTruthy();
    // 选择器落到第一个白名单根
    await screen.findByText('/srv/code');
    const path = document.querySelector<HTMLInputElement>('#wsp-path');
    expect(path?.value).toBe('/srv/code');
    // 初始名称由白名单根末段带出
    expect(screen.getByLabelText<HTMLInputElement>('名称').value).toBe('code');
    // 进入子目录
    fireEvent.click(await screen.findByText('repo-a'));
    await waitFor(() =>
      expect(document.querySelector<HTMLInputElement>('#wsp-path')?.value).toBe(
        '/srv/code/repo-a',
      ),
    );
    expect(screen.getByLabelText<HTMLInputElement>('名称').value).toBe('repo-a');
    fireEvent.click(screen.getByText('添加工作区'));
    await waitFor(() =>
      expect(createWorkspace).toHaveBeenCalledWith({
        name: 'repo-a',
        // 默认「工作树」：不在用户检出上乱改，见 workspace/creation.py
        source: { kind: 'local', path: '/srv/code/repo-a', mode: 'worktree', branch: undefined },
      }),
    );
  });

  it('本地新建：改选「原地引用」时按 in_place 提交', async () => {
    renderPage();
    await screen.findByText('原地引用 · 4 个会话');
    fireEvent.click(screen.getByTitle('新建工作区'));
    const path = await waitFor(() => {
      const found = document.querySelector<HTMLInputElement>('#wsp-path');
      if (!found?.value) throw new Error('路径还没带出');
      return found;
    });
    expect(path.value).toBe('/srv/code');
    fireEvent.click(screen.getByText('原地引用', { selector: '.wsp-landing-title' }));
    fireEvent.click(screen.getByText('添加工作区'));
    await waitFor(() =>
      expect(createWorkspace).toHaveBeenCalledWith({
        name: 'code',
        source: { kind: 'local', path: '/srv/code', mode: 'in_place', branch: undefined },
      }),
    );
  });

  it('Git 新建：URL 带出仓库名，分支写进请求', async () => {
    listWorkspaces.mockResolvedValue({ items: [] });
    renderPage();
    fireEvent.click(await screen.findByText('Git 地址'));
    fireEvent.change(await screen.findByLabelText('Git 地址'), {
      target: { value: 'https://github.com/acme/demo.git' },
    });
    fireEvent.change(screen.getByLabelText('分支'), { target: { value: 'release/1.0' } });
    expect(screen.getByLabelText<HTMLInputElement>('名称').value).toBe('demo');
    fireEvent.click(screen.getByText('克隆并添加'));
    await waitFor(() =>
      expect(createWorkspace).toHaveBeenCalledWith({
        name: 'demo',
        source: {
          kind: 'git',
          url: 'https://github.com/acme/demo.git',
          branch: 'release/1.0',
          credential_ref: undefined,
        },
      }),
    );
  });

  it('白名单为空：本地入口禁用并指向设置页', async () => {
    listWorkspaces.mockResolvedValue({ items: [] });
    loadControl.mockResolvedValue({ ...CONTROL, allowed_local_roots: [] });
    renderPage();
    const localOption = (await screen.findByText('本地目录')).closest('button');
    await waitFor(() => expect(localOption?.disabled).toBe(true));
    expect(screen.getByText('需要先在设置里配置白名单')).toBeTruthy();
    const link = screen.getByText('「设置 · 工作区」').closest('a');
    expect(link?.getAttribute('href')).toBe('/?tab=settings&domain=workspace');
  });

  it('对话框里来源可以来回切：Git 仓库 → 本地目录', async () => {
    renderPage();
    await screen.findByText('原地引用 · 4 个会话');
    fireEvent.click(screen.getByTitle('新建工作区'));
    // 白名单已配置，默认就落在本地
    expect(document.querySelector('#wsp-path')).toBeTruthy();
    fireEvent.click(screen.getByText('Git 仓库', { selector: '.wsp-kind-title' }));
    expect(document.querySelector('#wsp-path')).toBeNull();
    expect(screen.getByLabelText('Git 地址')).toBeTruthy();
    // 切回来：这条是「选了 Git 之后还想选本地」的唯一出路
    fireEvent.click(screen.getByText('本地目录', { selector: '.wsp-kind-title' }));
    expect(document.querySelector('#wsp-path')).toBeTruthy();
    expect(document.querySelector('#wsp-url')).toBeNull();
  });

  it('本地与 Git 来源同时可用：不再因为部署是远端沙箱就禁用本地目录', async () => {
    renderPage();
    await screen.findByText('原地引用 · 4 个会话');
    fireEvent.click(screen.getByTitle('新建工作区'));
    const [localRadio, gitRadio] = screen.getAllByRole('radio') as HTMLInputElement[];
    expect(localRadio.disabled).toBe(false);
    expect(gitRadio.disabled).toBe(false);
    expect(screen.getByText(/两者可同时使用/)).toBeTruthy();
  });

  it('白名单为空：对话框里说清为什么不能选本地，并给出去处', async () => {
    loadControl.mockResolvedValue({ ...CONTROL, allowed_local_roots: [] });
    renderPage();
    await screen.findByText('原地引用 · 4 个会话');
    fireEvent.click(screen.getByTitle('新建工作区'));
    const [localRadio, gitRadio] = screen.getAllByRole('radio') as HTMLInputElement[];
    expect(localRadio.disabled).toBe(true);
    // 禁用时默认落到 Git，用户至少还能用另一种来源
    expect(gitRadio.checked).toBe(true);
    // 原因必须当场可见：说明原先挂在「已选本地」的分支里，而那是进不去的分支
    const notice = document.getElementById('wsp-source-blocked');
    expect(notice?.textContent).toContain('还没有配置本地目录白名单');
    expect(notice?.getAttribute('role')).toBe('status');
    expect(localRadio.closest('fieldset')?.getAttribute('aria-describedby')).toBe('wsp-source-blocked');
    expect(screen.getByText('去「设置 · 工作区」添加').closest('a')?.getAttribute('href')).toBe(
      '/?tab=settings&domain=workspace',
    );
  });

  it('归档调用后从活跃列表消失', async () => {
    renderPage();
    await screen.findByText('原地引用 · 4 个会话');
    await screen.findByRole('heading', { name: /webpanel/ });
    listWorkspaces.mockResolvedValue({ items: [GIT] });
    fireEvent.click(screen.getByText('归档'));
    await waitFor(() => expect(archive).toHaveBeenCalledWith(LOCAL.id));
    await waitFor(() => expect(screen.queryByText('webpanel')).toBeNull());
  });

  it('远端沙箱：显示执行沙箱卡片与沙箱内仓库路径，而不是宿主路径当执行目录', async () => {
    loadWorkspace.mockResolvedValue({
      ...LOCAL,
      execution: { mode: 'opensandbox', binding: true },
      sandbox: {
        state: 'ready',
        bound: true,
        sandbox_id: 'sbx-1',
        image: 'devops/sandbox:1',
        epoch: 1,
        bind_key: LOCAL.id,
        repo_path: '/workspace/repo',
        seeded_at: '2026-11-20T08:00:00Z',
        last_sync_at: null,
        error_code: '',
      },
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: '执行沙箱' })).toBeTruthy();
    expect(screen.getByText('/workspace/repo')).toBeTruthy();
    expect(screen.getByText('就绪')).toBeTruthy();
    // 文案必须说清「模型看不到这个宿主目录」，否则用户会以为改的是这里
    expect(screen.getByText(/远端沙箱里执行/)).toBeTruthy();
    expect(screen.getByText(/宿主目录只在 seed 与回灌时用到/)).toBeTruthy();
  });

  it('回灌补丁：列出补丁并可应用，截断的补丁禁用应用', async () => {
    loadArtifacts.mockResolvedValue({
      items: [
        {
          name: 'manual-s1-20260101.patch',
          bytes: 2048,
          modified_at: '2026-11-20T08:00:00Z',
          partial: false,
        },
        {
          name: 'run_end-s2-20260102.patch.partial',
          bytes: 512,
          modified_at: '2026-11-21T08:00:00Z',
          partial: true,
        },
      ],
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: '回灌补丁' })).toBeTruthy();
    expect(await screen.findByText('manual-s1-20260101.patch')).toBeTruthy();
    expect(screen.getByText('已截断')).toBeTruthy();
    // 只有完整补丁有「应用」按钮：截断的 apply 必然失败，不该给用户一个会失败的入口
    const applyButtons = screen.getAllByRole('button', { name: '应用' });
    expect(applyButtons).toHaveLength(1);
  });

  it('回灌补丁：应用前先确认，确认后调后端并提示结果', async () => {
    loadArtifacts.mockResolvedValue({
      items: [
        {
          name: 'manual-s1-20260101.patch',
          bytes: 2048,
          modified_at: '2026-11-20T08:00:00Z',
          partial: false,
        },
      ],
    });
    renderPage();
    await screen.findByRole('heading', { name: '回灌补丁' });
    fireEvent.click((await screen.findAllByRole('button', { name: '应用' }))[0]);
    // 确认框：应用会改用户工作树，必须先问
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByRole('heading', { name: '把这个补丁应用到工作区？' }),
    ).toBeTruthy();
    expect(applyArtifact).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: '应用' }));
    await waitFor(() => expect(applyArtifact).toHaveBeenCalledWith(LOCAL.id, 'manual-s1-20260101.patch'));
  });

  it('远端沙箱：同步改动只发一个带 reason 的请求，成功后刷新详情', async () => {
    loadWorkspace.mockResolvedValue({
      ...LOCAL,
      execution: { mode: 'opensandbox', binding: true },
      sandbox: {
        state: 'ready',
        bound: true,
        sandbox_id: 'sbx-1',
        image: 'devops/sandbox:1',
        epoch: 0,
        bind_key: LOCAL.id,
        repo_path: '/workspace/repo',
        seeded_at: null,
        last_sync_at: null,
        error_code: '',
      },
    });
    renderPage();
    fireEvent.click(await screen.findByText('同步改动'));
    await waitFor(() =>
      expect(syncSandbox).toHaveBeenCalledWith(LOCAL.id, { reason: 'manual' }),
    );
  });

  it('本地部署不显示执行沙箱卡片：那不是「没建好」，而是这个部署没有沙箱', async () => {
    renderPage();
    await screen.findByRole('heading', { name: /webpanel/ });
    expect(screen.queryByRole('heading', { name: '执行沙箱' })).toBeNull();
  });

  it('沙箱进入 lost 时卡片显示「已回收」，并给出重建入口', async () => {
    loadWorkspace.mockResolvedValue({
      ...LOCAL,
      execution: { mode: 'opensandbox', binding: true },
      sandbox: {
        state: 'lost',
        bound: true,
        sandbox_id: '',
        image: 'devops/sandbox:1',
        epoch: 2,
        bind_key: LOCAL.id,
        repo_path: '/workspace/repo',
        seeded_at: null,
        last_sync_at: null,
        error_code: 'sandbox_lost',
      },
    });
    renderPage();
    expect(await screen.findByText('已回收')).toBeTruthy();
    expect(screen.getByText(/上一次操作失败：sandbox_lost/)).toBeTruthy();
    fireEvent.click(screen.getByText('重建沙箱'));
    await waitFor(() => expect(rebuildSandbox).toHaveBeenCalledWith(LOCAL.id));
  });
});
