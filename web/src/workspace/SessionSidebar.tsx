/** 左侧工作区面板：工作区 → 会话两级，会话只能挂在工作区下。
 *
 * 三条产品约束（都落在这一层，别处不再重复判断）：
 * - 新会话必须挂在工作区下：这里提供每个工作区的 +，顶栏另有全局入口；
 * - 工作区与会话都可重命名 / 归档，归档只是从默认视图收起，数据不动；
 * - 工作区接口不可用（未开启 / 老后端）时整体回落到「按时间分组」的只读列表。
 */
import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { toast } from '../components/Toast';
import {
  archiveWorkspace,
  fetchSessionBoard,
  fetchWorkspaceControl,
  restoreWorkspace,
  updateSession,
  updateWorkspace,
} from '../api/client';
import { NewWorkspaceDialog, type SourceKind } from '../pages/workspaces/NewWorkspaceDialog';
import {
  GROUP_ORDER,
  groupOf,
  toSessionTitle,
  type SessionGroup,
  type SessionItem,
} from './sidebar-utils';
import { useSessionList, useSessionRuns } from './sidebar-sessions';
import {
  buildWorkspaceGroups,
  filterGroups,
  injectDraft,
  unboundSessions,
  type DraftSession,
} from './sidebar-workspaces';
import { ChevronIcon, FolderPlusIcon, SearchIcon, SlidersIcon } from './SidebarIcons';
import { SessionRow } from './SidebarSessionRow';
import { WorkspaceBlock } from './SidebarWorkspaceBlock';

export { GROUP_ORDER, groupOf, toSessionTitle };
export type { SessionGroup, SessionItem };

/** 侧栏宽度：拖拽范围与持久化键；默认值只用于首次渲染和键盘步进。 */
const SIDEBAR_WIDTH_KEY = 'devops-agent:sidebar-width';
const SIDEBAR_MIN = 200;
const SIDEBAR_MAX = 560;
const SIDEBAR_DEFAULT = 296;
const SIDEBAR_STEP = 16;

/** 主区至少预留 420px：窗口再窄也不让侧栏把正文挤到无法阅读。 */
function maxSidebarWidth(): number {
  return Math.max(SIDEBAR_MIN, Math.min(SIDEBAR_MAX, window.innerWidth - 420));
}

function clampSidebarWidth(px: number): number {
  return Math.round(Math.min(maxSidebarWidth(), Math.max(SIDEBAR_MIN, px)));
}

function readSidebarWidth(): number | null {
  try {
    const saved = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
    return saved > 0 ? clampSidebarWidth(saved) : null;
  } catch {
    return null;
  }
}

function saveSidebarWidth(px: number): void {
  try {
    window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(px));
  } catch {
    // 隐私模式或存储被禁用：宽度只在本次页面有效
  }
}

interface Props {
  selected: string | null;
  /** 正在查看的工作区本身（不是它下面的会话）；用于高亮工作区名。 */
  selectedWorkspace: string | null;
  /** 当前未发送的草稿：只会挂在它选中的工作区底下。 */
  draft: DraftSession | null;
  onSelect: (id: string | null) => void;
  /** 点工作区名：切到工作区视图（详情/观测/配置）。 */
  onSelectWorkspace: (workspaceId: string) => void;
  /** 在指定工作区开新会话：归属由首轮请求携带的 workspace_id 落地。 */
  onNewInWorkspace: (workspaceId: string) => void;
}

