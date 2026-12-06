/** 左侧工作区面板：工作区 → 会话两级，会话只能挂在工作区下。
 *
 * 三条产品约束（都落在这一层，别处不再重复判断）：
 * - 新会话必须挂在工作区下：这里提供每个工作区的 +，顶栏另有全局入口；
 * - 工作区与会话都可重命名 / 归档，归档只是从默认视图收起，数据不动；
 * - 工作区接口不可用（未开启 / 老后端）时整体回落到「按时间分组」的只读列表。
 */
import { useEffect, useState } from 'react';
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
import { failureOf, isTransient, type Failure } from './sidebar-failure';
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
import { useSidebarWidth } from './useSidebarWidth';

export { GROUP_ORDER, groupOf, toSessionTitle };
export type { SessionGroup, SessionItem };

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

  const {
    width: sidebarWidth,
    resizing,
    asideRef,
    minWidth,
    maxWidth,
    defaultWidth,
    startResize,
    moveResize,
    endResize,
    resizeByKey,
    resetWidth,
  } = useSidebarWidth();

  // 搜索时把每个工作区的窗口开大：只拿最近 8 条的话，早期会话搜不到等于丢了。
  const fetchLimit = query.trim() ? 50 : 8;
  const board = useQuery({
    queryKey: ['workspace-sessions', fetchLimit, showArchived],
    queryFn: () => fetchSessionBoard(fetchLimit, showArchived),
    // 与另外两条同步：都重试一次，失败时才会在同一帧里一起报，不先闪一句「分组失败」。
    retry: (count, error) => count < 1 && isTransient(failureOf(error)),
    refetchInterval: 15_000,
    // 搜索会换窗口大小 → 换 queryKey；沿用上一份数据，列表不在输入时闪空
    placeholderData: (previous) => previous,
  });
  const control = useQuery({
    queryKey: ['workspace-control'],
    queryFn: fetchWorkspaceControl,
    retry: (count, error) => count < 1 && isTransient(failureOf(error)),
    staleTime: 30_000,
    // 全局默认关掉了 refetchOnWindowFocus，这里又只取一次 —— 不加这一行，
    // 一次瞬时故障就会把控制面永久判死（新建工作区按钮消失、只读提示常驻），
    // 而且除了刷新整页没有别的恢复路径。失败态每 5s 自己回来一次。
    refetchInterval: (query) => (query.state.status === 'error' ? 5_000 : false),
  });

  // 三条数据源的失败分开归因：会话列表 / 会话分组 / 工作区控制面。
  const runsFailure = runs.isError ? failureOf(runs.error) : null;
  const boardFailure = board.isError ? failureOf(board.error) : null;
  const controlFailure = control.isError ? failureOf(control.error) : null;
  // 只有「后端确实没有这个接口」才算真的只读降级；连不上 / 5xx 是暂时故障。
  const workspaceApiMissing = controlFailure?.kind === 'missing';
  const workspacesOff = controlFailure !== null;
  const canCreate = !workspacesOff && control.data !== undefined;
  const retryable = [runsFailure, boardFailure, controlFailure].some(
    (failure) => failure !== null && isTransient(failure),
  );

  const failures: { label: string; failure: Failure }[] = [];
  if (runsFailure) failures.push({ label: '会话列表', failure: runsFailure });
  if (boardFailure) failures.push({ label: '会话分组', failure: boardFailure });
  if (controlFailure && !workspaceApiMissing) {
    failures.push({ label: '工作区', failure: controlFailure });
  }
  // 同一个原因不要报两遍：后端没起时三条都是「连不上」，并成一句更像人话。
  const alerts: string[] = [];
  const sameReason =
    failures.length > 1 && failures.every((item) => item.failure.text === failures[0].failure.text);
  if (sameReason) {
    alerts.push(`侧栏数据加载失败：${failures[0].failure.text}。`);
  } else {
    for (const { label, failure } of failures) {
      alerts.push(`${label}加载失败：${failure.text}。`);
    }
  }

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

  /** 手动重试：把几条查询一起踢一脚，别让用户去猜「刷新整页能不能好」。 */
  function retryNow() {
    void queryClient.invalidateQueries({ queryKey: ['runs'] });
    void queryClient.invalidateQueries({ queryKey: ['workspace-control'] });
    void queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
    void queryClient.invalidateQueries({ queryKey: ['workspaces'] });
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
          {/* 取不到分组时不能说「还没有工作区」：那是「确实一个都没有」的结论，
              和「这次没取到」是两件事。 */}
          {groups.length === 0 && !board.isLoading && !board.isError && !workspacesOff && (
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
          {/* 失败原因必须写出来：只说「加载失败」，用户只能猜是后端没起、代理断了还是接口坏了。
              几条放进同一个 alert 容器，避免多个 live region 抢着播报。 */}
          {alerts.length > 0 && (
            <div className="session-hint is-error" role="alert">
              {alerts.map((text) => (
                <p key={text}>{text}</p>
              ))}
            </div>
          )}
          {retryable && (
            <button type="button" className="session-retry" onClick={retryNow}>
              重试
            </button>
          )}
          {workspaceApiMissing && (
            <p className="session-hint">工作区接口不可用，当前为只读会话列表。</p>
          )}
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
          <Link to="/deployments">交付</Link>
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
        aria-valuemin={minWidth}
        aria-valuemax={maxWidth}
        aria-valuenow={Math.round(sidebarWidth ?? defaultWidth)}
        tabIndex={0}
        title="拖动调整宽度，双击恢复默认"
        onPointerDown={startResize}
        onPointerMove={moveResize}
        onPointerUp={endResize}
        onPointerCancel={endResize}
        onLostPointerCapture={endResize}
        onDoubleClick={resetWidth}
        onKeyDown={resizeByKey}
      />
    </>
  );
}
