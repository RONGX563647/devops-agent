/** 会话工作台：左侧工作区/会话栏 + 单行顶栏。
 *
 * 顶栏的视图按「选中了什么」分两套：
 * - 选中会话 → 对话 / 轨迹（本会话）；
 * - 选中工作区（点左栏工作区名）→ 详情 / 指标 / 质量 / 成本 / 密钥 / 设置（本工作区）。
 * 两类视图都是 URL 驱动的页面导航，所以用链接 + `aria-current`，不用 ARIA tabs：
 * 同一个 tablist 会在会话与工作区两套内容间换语义，屏幕阅读器反而更容易迷失。
 */
import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { fetchWorkspace, fetchWorkspaceSession, fetchWorkspaces } from '../api/client';
import { SessionSidebar } from './SessionSidebar';
import { NewSessionMenu } from './NewSessionMenu';
import { PlusIcon } from './SidebarIcons';
import { useSessionList } from './sidebar-sessions';
import { failureOf, isTransient } from './sidebar-failure';
import { Dashboard } from '../pages/Dashboard';
import { Quality } from '../pages/Quality';
import { Cost } from '../pages/Cost';
import { WorkspacePane } from '../pages/workspaces/WorkspacePane';
import { ChatTab } from './chat/ChatTab';
import { CapabilityTab } from './CapabilityTab';
import { SecretsTab } from './SecretsTab';
import { SettingsTab } from './settings/SettingsTab';
import { TraceTab } from './TraceTab';
import { send } from './store/actions';
import { ensureHistory } from './store/history';
import { newId } from './id';

/** 会话级视图：只读这一条会话。 */
const SESSION_TABS = [
  { key: 'chat', label: '对话' },
  { key: 'trace', label: '轨迹' },
  { key: 'capability', label: '能力' },
] as const;

/** 工作区级视图：跨会话的观测与配置归工作区，入口只在这里出现。 */
const WORKSPACE_TABS = [
  { key: 'overview', label: '详情' },
  { key: 'metrics', label: '指标' },
  { key: 'quality', label: '质量' },
  { key: 'cost', label: '成本' },
  { key: 'secrets', label: '密钥' },
  { key: 'settings', label: '设置' },
] as const;

const TABS = [...SESSION_TABS, ...WORKSPACE_TABS] as const;

export type TabKey = (typeof TABS)[number]['key'];
export type ViewMode = 'session' | 'workspace';

const SESSION_KEYS = new Set<string>(SESSION_TABS.map((item) => item.key));
const WORKSPACE_KEYS = new Set<string>(WORKSPACE_TABS.map((item) => item.key));

/** 旧深链（`?tab=metrics` / `?tab=settings`）没有 workspace 参数：
 * 这种链接仍按工作区视图渲染，只是数据是全局口径（工作区 id 为空）。 */
export function modeOf(
  session: string | null,
  workspace: string | null,
  rawTab: string | null,
): ViewMode {
  if (session) return 'session';
  if (workspace) return 'workspace';
  return rawTab && WORKSPACE_KEYS.has(rawTab) ? 'workspace' : 'session';
}

export function parseTab(value: string | null, mode: ViewMode = 'session'): TabKey {
  if (mode === 'workspace') {
    return value && WORKSPACE_KEYS.has(value) ? (value as TabKey) : 'overview';
  }
  return value && SESSION_KEYS.has(value) ? (value as TabKey) : 'chat';
}

/** 顶栏只留末两段路径：整条 Windows 路径会把会话标题挤走。 */
function shortCwd(path: string, keep = 2): string {
  const parts = path.split(/[\\/]+/).filter(Boolean);
  if (parts.length === 0) return path;
  return parts.length <= keep ? path : `…/${parts.slice(-keep).join('/')}`;
}

interface Props {
  /** 供旧路由深链复用：指定初始 tab。 */
  initialTab?: string | null;
  initialSession?: string | null;
}

