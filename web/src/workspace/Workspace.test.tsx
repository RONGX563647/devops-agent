// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Run } from '../types';
import { groupOf, toSessionTitle } from './SessionSidebar';
import { aggregateSessions } from './sidebar-sessions';
import { Workspace, modeOf, parseTab } from './Workspace';

function makeRun(
  id: number,
  sessionId: string,
  status: Run['status'] = 'success',
  startedAt = `2026-11-23T10:00:${String(id).padStart(2, '0')}`,
  input = 'q',
): Run {
  return {
    id,
    session_id: sessionId,
    domain: 'delivery',
    status,
    input,
    output: 'a',
    started_at: startedAt,
    ended_at: null,
    duration_ms: 100,
    model: 'qwen',
    total_tokens: 10,
    health_score: 80,
    input_tokens: 5,
    output_tokens: 5,
  };
}

const CONTROL = {
  enabled: true,
  allow_local_import: true,
  allow_git_import: false,
  allowed_local_roots: ['/code'],
  git_available: false,
  max_workspaces: 20,
  default_profile: 'workspace',
};

function sessionItem(
  id: string,
  title: string,
  lastAt = '2026-11-28T10:00:01',
  extra: Record<string, unknown> = {},
) {
  return {
    session_id: id,
    title,
    last_at: lastAt,
    run_count: 1,
    failed_count: 0,
    bound_at: '2026-11-26T09:00:00',
    bound_by: 'local',
    archived_at: '',
    ...extra,
  };
}

function defaultBoard() {
  return {
    items: [
      {
        id: 'ws_a',
        name: 'webpanel',
        root_path: '/code/webpanel',
        status: 'active',
        session_count: 2,
        sessions: [
          sessionItem('s-one', '会话一的第一个问题'),
          sessionItem('s-two', '会话二的问题', '2026-11-22T09:00:00'),
        ],
      },
    ],
    unbound: [],
  };
}

function defaultWorkspace() {
  return {
    id: 'ws_a',
    name: 'webpanel',
    owner: 'local',
    root_path: '/code/webpanel',
    default_profile: 'workspace',
    status: 'active',
    created_at: '2026-11-20T09:00:00+00:00',
    updated_at: '2026-11-20T09:00:00+00:00',
    archived_at: null,
    source: 'local',
    managed: false,
    remote_url: '',
    branch: '',
    base_commit: '',
    detected_git: false,
    session_count: 2,
    long_term_count: 0,
  };
}

/** 工作区视图会真的挂载观测页，给它们最小可渲染的数据形状。 */
function metricsDefault(url: string): unknown {
  if (url.includes('/api/metrics/summary')) {
    return {
      total_runs: 0,
      success_count: 0,
      failed_count: 0,
      success_rate: 0,
      avg_health_score: null,
      p95_duration_ms: null,
      token_proxy: 0,
      total_input_tokens: 0,
      total_output_tokens: 0,
      tool_call_count: 0,
      tool_failed_count: 0,
    };
  }
  if (url.includes('/api/metrics/health')) {
    return {
      version: 'v2',
      runs: 0,
      scored: 0,
      avg_score: null,
      p50: null,
      p90: null,
      distribution: [],
      grades: {},
      dimensions: {},
      deficits: [],
      weights: {},
      coverage_avg: null,
      confidence_avg: null,
    };
  }
  if (url.includes('/api/metrics/breakdown')) {
    return {
      version: 'v2',
      outcome: { total: 0, success: 0, failed: 0, running: 0 },
      tool: { calls: 0, failed: 0, failure_rate: null },
      permission: { decisions: 0, denied: 0, deny_rate: null },
      model: { calls: 0, tokens: 0, avg_tokens_per_call: null },
      tokens: { input: 0, output: 0, cache_hit: 0, cache_hit_rate: null, cache_recorded: false },
      failures: [],
    };
  }
  if (url.includes('/api/metrics/cost')) {
    return {
      currency: 'CNY',
      unit_tokens: 1_000_000,
      priced_models: 0,
      unpriced_models: 0,
      total_cost: null,
      models: [],
      ttft: { avg: null, p95: null, samples: 0 },
      model_ms: { avg: null, p95: null, samples: 0 },
      tool_ms: { avg: null, p95: null, samples: 0 },
    };
  }
  return [];
}

interface ApiPayload {
  runs?: Run[];
  board?: unknown;
  control?: unknown;
  session?: unknown;
}

