/** 会话工作台：左侧会话栏 + 单行顶栏（会话标题、运行统计、视图 tab）。 */
/* eslint-disable react-hooks/set-state-in-effect --
 * 本组件负责把三类外部状态映射成草稿状态：命令面板的 router state、
 * sessionStorage 的刷新恢复、以及 /?workspace= 深链。它们都不是渲染期
 * 可推导的纯数据，必须在挂载后同步一次；已用 ref / nonce 防重。 */
import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { Plus, Menu } from 'lucide-react';
import { fetchWorkspaceSession } from '../api/client';
import { clearPending, takePending, type SessionHandoff } from '../session/handoff';
import { useNewSession } from '../session/NewSessionProvider';
import { Button } from '../ui/button';
import { Sheet, SheetContent, SheetTitle } from '../ui/sheet';
import { SessionSidebar } from './SessionSidebar';
import { useSessionList } from './sidebar-sessions';
import { Dashboard } from '../pages/Dashboard';
import { Quality } from '../pages/Quality';
import { Cost } from '../pages/Cost';
import { Capabilities } from '../pages/Capabilities';
import { ChatTab } from './chat/ChatTab';
import { SecretsTab } from './SecretsTab';
import { SettingsTab } from './settings/SettingsTab';
import { TraceTab } from './TraceTab';
import { send } from './store/actions';
import { ensureHistory } from './store/history';
import { newId } from './id';

/** 一级导航按性质分三组（SPEC-0022 §4.1）。
 *
 * 七个 tab 平铺时，「会话级」「跨会话观测」「配置」三种性质挤在一行，
 * 用户不知道该往哪看。分组只是加一层视觉层次，`parseTab` 的合法集合不变 ——
 * 旧深链（`?tab=secrets`）零改动。
 */
const TABS = [
  { key: 'chat', label: '对话' },
  { key: 'trace', label: '轨迹' },
  { key: 'metrics', label: '指标' },
  { key: 'quality', label: '质量' },
  { key: 'cost', label: '成本' },
  { key: 'secrets', label: '密钥' },
  { key: 'settings', label: '设置' },
  { key: 'capabilities', label: '能力' },
] as const;

export type TabKey = (typeof TABS)[number]['key'];

const VALID_KEYS = new Set<string>(TABS.map((t) => t.key));