export function Workspace({ initialTab = null, initialSession = null }: Props) {
  const [params, setParams] = useSearchParams();
  const session = params.get('session') ?? initialSession;
  const rawTab = params.get('tab') ?? initialTab;
  const workspaceId = params.get('workspace');
  // 交付页的「问助手」把问题带进对话；只作为输入框初值，不自动发送。
  const initialAsk = params.get('ask') ?? '';
  const mode = modeOf(session, workspaceId, rawTab);
  const tab = parseTab(rawTab, mode);
  // 新会话先用一个草稿 id 承载消息，首次发送时再落到 URL，避免固定 live-1。
  const [draftId, setDraftId] = useState(() => newId('sess'));
  // 草稿会话准备落进哪个工作区：只对「还没发出第一轮」的会话有意义。
  // 已有会话的归属以服务端绑定为准，再从界面传一次会把 409 引进来。
  const [draftWorkspace, setDraftWorkspace] = useState<string | null>(null);
  const sessionId = session ?? draftId;

  const sessions = useSessionList();
  const queryClient = useQueryClient();
  // 顶栏标题以服务端为准：改名只写进绑定行，runs 聚合里仍是原始输入。
  const detail = useQuery({
    queryKey: ['session', session],
    queryFn: () => fetchWorkspaceSession(session as string),
    enabled: Boolean(session),
    retry: 0,
    staleTime: 30_000,
  });
  // 工作区视图的标题与执行目录；与 WorkspacePane 共用同一份缓存。
  const workspaceDetail = useQuery({
    queryKey: ['workspace', workspaceId],
    queryFn: () => fetchWorkspace(workspaceId as string),
    enabled: Boolean(workspaceId),
    retry: 0,
    staleTime: 30_000,
  });
  // 顶栏「新建会话」菜单与空态内联选择共用同一份工作区列表。
  // 失败一次就给一次重试机会：瞬时抖动不该让空态直接改口说「还没有工作区」。
  const workspaceChoices = useQuery({
    queryKey: ['workspaces', 'active'],
    queryFn: () => fetchWorkspaces('active'),
    retry: (count, error) => count < 1 && isTransient(failureOf(error)),
    staleTime: 30_000,
  });
  const activeWorkspaces = workspaceChoices.data?.items ?? [];
  const [pickerOpen, setPickerOpen] = useState(false);
  const pickerRef = useRef<HTMLDivElement>(null);

  // 菜单只服务一次选择：点到外面或按 Esc 就收起。
  useEffect(() => {
    if (!pickerOpen) return;
    function onDown(event: MouseEvent) {
      if (!pickerRef.current?.contains(event.target as Node)) setPickerOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key !== 'Escape') return;
      setPickerOpen(false);
      // 菜单是普通按钮组：Esc 关闭后把焦点还给触发按钮
      pickerRef.current?.querySelector<HTMLButtonElement>('.new-session-btn')?.focus();
    }
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [pickerOpen]);
  const current = session ? sessions.find((item) => item.id === session) : undefined;
  const title =
    mode === 'workspace'
      ? (workspaceDetail.data?.name ?? '工作区')
      : session
        ? detail.data?.title || current?.title || session
        : '新会话';
  const totalRuns = sessions.reduce((sum, item) => sum + item.runCount, 0);
  const failedRuns = sessions.reduce((sum, item) => sum + item.failedCount, 0);

  // 选中历史会话时，本地没有缓存就用后端 runs 重建只读历史。
  useEffect(() => {
    if (session) void ensureHistory(session);
  }, [session]);

  function switchTab(key: TabKey) {
    const next = new URLSearchParams(params);
    next.set('tab', key);
    setParams(next, { replace: true });
  }

  function switchSession(id: string | null) {
    const next = new URLSearchParams(params);
    const leavingWorkspace = next.has('workspace');
    next.delete('workspace');
    if (id === null) next.delete('session');
    else next.set('session', id);
    // 换会话就回到这条会话本身；从工作区视图进会话也一样。
    if (id !== session || leavingWorkspace) next.set('tab', 'chat');
    setParams(next, { replace: true });
    // 切到别的会话后，上一条草稿选的工作区不再适用；归属交给服务端绑定。
    if (id !== null) setDraftWorkspace(null);
  }

  /** 点左栏工作区名：选中工作区本身，视图切到它的「详情」。 */
  function switchWorkspace(id: string) {
    const next = new URLSearchParams(params);
    next.delete('session');
    next.set('workspace', id);
    next.set('tab', 'overview');
    setParams(next, { replace: true });
    setDraftWorkspace(null);
  }

  /** 在某个工作区里新开会话：草稿记住它，首轮请求带上 workspace_id 由后端落绑定。 */
  function startNewInWorkspace(workspaceId: string) {
    setDraftId(newId('sess'));
    switchSession(null);
    setDraftWorkspace(workspaceId);
  }

  /** 首次发送：把草稿 id 写回 URL，让刷新/深链能回到同一会话。 */
  function handleFirstSend() {
    if (!session) {
      const next = new URLSearchParams(params);
      next.delete('workspace');
      next.delete('ask');
      next.set('session', draftId);
      next.set('tab', 'chat');
      setParams(next, { replace: true });
      setDraftWorkspace(null);
    } else if (params.has('ask')) {
      const next = new URLSearchParams(params);
      next.delete('ask');
      setParams(next, { replace: true });
    }
    // 后端刚落下归属，立刻重取分组与详情：新会话要在工作区底下出现，
    // 顶栏也要马上显示它现在跑在哪个目录，而不是等 15s 轮询。
    void queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
    void queryClient.invalidateQueries({ queryKey: ['session'] });
  }

  function tabHref(key: TabKey): string {
    const next = new URLSearchParams(params);
    next.set('tab', key);
    return `?${next.toString()}`;
  }

  const tabs = mode === 'workspace' ? WORKSPACE_TABS : SESSION_TABS;
  const cwdPath = workspaceId ? (workspaceDetail.data?.root_path ?? '') : '';

  return (
    <div className="workspace">
      <SessionSidebar
        selected={session}
        selectedWorkspace={mode === 'workspace' ? workspaceId : null}
        draft={
          !session && draftWorkspace
            ? { id: draftId, workspaceId: draftWorkspace, title: '新会话' }
            : null
        }
        onSelect={switchSession}
        onSelectWorkspace={switchWorkspace}
        onNewInWorkspace={startNewInWorkspace}
      />
      <div className="workspace-main">
        <header className="workspace-header">
          <div className="workspace-topline">
            <h1 className="workspace-title">{title}</h1>
            <span className="workspace-chip workspace-stats">
              {sessions.length} 个会话 · {totalRuns} 次运行
              {failedRuns ? ` · ${failedRuns} 次失败` : ''}
            </span>
            <Link className="workspace-chip" to="/workspaces">
              工作区
            </Link>
            {mode === 'session' && session ? (
              <span
                className={`workspace-cwd${detail.data?.workspace_id ? '' : ' is-unbound'}`}
                title={
                  detail.data?.root_path
                    ? `执行目录：${detail.data.root_path}`
                    : '未归属工作区：在部署默认目录里执行'
                }
              >
                {detail.data?.workspace_id ? (
                  <>
                    <span className="workspace-cwd-name">{detail.data.workspace_name}</span>
                    <span className="workspace-cwd-path">
                      {shortCwd(detail.data.root_path ?? '')}
                    </span>
                  </>
                ) : (
                  '未归属工作区 · 跑在默认目录'
                )}
              </span>
            ) : mode === 'workspace' && cwdPath ? (
              <span className="workspace-cwd" title={`执行目录：${cwdPath}`}>
                <span className="workspace-cwd-path">{shortCwd(cwdPath)}</span>
              </span>
            ) : null}
            <div className="new-session" ref={pickerRef}>
              <button
                type="button"
                className="new-session-btn"
                aria-expanded={pickerOpen}
                aria-controls={pickerOpen ? 'new-session-menu' : undefined}
                title="选择一个工作区并新建会话"
                onClick={() => setPickerOpen((open) => !open)}
              >
                <PlusIcon />
                新建会话
              </button>
              {pickerOpen && (
                <NewSessionMenu
                  items={activeWorkspaces}
                  loading={workspaceChoices.isLoading}
                  failed={workspaceChoices.isError}
                  onPick={(id) => {
                    setPickerOpen(false);
                    startNewInWorkspace(id);
                  }}
                  onClose={() => setPickerOpen(false)}
                />
              )}
            </div>
          </div>
          <nav
            className="workspace-tabs"
            aria-label={mode === 'workspace' ? '工作区视图' : '会话视图'}
          >
            {tabs.map((item) => {
              const active = tab === item.key;
              return (
                <Link
                  key={item.key}
                  to={tabHref(item.key)}
                  replace
                  className="workspace-tab"
                  aria-current={active ? 'page' : undefined}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </header>
        <main
          className={`workspace-body${tab === 'chat' ? ' is-chat' : ''}${
            tab === 'settings' ? ' is-settings' : ''
          }`}
        >
          {mode === 'session' && tab === 'chat' && (
            <ChatTab
              key={sessionId}
              session={sessionId}
              workspace={session ? null : draftWorkspace}
              needsWorkspace={!session && !draftWorkspace}
              workspaces={activeWorkspaces}
              workspacesLoading={workspaceChoices.isLoading}
              workspacesUnavailable={workspaceChoices.isError}
              onPickWorkspace={startNewInWorkspace}
              autoFocus={!session && Boolean(draftWorkspace)}
              initialInput={initialAsk}
              onFirstSend={handleFirstSend}
              onOpenTrace={() => switchTab('trace')}
            />
          )}
          {mode === 'session' && tab === 'trace' && (
            <TraceTab
              key={`trace-${session ?? 'all'}`}
              session={session}
              // 轨迹页里追问：消息交给 store 后立刻切回对话，边看边问不打断浏览
              onAsk={
                session
                  ? (text) => {
                      send(sessionId, text);
                      switchTab('chat');
                    }
                  : undefined
              }
            />
          )}
          {mode === 'session' && tab === 'capability' && (
            <CapabilityTab key={`cap-${session ?? 'draft'}`} session={session} />
          )}
          {mode === 'workspace' && tab === 'overview' && workspaceId && (
            <WorkspacePane
              key={workspaceId}
              workspaceId={workspaceId}
              onRemoved={() => switchSession(null)}
            />
          )}
          {mode === 'workspace' && tab === 'overview' && !workspaceId && (
            <div className="workspace-placeholder">
              <h2>还没有选中工作区</h2>
              <p className="hint">在左侧点一个工作区的名称，查看它的详情、指标与配置。</p>
            </div>
          )}
          {mode === 'workspace' && tab === 'metrics' && (
            <Dashboard workspaceId={workspaceId} />
          )}
          {mode === 'workspace' && tab === 'quality' && <Quality />}
          {mode === 'workspace' && tab === 'cost' && <Cost workspaceId={workspaceId} />}
          {mode === 'workspace' && tab === 'secrets' && <SecretsTab />}
          {mode === 'workspace' && tab === 'settings' && (
            <SettingsTab
              key={`${params.get('section') ?? ''}:${params.get('domain') ?? ''}:${params.get('field') ?? ''}`}
              initialSection={params.get('section') ?? params.get('domain')}
              initialField={params.get('field')}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export { TABS };