function mockApi(payload: ApiPayload = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    let body: unknown = { items: payload.runs ?? [], total: 0, limit: 200, offset: 0 };
    if (url.includes('/api/workspaces/control')) body = payload.control ?? CONTROL;
    else if (url.includes('/api/workspaces?status=')) body = { items: [defaultWorkspace()] };
    else if (/\/api\/workspaces\/sessions\/[^?]+/.test(url)) {
      body = payload.session ?? sessionItem('s-one', '会话一的第一个问题');
    } else if (url.endsWith('/api/workspaces/ws_a')) body = defaultWorkspace();
    else if (url.includes('/api/workspaces/ws_a/memory')) body = { items: [] };
    else if (url.includes('/api/workspaces/ws_a/sessions')) body = { items: [] };
    else if (url.includes('/api/metrics/')) body = metricsDefault(url);
    else if (url.includes('/api/workspaces/sessions')) body = payload.board ?? defaultBoard();
    // init 只用于让 mock.calls 推成 [input, init?]：断言里要读 method 与 body
    void init;
    return { ok: true, body: null, json: async () => body };
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

/** 侧栏作用域：轨迹刻度条的按钮也用会话标题做 aria-label，全局查询会撞车。 */
function sidebar() {
  return within(screen.getByRole('navigation', { name: '工作区与会话' }));
}

function renderWorkspace(entry = '/?tab=chat') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[entry]}>
        <Workspace />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  mockApi({
    runs: [
      makeRun(1, 's-one', 'success', '2026-11-23T10:00:01', '会话一的第一个问题'),
      makeRun(2, 's-one', 'failed', '2026-11-23T10:00:02', '后续的短问题'),
      makeRun(3, 's-two', 'success', '2026-11-22T09:00:00', '会话二的问题'),
    ],
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('parseTab', () => {
  it('按视图模式各认各的合法 key，非法与空值回退到该模式的默认视图', () => {
    expect(parseTab('trace')).toBe('trace');
    expect(parseTab('capability')).toBe('capability');
    expect(parseTab('metrics')).toBe('chat');
    expect(parseTab(null)).toBe('chat');
    expect(parseTab('metrics', 'workspace')).toBe('metrics');
    expect(parseTab('trace', 'workspace')).toBe('overview');
    expect(parseTab('capability', 'workspace')).toBe('overview');
    expect(parseTab('bogus', 'workspace')).toBe('overview');
    expect(parseTab(null, 'workspace')).toBe('overview');
  });
});

describe('modeOf', () => {
  it('有会话看会话；有工作区或工作区专属深链看工作区', () => {
    expect(modeOf('s-one', null, 'chat')).toBe('session');
    expect(modeOf('s-one', 'ws_a', 'chat')).toBe('session');
    expect(modeOf(null, 'ws_a', null)).toBe('workspace');
    expect(modeOf(null, null, 'metrics')).toBe('workspace');
    expect(modeOf(null, null, 'settings')).toBe('workspace');
    expect(modeOf(null, null, 'chat')).toBe('session');
    expect(modeOf(null, null, null)).toBe('session');
  });
});

describe('toSessionTitle', () => {
  it('压成单行并按长度截断', () => {
    expect(toSessionTitle('  多行\n输入  ')).toBe('多行 输入');
    expect(toSessionTitle('一二三四五六七八九十一二三四五六七八九十超出部分')).toBe(
      '一二三四五六七八九十一二三四五六七八九十…',
    );
    expect(toSessionTitle('   ')).toBe('未命名会话');
  });
});

describe('groupOf', () => {
  const now = new Date(2026, 10, 23, 12, 0, 0);

  it('按本地日界分今天/昨天/更早', () => {
    expect(groupOf(new Date(2026, 10, 23, 8, 0, 0).toISOString(), now)).toBe('今天');
    expect(groupOf(new Date(2026, 10, 22, 23, 0, 0).toISOString(), now)).toBe('昨天');
    expect(groupOf(new Date(2026, 10, 20, 10, 0, 0).toISOString(), now)).toBe('更早');
    expect(groupOf('bad', now)).toBe('更早');
  });
});

describe('aggregateSessions', () => {
  it('按 session_id 聚合、统计失败数并按最新时间排序', () => {
    const sessions = aggregateSessions([
      makeRun(1, 's-one'),
      makeRun(2, 's-one', 'failed'),
      makeRun(3, 's-two', 'success', '2026-11-22T09:00:00'),
    ]);
    expect(sessions).toHaveLength(2);
    expect(sessions[0].id).toBe('s-one');
    expect(sessions[0].runCount).toBe(2);
    expect(sessions[0].failedCount).toBe(1);
    expect(sessions[1].id).toBe('s-two');
  });

  it('标题取最早一条用户输入，不被后续短问题覆盖', () => {
    const sessions = aggregateSessions([
      makeRun(1, 's-one', 'success', '2026-11-23T10:00:01', '会话主题：CI 流水线为什么失败'),
      makeRun(2, 's-one', 'success', '2026-11-23T10:05:00', '继续'),
    ]);
    expect(sessions[0].title).toBe('会话主题：CI 流水线为什么失败');
  });
});

describe('左侧工作区面板', () => {
  it('工作区底下挂会话，列表里没有「新会话」入口', async () => {
    renderWorkspace('/?session=s-one');

    expect(await screen.findByRole('button', { name: 'webpanel' })).toBeTruthy();
    expect(sidebar().getByRole('button', { name: /^会话一的第一个问题/ })).toBeTruthy();
    expect(screen.queryByText('全部会话')).toBeNull();
  });

  it('点工作区里的 + 才开新会话：先出现草稿行，对话区可以输入', async () => {
    renderWorkspace();

    fireEvent.click(await screen.findByRole('button', { name: /在「webpanel」中新建会话/ }));

    // 草稿行只存在于界面：标题是「新会话」，右侧标「未发送」
    expect(sidebar().getByRole('button', { name: /^新会话/ })).toBeTruthy();
    expect(sidebar().getByText('未发送')).toBeTruthy();
    expect(screen.getByRole('heading', { name: '开始一次会话' })).toBeTruthy();
    expect(
      (screen.getByRole('textbox', { name: '用户输入' }) as HTMLTextAreaElement).disabled,
    ).toBe(false);
  });

  it('没有选中工作区时对话区要求先选工作区，输入框禁用', async () => {
    renderWorkspace();
    expect(await screen.findByRole('heading', { name: '先选择一个工作区' })).toBeTruthy();
    expect(
      (screen.getByRole('textbox', { name: '用户输入' }) as HTMLTextAreaElement).disabled,
    ).toBe(true);
  });

  it('工作区行可折叠：箭头管收放，名字管选中', async () => {
    renderWorkspace('/?session=s-one');
    const toggle = await screen.findByRole('button', { name: '折叠工作区「webpanel」' });
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(toggle);
    expect(sidebar().queryByRole('button', { name: /^会话一的第一个问题/ })).toBeNull();
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
  });

  it('工作区菜单可以改名，提交后发 PATCH', async () => {
    const fetchMock = mockApi({ runs: [] });
    renderWorkspace('/?session=s-one');

    fireEvent.click(await screen.findByRole('button', { name: '「webpanel」的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '重命名' }));

    const input = screen.getByRole('textbox', { name: '重命名工作区「webpanel」' });
    fireEvent.change(input, { target: { value: '新名字' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await vi.waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) =>
        String(url).includes('/api/workspaces/ws_a'),
      );
      expect(call).toBeTruthy();
      expect((call![1] as RequestInit).method).toBe('PATCH');
      expect(JSON.parse(String((call![1] as RequestInit).body))).toEqual({ name: '新名字' });
    });
  });

  it('工作区菜单可以归档', async () => {
    const fetchMock = mockApi({ runs: [] });
    renderWorkspace('/?session=s-one');

    fireEvent.click(await screen.findByRole('button', { name: '「webpanel」的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '归档工作区' }));

    await vi.waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) =>
        String(url).includes('/api/workspaces/ws_a/archive'),
      );
      expect(call).toBeTruthy();
    });
  });

  it('会话菜单可以改名与归档', async () => {
    const fetchMock = mockApi({ runs: [] });
    renderWorkspace('/?session=s-one');

    fireEvent.click(
      await screen.findByRole('button', { name: '「会话一的第一个问题」的更多操作' }),
    );
    fireEvent.click(screen.getByRole('menuitem', { name: '重命名' }));
    const input = screen.getByRole('textbox', { name: '重命名会话「会话一的第一个问题」' });
    fireEvent.change(input, { target: { value: 'CI 排查' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await vi.waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([url, init]) =>
          String(url).includes('/api/workspaces/sessions/s-one') &&
          (init as RequestInit | undefined)?.method === 'PATCH',
      );
      expect(JSON.parse(String((call![1] as RequestInit).body))).toEqual({ title: 'CI 排查' });
    });

    fireEvent.click(screen.getByRole('button', { name: '「会话一的第一个问题」的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '归档会话' }));
    await vi.waitFor(() => {
      const calls = fetchMock.mock.calls.filter(
        ([url, init]) =>
          String(url).includes('/api/workspaces/sessions/s-one') &&
          (init as RequestInit | undefined)?.method === 'PATCH',
      );
      expect(JSON.parse(String((calls.at(-1)![1] as RequestInit).body))).toEqual({
        archived: true,
      });
    });
  });

  it('搜索图标展开输入框并按标题过滤会话', async () => {
    renderWorkspace('/?session=s-one');
    await screen.findByRole('button', { name: 'webpanel' });

    fireEvent.click(screen.getByRole('button', { name: '搜索会话' }));
    fireEvent.change(screen.getByRole('searchbox', { name: '搜索会话' }), {
      target: { value: '会话二' },
    });
    expect(sidebar().queryByRole('button', { name: /^会话一的第一个问题/ })).toBeNull();
    expect(sidebar().getByRole('button', { name: /^会话二的问题/ })).toBeTruthy();
  });

  it('未归属的老会话默认收起，点开关才展开', async () => {
    const board = defaultBoard();
    mockApi({ runs: [], board: { ...board, unbound: [sessionItem('loose', '历史会话')] } });
    renderWorkspace('/?session=s-one');

    const toggle = await screen.findByRole('button', { name: /未归属会话/ });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(sidebar().queryByText('历史会话')).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(sidebar().getByText('历史会话')).toBeTruthy();
  });

  it('左栏 + 直接打开新建工作区对话框', async () => {
    mockApi({ runs: [], board: { items: [], unbound: [] } });
    renderWorkspace();
    const trigger = await screen.findByRole('button', { name: '新建工作区' });
    // 能力自述没回来之前按钮是禁用的：点它不会开对话框，先等它可用。
    await vi.waitFor(() => expect(trigger.hasAttribute('disabled')).toBe(false));
    fireEvent.click(trigger);
    expect(await screen.findByRole('heading', { name: '新建工作区' })).toBeTruthy();
  });

  it('工作区接口不存在时（404）不显示分组，回落到只读会话列表', async () => {
    const run = makeRun(1, 's-one', 'success', '2026-11-28T10:00:01', '会话一的第一个问题');
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input).includes('/api/workspaces')) {
          // 老后端：路由不存在。只有这种失败才该降级成「只读」。
          return { ok: false, status: 404, body: null, json: async () => ({}) };
        }
        return {
          ok: true,
          status: 200,
          body: null,
          json: async () => ({ items: [run], total: 1, limit: 200, offset: 0 }),
        };
      }),
    );
    renderWorkspace();
    expect(await screen.findByRole('button', { name: /^会话一的第一个问题/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '新建工作区' })).toBeNull();
    expect(screen.getByText(/只读会话列表/)).toBeTruthy();
    // 接口不存在重试一万次也不会变，不给假按钮。
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
  });

  it('会话分组取不到时不谎称「还没有工作区」', async () => {
    const fetchMock = mockApi({ runs: [] });
    const healthy = fetchMock.getMockImplementation();
    fetchMock.mockImplementation(async (input, init) => {
      if (String(input).includes('/api/workspaces/sessions?')) {
        return {
          ok: false,
          status: 500,
          headers: { get: () => 'application/json' },
          body: null,
          json: async () => ({ detail: 'boom' }),
        };
      }
      return healthy!(input, init);
    });

    renderWorkspace();

    expect(await screen.findByText(/会话分组加载失败/, {}, { timeout: 3000 })).toBeTruthy();
    // 「确实一个工作区都没有」与「这次没取到」是两件事，不能混成同一句话。
    expect(screen.queryByText(/还没有工作区/)).toBeNull();
  });

  it('连不上后端时说清原因，不谎称「只读会话列表」', async () => {
    // fetch 自身失败：后端没起 / 代理断开。没有状态码，与「接口不存在」不是一回事。
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch');
      }),
    );
    renderWorkspace();

    const alert = await screen.findByRole('alert', {}, { timeout: 3000 });
    expect(alert.textContent).toMatch(/连不上后端/);
    expect(screen.queryByText(/只读会话列表/)).toBeNull();
    expect(screen.getByRole('button', { name: '重试' })).toBeTruthy();
    // 主区空态同样不能改口说「还没有工作区」。
    expect(screen.getByText(/没取到工作区列表/)).toBeTruthy();
  });

  it('后端回来后点「重试」即可恢复，不必刷新整页', async () => {
    const run = makeRun(1, 's-one', 'success', '2026-11-28T10:00:01', '会话一的第一个问题');
    const fetchMock = mockApi({ runs: [run] });
    const healthy = fetchMock.getMockImplementation();
    let down = true;
    fetchMock.mockImplementation(async (input, init) => {
      if (down) throw new TypeError('Failed to fetch');
      return healthy!(input, init);
    });

    renderWorkspace();
    const retry = await screen.findByRole('button', { name: '重试' }, { timeout: 3000 });

    down = false;
    fireEvent.click(retry);

    expect(await screen.findByRole('button', { name: /^会话一的第一个问题/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
    expect(screen.queryByText(/只读会话列表/)).toBeNull();
  });
});

describe('新建会话入口', () => {
  it('顶栏「新建会话」选择工作区后进入草稿并启用输入框', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: '新建会话' }));
    fireEvent.click(
      await screen.findByRole('button', { name: '在「webpanel」开始新会话' }),
    );

    expect(sidebar().getByRole('button', { name: /^新会话/ })).toBeTruthy();
    expect((screen.getByRole('textbox', { name: '用户输入' }) as HTMLTextAreaElement).disabled).toBe(
      false,
    );
  });

  it('空态直接列出可选工作区，点一下就开始', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: /开始 →/ }));

    expect(sidebar().getByText('未发送')).toBeTruthy();
  });
});

