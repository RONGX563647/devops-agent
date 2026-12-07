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
import { failureOf, isTransient } from './sidebar-failure';
import {
  buildWorkspaceGroups,
  filterGroups,
  injectDraft,
  type DraftSession,
} from './sidebar-workspaces';
import { ChevronIcon } from './SidebarIcons';
import { SessionRow } from './SidebarSessionRow';
import {
  EmptyGroups,
  SearchInput,
  SidebarHead,
  failureState,
  localImportBlocked,
  unboundFor,
} from './sidebarChrome';
import { WorkspaceBlock } from './SidebarWorkspaceBlock';
import { useSidebarWidth } from './useSidebarWidth';

export { GROUP_ORDER, groupOf, toSessionTitle };
export type { SessionGroup, SessionItem };

interface Props {
  selected: string | null;
  selectedWorkspace: string | null;
  draft: DraftSession | null;
  onSelect: (id: string | null) => void;
  onSelectWorkspace: (workspaceId: string) => void;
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

  const fetchLimit = query.trim() ? 50 : 8;
  const board = useQuery({
    queryKey: ['workspace-sessions', fetchLimit, showArchived],
    queryFn: () => fetchSessionBoard(fetchLimit, showArchived),
    retry: (count, error) => count < 1 && isTransient(failureOf(error)),
    refetchInterval: 15_000,
    placeholderData: (previous) => previous,
  });
  const control = useQuery({
    queryKey: ['workspace-control'],
    queryFn: fetchWorkspaceControl,
    retry: (count, error) => count < 1 && isTransient(failureOf(error)),
    staleTime: 30_000,
    refetchInterval: (query) => (query.state.status === 'error' ? 5_000 : false),
  });

  const runsFailure = runs.isError ? failureOf(runs.error) : null;
  const boardFailure = board.isError ? failureOf(board.error) : null;
  const controlFailure = control.isError ? failureOf(control.error) : null;
  const { workspacesOff, workspaceApiMissing, retryable, alerts } = failureState(
    runsFailure,
    boardFailure,
    controlFailure,
  );
  const canCreate = !workspacesOff && control.data !== undefined;

  const groups = filterGroups(injectDraft(buildWorkspaceGroups(board.data), draft), {
    query,
    showArchived,
  });
  const unbound = unboundFor(workspacesOff, board.data, sessions, query);

  const activeWorkspace =
    selectedWorkspace ??
    draft?.workspaceId ??
    groups.find((group) => group.sessions.some((item) => item.id === selected))?.id ??
    null;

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

  function retryNow() {
    void queryClient.invalidateQueries({ queryKey: ['runs'] });
    void queryClient.invalidateQueries({ queryKey: ['workspace-control'] });
    void queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
    void queryClient.invalidateQueries({ queryKey: ['workspaces'] });
  }

  function openCreate() {
    setCreating(localImportBlocked(control.data) ? 'git' : 'local');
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
        <SidebarHead
          searchOpen={searchOpen}
          showArchived={showArchived}
          workspacesOff={workspacesOff}
          canCreate={canCreate}
          onToggleSearch={() => setSearchOpen((open) => !open)}
          onToggleArchived={() => setShowArchived((on) => !on)}
          onCreate={openCreate}
        />

        <SearchInput
          open={searchOpen}
          query={query}
          onQuery={setQuery}
          onClose={() => setSearchOpen(false)}
        />

        <nav className="session-nav" aria-label="工作区与会话">
          <EmptyGroups
            show={groups.length === 0 && !board.isLoading && !board.isError && !workspacesOff}
            query={query}
            canCreate={canCreate}
            onCreate={openCreate}
          />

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
              void queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
              void queryClient.invalidateQueries({ queryKey: ['workspaces'] });
              toast('工作区已创建，开始新会话');
              onNewInWorkspace(item.id);
            }}
          />
        ) : null}
      </aside>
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