export function SessionSidebar({
  selected,
  selectedWorkspace,
  draft,
  onSelect,
  onSelectWorkspace,
  onNewInWorkspace,
}: Props) {
  const runs = useSessionRuns();
  const sessions = useSessionList();
  const queryClient = useQueryClient();

  const [query, setQuery] = useState('');
  const [searchOpen, setSearchOpen] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(() => new Set());
  const [menu, setMenu] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [creating, setCreating] = useState<SourceKind | null>(null);
  const [createSeq, setCreateSeq] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  // 未归属是历史数据：默认收起，不让它把「工作区 → 会话」的层级冲掉
  const [showUnbound, setShowUnbound] = useState(false);

  // 侧栏宽度为 null 表示没手动调过，此时沿用 CSS 默认值（窄屏 248px）。
  const [sidebarWidth, setSidebarWidth] = useState<number | null>(readSidebarWidth);
  const [resizing, setResizing] = useState(false);
  const asideRef = useRef<HTMLElement>(null);
  const widthRef = useRef<number | null>(sidebarWidth);
  const dragRef = useRef<{ pointerId: number; startX: number; startWidth: number } | null>(null);

  // 拖拽时锁住全局光标与文本选择：指针滑出侧栏也不会顺手选中正文。
  useEffect(() => {
    if (!resizing) return;
    document.body.classList.add('is-resizing-sidebar');
    return () => document.body.classList.remove('is-resizing-sidebar');
  }, [resizing]);

  // 窗口变窄时重新夹紧宽度，避免已保存的宽侧栏把主区挤没。
  useEffect(() => {
    function onResize() {
      if (widthRef.current === null) return;
      const next = clampSidebarWidth(widthRef.current);
      widthRef.current = next;
      setSidebarWidth(next);
    }
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  /** 同步写回 ref 再进 state：连续 pointermove 里读到的永远是最新宽度。 */
  function applySidebarWidth(next: number): number {
    const clamped = clampSidebarWidth(next);
    widthRef.current = clamped;
    setSidebarWidth(clamped);
    return clamped;
  }

  function startResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    // jsdom 没有布局，getBoundingClientRect 会返回 0，回退到状态 / 默认值。
    const startWidth =
      asideRef.current?.getBoundingClientRect().width || widthRef.current || SIDEBAR_DEFAULT;
    dragRef.current = { pointerId: event.pointerId, startX: event.clientX, startWidth };
    event.currentTarget.focus();
    event.preventDefault();
    // 指针捕获让指针离开手柄后仍能继续拖；不支持的环境退回普通事件流。
    event.currentTarget.setPointerCapture?.(event.pointerId);
    setResizing(true);
  }

  function moveResize(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    applySidebarWidth(drag.startWidth + event.clientX - drag.startX);
  }

  function endResize(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragRef.current = null;
    setResizing(false);
    if (widthRef.current !== null) saveSidebarWidth(widthRef.current);
  }

  /** 窗口分隔条键盘交互：左右步进，Home / End 直达两端。 */
  function resizeByKey(event: ReactKeyboardEvent<HTMLDivElement>) {
    // 首次按键以真实渲染宽度为起点，窄屏下不会从 296px 突然跳变。
    const current =
      asideRef.current?.getBoundingClientRect().width || widthRef.current || SIDEBAR_DEFAULT;
    let next: number | null = null;
    if (event.key === 'ArrowLeft') next = current - SIDEBAR_STEP;
    else if (event.key === 'ArrowRight') next = current + SIDEBAR_STEP;
    else if (event.key === 'Home') next = SIDEBAR_MIN;
    else if (event.key === 'End') next = maxSidebarWidth();
    if (next === null) return;
    event.preventDefault();
    saveSidebarWidth(applySidebarWidth(next));
  }

  function resetSidebarWidth() {
    saveSidebarWidth(applySidebarWidth(SIDEBAR_DEFAULT));
  }

  // 搜索时把每个工作区的窗口开大：只拿最近 8 条的话，早期会话搜不到等于丢了。
  const fetchLimit = query.trim() ? 50 : 8;
  const board = useQuery({
    queryKey: ['workspace-sessions', fetchLimit, showArchived],
    queryFn: () => fetchSessionBoard(fetchLimit, showArchived),
    retry: 0,
    refetchInterval: 15_000,
    // 搜索会换窗口大小 → 换 queryKey；沿用上一份数据，列表不在输入时闪空
    placeholderData: (previous) => previous,
  });
  const control = useQuery({
    queryKey: ['workspace-control'],
    queryFn: fetchWorkspaceControl,
    retry: 0,
    staleTime: 30_000,
  });

  // 工作区接口不可用（未开启 / 老后端）时不显示分组，只回落成只读的按时间列表。
  const workspacesOff = control.isError;
  const canCreate = !workspacesOff && control.data !== undefined;

  const groups = filterGroups(injectDraft(buildWorkspaceGroups(board.data), draft), {
    query,
    showArchived,
  });
  const unbound = workspacesOff
    ? unboundSessions(undefined, sessions)
    : unboundSessions(board.data, []).filter(() => !query.trim());

  const activeWorkspace =
    selectedWorkspace ??
    draft?.workspaceId ??
    groups.find((group) => group.sessions.some((item) => item.id === selected))?.id ??
    null;

  // 菜单与改名都是「一次只服务一行」的瞬态状态：切走就关掉，避免两行同时展开。
  useEffect(() => {
    if (!menu) return;
    function close(event: MouseEvent) {
      const target = event.target as HTMLElement | null;
      if (!target?.closest('.session-menu, .session-more')) setMenu(null);
    }
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [menu]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setMenu(null);
        setEditing(null);
        setSearchOpen(false);
      }
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  async function mutate(action: () => Promise<unknown>, sessionId?: string, success?: string) {
    setNotice(null);
    try {
      await action();
      await queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
      await queryClient.invalidateQueries({ queryKey: ['workspaces'] });
      if (sessionId) await queryClient.invalidateQueries({ queryKey: ['session', sessionId] });
      if (success) toast(success);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '操作失败');
      toast(error instanceof Error ? error.message : '操作失败', 'error');
    }
  }

  function toggleCollapsed(id: string) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function openCreate() {
    // 本地目录导入被禁用时直接给 Git 表单，避免用户先填一张注定被拒的表。
    const blocked =
      control.data &&
      (!control.data.allow_local_import || control.data.allowed_local_roots.length === 0);
    setCreating(blocked ? 'git' : 'local');
    setCreateSeq((seq) => seq + 1);
  }

  function menuKey(kind: 'ws' | 'session', id: string) {
    return `${kind}:${id}`;
  }

  return (
    <>
      <aside
          ref={asideRef}
          className={`session-sidebar${resizing ? ' is-resizing' : ''}`}
          style={sidebarWidth === null ? undefined : { width: sidebarWidth }}
        >
        {/* 产品标识只占 40px：左栏第一眼要能回答「我在哪个系统里」，但不能再挤占会话区 */}
        <div className="session-brand">
          <span className="session-brand-mark" aria-hidden="true">
            D
          </span>
          <span className="session-brand-name">DevOps Agent</span>
          <span className="session-brand-tag">本地</span>
        </div>
        <div className="session-head">
          <h2 className="session-head-title">工作区</h2>
          <div className="session-head-actions">
            <button
              className={`session-icon-btn${searchOpen ? ' is-on' : ''}`}
              onClick={() => setSearchOpen((open) => !open)}
              aria-label="搜索会话"
              aria-pressed={searchOpen}
              title="搜索会话"
            >
              <SearchIcon />
            </button>
            <button
              className={`session-icon-btn${showArchived ? ' is-on' : ''}`}
              onClick={() => setShowArchived((on) => !on)}
              aria-label="显示已归档"
              aria-pressed={showArchived}
              title={showArchived ? '隐藏已归档' : '显示已归档'}
            >
              <SlidersIcon />
            </button>
            {!workspacesOff && (
              <button
                className="session-icon-btn"
                onClick={openCreate}
                disabled={!canCreate}
                aria-label="新建工作区"
                title="新建工作区（本地目录或 Git 地址）"
              >
                <FolderPlusIcon />
              </button>
            )}
          </div>
        </div>

        {searchOpen && (
          <input
            className="session-search"
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                setQuery('');
                setSearchOpen(false);
              }
            }}
            placeholder="搜索工作区与会话"
            aria-label="搜索会话"
            autoFocus
          />
        )}

        <nav className="session-nav" aria-label="工作区与会话">
          {groups.length === 0 && !board.isLoading && !workspacesOff && (
            <div className="session-blank">
              <p className="session-blank-title">
                {query ? `没有匹配「${query}」的结果` : '还没有工作区'}
              </p>
              {!query && (
                <button className="session-blank-action" onClick={openCreate} disabled={!canCreate}>
                  新建第一个工作区
                </button>
              )}
            </div>
          )}

          <ul className="session-ws-list">
            {groups.map((group) => (
              <WorkspaceBlock
                key={group.id}
                group={group}
                active={activeWorkspace === group.id}
                viewing={selectedWorkspace === group.id}
                collapsed={collapsed.has(group.id)}
                selected={selected}
                menu={menu}
                editing={editing}
                menuKey={menuKey}
                onToggle={() => toggleCollapsed(group.id)}
                onSelectWorkspace={() => onSelectWorkspace(group.id)}
                onNew={() => onNewInWorkspace(group.id)}
                onMenu={setMenu}
                onEdit={setEditing}
                onSelect={onSelect}
                onRenameWorkspace={(next) => {
                  setEditing(null);
                  void mutate(() => updateWorkspace(group.id, { name: next }), undefined, '工作区已重命名');
                }}
                onToggleWorkspaceArchive={() => {
                  setMenu(null);
                  void mutate(
                    () =>
                      group.archived ? restoreWorkspace(group.id) : archiveWorkspace(group.id),
                    undefined,
                    group.archived ? '工作区已恢复' : '工作区已归档',
                  );
                }}
                onRenameSession={(id, title) => {
                  setEditing(null);
                  void mutate(() => updateSession(id, { title }), id, '会话已重命名');
                }}
                onToggleSessionArchive={(item) => {
                  setMenu(null);
                  void mutate(
                    () => updateSession(item.id, { archived: !item.archived }),
                    item.id,
                    item.archived ? '会话已恢复' : '会话已归档',
                  );
                }}
              />
            ))}
          </ul>

          {unbound.length > 0 && (
            <>
              {/* 工作区接口不可用时这就是唯一的列表：不需要再套一层开关 */}
              {!workspacesOff && (
                <button
                  className="session-unbound-toggle"
                  onClick={() => setShowUnbound((open) => !open)}
                  aria-expanded={showUnbound}
                >
                  <ChevronIcon open={showUnbound} />
                  未归属会话
                  <span className="session-unbound-count">· {unbound.length}</span>
                </button>
              )}
              {(workspacesOff || showUnbound) && (
                <ul className="session-ws-sessions">
                  {unbound.map((item) => (
                    <SessionRow
                      key={item.id}
                      item={item}
                      active={selected === item.id}
                      renaming={false}
                      menu={false}
                      onSelect={() => onSelect(item.id)}
                      onMenu={() => undefined}
                      onRename={() => undefined}
                      onRenameDone={() => undefined}
                      onToggleArchive={() => undefined}
                    />
                  ))}
                </ul>
              )}
            </>
          )}

          {!draft && selected === null && !selectedWorkspace && groups.length > 0 && !query && (
            <p className="session-hint">点工作区右侧的 + 开始新会话。</p>
          )}
          {runs.isError && <p className="session-hint">会话加载失败。</p>}
          {workspacesOff && <p className="session-hint">工作区接口不可用，当前为只读会话列表。</p>}
          {notice && (
            <p className="session-hint is-error" role="status">
              {notice}
            </p>
          )}
        </nav>

        {/* 工作台里的全局出口：鼠标用户不必先回工作区再找这些页面 */}
        <nav className="session-global-nav" aria-label="全局导航">
          <Link to="/workspaces">工作区管理</Link>
          <Link to="/runs">运行记录</Link>
          <Link to="/dashboard">总览</Link>
          <Link to="/quality">质量</Link>
          <Link to="/cost">成本</Link>
        </nav>

        {creating ? (
          <NewWorkspaceDialog
            key={createSeq}
            initialKind={creating}
            control={control.data}
            onDismiss={() => setCreating(null)}
            onCreated={(item) => {
              setCreating(null);
              // 新建后立刻进左栏：分组与工作区列表一起失效重取。
              void queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
              void queryClient.invalidateQueries({ queryKey: ['workspaces'] });
              toast('工作区已创建，开始新会话');
              onNewInWorkspace(item.id);
            }}
          />
        ) : null}
      </aside>
      {/* 分隔条跨在边框上：命中区 8px，视觉只留一条 1px 线，不占主区宽度 */}
      <div
        className={`sidebar-resizer${resizing ? ' is-dragging' : ''}`}
        role="separator"
        aria-orientation="vertical"
        aria-label="调整侧边栏宽度"
        aria-valuemin={SIDEBAR_MIN}
        aria-valuemax={maxSidebarWidth()}
        aria-valuenow={Math.round(sidebarWidth ?? SIDEBAR_DEFAULT)}
        tabIndex={0}
        title="拖动调整宽度，双击恢复默认"
        onPointerDown={startResize}
        onPointerMove={moveResize}
        onPointerUp={endResize}
        onPointerCancel={endResize}
        onLostPointerCapture={endResize}
        onDoubleClick={resetSidebarWidth}
        onKeyDown={resizeByKey}
      />
    </>
  );
}