describe('侧栏宽度', () => {
  it('键盘可调宽侧栏，并把结果写入本地存储', async () => {
    renderWorkspace('/?session=s-one');
    const handle = await screen.findByRole('separator', { name: '调整侧边栏宽度' });
    expect(handle.getAttribute('aria-valuenow')).toBe('296');

    fireEvent.keyDown(handle, { key: 'ArrowRight' });
    expect(handle.getAttribute('aria-valuenow')).toBe('312');
    expect((screen.getByRole('complementary') as HTMLElement).style.width).toBe('312px');
    expect(localStorage.getItem('devops-agent:sidebar-width')).toBe('312');

    fireEvent.keyDown(handle, { key: 'Home' });
    expect(handle.getAttribute('aria-valuenow')).toBe('200');
    fireEvent.keyDown(handle, { key: 'End' });
    expect(handle.getAttribute('aria-valuenow')).toBe('560');
  });

  it('重新打开时沿用上次保存的宽度', async () => {
    localStorage.setItem('devops-agent:sidebar-width', '340');
    renderWorkspace('/?session=s-one');
    const handle = await screen.findByRole('separator', { name: '调整侧边栏宽度' });
    expect(handle.getAttribute('aria-valuenow')).toBe('340');
    expect((screen.getByRole('complementary') as HTMLElement).style.width).toBe('340px');
  });

  it('拖拽手柄按水平位移改变宽度', async () => {
    renderWorkspace('/?session=s-one');
    const handle = await screen.findByRole('separator', { name: '调整侧边栏宽度' });
    fireEvent.pointerDown(handle, { button: 0, pointerId: 1, clientX: 300 });
    fireEvent.pointerMove(handle, { pointerId: 1, clientX: 360 });
    fireEvent.pointerUp(handle, { pointerId: 1, clientX: 360 });

    expect(handle.getAttribute('aria-valuenow')).toBe('356');
    expect(localStorage.getItem('devops-agent:sidebar-width')).toBe('356');
  });

  it('双击手柄恢复默认宽度', async () => {
    localStorage.setItem('devops-agent:sidebar-width', '420');
    renderWorkspace('/?session=s-one');
    const handle = await screen.findByRole('separator', { name: '调整侧边栏宽度' });
    fireEvent.doubleClick(handle);

    expect(handle.getAttribute('aria-valuenow')).toBe('296');
    expect(localStorage.getItem('devops-agent:sidebar-width')).toBe('296');
  });
});