function parseTab(value: string | null): TabKey {
  return value && VALID_KEYS.has(value) ? (value as TabKey) : 'chat';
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
  const location = useLocation();
  const navigate = useNavigate();
  const { openNewSession } = useNewSession();
  const tab = parseTab(params.get('tab') ?? initialTab);
  const session = params.get('session') ?? initialSession;
  // 新会话先用一个草稿 id 承载消息，首次发送时再落到 URL，避免固定 live-1。
  const [draftId, setDraftId] = useState(() => newId('sess'));
  // 草稿会话准备落进哪个工作区：只对「还没发出第一轮」的会话有意义。
  // 已有会话的归属以服务端绑定为准，再从界面传一次会把 409 引进来。
  const [workspace, setWorkspace] = useState<string | null>(() => params.get('workspace'));
  // 命令面板带过来的首条消息：交给 ChatTab 在挂载后自动发送。
  const [initialMessage, setInitialMessage] = useState('');
  const [mobileSessions, setMobileSessions] = useState(false);
  const handledNonce = useRef<number | null>(null);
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
  const current = session ? sessions.find((item) => item.id === session) : undefined;
  const sessionTitle = session ? (detail.data?.title || current?.title || session) : '新会话';
  // 全局视图用页面名做标题：停在「设置」却顶着某个会话名，会让人以为切换失败。
  const tabLabel = TABS.find((item) => item.key === tab)?.label;
  const title = tab === 'chat' || tab === 'trace' ? sessionTitle : (tabLabel ?? sessionTitle);
  const totalRuns = sessions.reduce((sum, item) => sum + item.runCount, 0);
  const failedRuns = sessions.reduce((sum, item) => sum + item.failedCount, 0);

  // 选中历史会话时，本地没有缓存就用后端 runs 重建只读历史。
  useEffect(() => {
    if (session) void ensureHistory(session);
  }, [session]);

  // 命令面板交接：workspaceId + 首条消息 → 重置草稿并交给 ChatTab。
  useEffect(() => {
    const handoff = location.state as SessionHandoff | null;
    if (!handoff?.workspaceId || !handoff.message) return;
    if (handledNonce.current === handoff.nonce) return;
    handledNonce.current = handoff.nonce;
    setDraftId(newId('sess'));
    setWorkspace(handoff.workspaceId);
    setInitialMessage(handoff.message);
    const next = new URLSearchParams(params);
    next.delete('session');
    next.delete('workspace');
    next.set('tab', 'chat');
    navigate(`/?${next.toString()}`, { replace: true, state: null });
    // params 只用于构造目标 URL，不希望搜索参数变化时重复消费同一次交接。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state, navigate]);

  // 刷新恢复：命令面板在跳转前把草稿写进 sessionStorage，5 分钟内有效。
  useEffect(() => {
    if (location.state) return;
    const pending = takePending();
    if (!pending) return;
    setDraftId(newId('sess'));
    setWorkspace(pending.workspaceId);
    setInitialMessage(pending.message);
    // 只在首帧尝试一次，StrictMode 的第二次执行会拿到空值。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 深链 /?workspace=<id>：只预选工作区，不创建会话。
  useEffect(() => {
    const fromUrl = params.get('workspace');
    if (fromUrl && !session) setWorkspace(fromUrl);
  }, [params, session]);

  function switchTab(key: TabKey) {
    const next = new URLSearchParams(params);
    next.set('tab', key);
    setParams(next, { replace: true });
  }

  function switchSession(id: string | null) {
    const next = new URLSearchParams(params);
    if (id === null) next.delete('session');
    else next.set('session', id);
    // 换会话就回到这条会话本身：停在「指标/成本」上，右侧还是全局看板，
    // 用户会以为「点了没反应」。同一个会话重复点击不打断当前视图。
    if (id !== session) next.set('tab', 'chat');
    next.delete('workspace');
    setParams(next, { replace: true });
    // 切到别的会话后，上一条草稿选的工作区不再适用；归属交给服务端绑定。
    if (id !== null) setWorkspace(null);
    setInitialMessage('');
  }

  /** 在某个工作区里新开会话：草稿记住它，首轮请求带上 workspace_id 由后端落绑定。 */
  function startNewInWorkspace(workspaceId: string) {
    setDraftId(newId('sess'));
    switchSession(null);
    setWorkspace(workspaceId);
  }

  /** 首次发送：把草稿 id 写回 URL，让刷新/深链能回到同一会话。 */
  function handleFirstSend() {
    if (!session) switchSession(draftId);
    clearPending();
    // 后端刚落下归属，立刻重取分组与详情：新会话要在工作区底下出现，
    // 顶栏也要马上显示它现在跑在哪个目录，而不是等 15s 轮询。
    void queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
    void queryClient.invalidateQueries({ queryKey: ['session'] });
  }

  return (
    <div className="workspace">
      <SessionSidebar
        selected={session}
        draft={!session && workspace ? { id: draftId, workspaceId: workspace, title: '新会话' } : null}
        onSelect={switchSession}
        onNewInWorkspace={startNewInWorkspace}
      />
      <div className="workspace-main">
        <header className="workspace-header">
          <div className="workspace-headline">
            <button
              type="button"
              className="mobile-session-btn session-icon-btn"
              aria-label="打开会话列表"
              onClick={() => setMobileSessions(true)}
            >
              <Menu size={18} />
            </button>
            <div className="workspace-heading">
              <div className="workspace-crumb">
                <Link to="/workspaces">工作区</Link>
                <span aria-hidden="true">/</span>
                <span>{detail.data?.workspace_name ?? (workspace ? '工作区' : '未归属工作区')}</span>
              </div>
              <h1 className="workspace-title">{title}</h1>
            </div>
            <div className="workspace-head-actions">
              <span className="workspace-stats">
                {sessions.length} 个会话 · {totalRuns} 次运行
                {failedRuns ? ` · ${failedRuns} 次失败` : ''}
              </span>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => openNewSession(workspace ?? undefined)}
              >
                <Plus size={14} />
                新建会话
              </Button>            </div>
          </div>
          <div className="workspace-toolbar">
            <nav className="workspace-tabs" role="tablist" aria-label="会话视图">
              {TABS.map((t) => (
                <button
                  key={t.key}
                  role="tab"
                  aria-selected={tab === t.key}
                  className={`workspace-tab ${tab === t.key ? 'active' : ''}`}
                  onClick={() => switchTab(t.key)}
                >
                  {t.label}
                </button>
              ))}
            </nav>
            {session ? (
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
                    <span className="workspace-cwd-path">{shortCwd(detail.data.root_path ?? '')}</span>
                  </>
                ) : (
                  '未归属工作区 · 跑在默认目录'
                )}
              </span>
            ) : (
              <span className="workspace-toolbar-hint">首轮发送后绑定工作区</span>
            )}
          </div>
        </header>
        <main className={`workspace-body${tab === 'chat' ? ' is-chat' : ''}`} role="tabpanel">
          {tab === 'chat' && (
            <ChatTab
              key={sessionId}
              session={sessionId}
              workspace={session ? null : workspace}
              needsWorkspace={!session && !workspace}
              initialMessage={initialMessage}
              onFirstSend={handleFirstSend}
              onOpenTrace={() => switchTab('trace')}
            />
          )}
          {tab === 'trace' && (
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
          {tab === 'metrics' && <Dashboard />}
          {tab === 'quality' && <Quality />}
          {tab === 'cost' && <Cost />}
          {tab === 'secrets' && <SecretsTab />}
          {tab === 'capabilities' && <Capabilities />}
          {tab === 'settings' && (
            <SettingsTab
              key={`${params.get('section') ?? ''}:${params.get('domain') ?? ''}:${params.get('field') ?? ''}`}
              initialSection={params.get('section') ?? params.get('domain')}
              initialField={params.get('field')}
            />
          )}
        </main>
      </div>

      <Sheet open={mobileSessions} onOpenChange={setMobileSessions}>
        <SheetContent side="right" className="w-[86vw] max-w-[340px] p-0">
          <SheetTitle className="sr-only">会话</SheetTitle>
          <div className="mobile-sheet">
            <SessionSidebar
              selected={session}
              draft={!session && workspace ? { id: draftId, workspaceId: workspace, title: '新会话' } : null}
              onSelect={(id) => {
                switchSession(id);
                setMobileSessions(false);
              }}
              onNewInWorkspace={(workspaceId) => {
                startNewInWorkspace(workspaceId);
                setMobileSessions(false);
              }}
            />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}

export { parseTab };