describe('Workspace', () => {
  it('未选会话/工作区时只显示会话级三个视图', () => {
    renderWorkspace();
    const nav = screen.getByRole('navigation', { name: '会话视图' });
    expect(within(nav).getAllByRole('link')).toHaveLength(3);
    expect(within(nav).getByRole('link', { name: '对话' }).getAttribute('aria-current')).toBe(
      'page',
    );
    expect(within(nav).getByRole('link', { name: '能力' })).toBeTruthy();
    expect(within(nav).queryByRole('link', { name: '密钥' })).toBeNull();
    expect(within(nav).queryByRole('link', { name: '设置' })).toBeNull();
  });

  it('点工作区名切到工作区视图：默认「详情」并显示观测与配置入口', async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: 'webpanel' }));

    const nav = await screen.findByRole('navigation', { name: '工作区视图' });
    expect(within(nav).getByRole('link', { name: '详情' }).getAttribute('aria-current')).toBe(
      'page',
    );
    for (const label of ['指标', '质量', '成本', '密钥', '设置']) {
      expect(within(nav).getByRole('link', { name: label })).toBeTruthy();
    }
    expect(within(nav).queryByRole('link', { name: '对话' })).toBeNull();
    // 顶栏标题切到工作区名（详情页里也有同名标题，按 selector 限定顶栏）
    expect(await screen.findByText('webpanel', { selector: '.workspace-title' })).toBeTruthy();
  });

  it('工作区视图把 workspace_id 传给观测接口', async () => {
    const fetchMock = mockApi();
    renderWorkspace('/?workspace=ws_a&tab=metrics');
    await screen.findByRole('navigation', { name: '工作区视图' });

    await vi.waitFor(() => {
      const urls = fetchMock.mock.calls.map(([url]) => String(url));
      expect(urls.some((url) => url.includes('/api/metrics/summary?workspace_id=ws_a'))).toBe(true);
      expect(
        urls.some((url) => url.startsWith('/api/runs') && url.includes('workspace_id=ws_a')),
      ).toBe(true);
    });
  });

  it('默认标题为新会话，并显示会话与运行统计 chip', async () => {
    renderWorkspace();
    expect(screen.getByRole('heading', { name: '新会话' })).toBeTruthy();
    expect(await screen.findByText('2 个会话 · 3 次运行 · 1 次失败')).toBeTruthy();
  });

  it('从 URL 读取初始 tab，点击链接切换视图', async () => {
    renderWorkspace('/?tab=metrics');
    const nav = screen.getByRole('navigation', { name: '工作区视图' });
    expect(within(nav).getByRole('link', { name: '指标' }).getAttribute('aria-current')).toBe(
      'page',
    );
    fireEvent.click(within(nav).getByRole('link', { name: '成本' }));
    await vi.waitFor(() => {
      expect(within(nav).getByRole('link', { name: '成本' }).getAttribute('aria-current')).toBe(
        'page',
      );
      expect(
        within(nav).getByRole('link', { name: '指标' }).getAttribute('aria-current'),
      ).toBeNull();
    });
  });

  it('点击会话切换标题并选中态', async () => {
    renderWorkspace();
    await screen.findByRole('button', { name: 'webpanel' });
    fireEvent.click(sidebar().getByRole('button', { name: /^会话一的第一个问题/ }));
    expect(await screen.findByRole('heading', { name: '会话一的第一个问题' })).toBeTruthy();
  });

  it('顶栏显示这条会话的执行目录', async () => {
    // 用户此前只能从模型嘴里问出「你在哪」，答案还是错的；现在顶栏直接给路径
    mockApi({
      session: {
        ...sessionItem('s-one', '会话一的第一个问题'),
        workspace_id: 'ws_a',
        workspace_name: 'webpanel',
        root_path: 'E:////code////webpanel',
        source: 'local',
      },
    });
    renderWorkspace('/?tab=chat&session=s-one');
    expect(await screen.findByText('webpanel', { selector: '.workspace-cwd-name' })).toBeTruthy();
    expect(screen.getByText('…/code/webpanel')).toBeTruthy();
  });

  it('未归属会话明确标出跑在默认目录', async () => {
    mockApi({ session: sessionItem('s-one', '会话一的第一个问题') });
    renderWorkspace('/?tab=chat&session=s-one');
    expect(await screen.findByText('未归属工作区 · 跑在默认目录')).toBeTruthy();
  });
});
