import { FolderPlusIcon, SearchIcon, SlidersIcon } from './SidebarIcons';
import { isTransient, type Failure } from './sidebar-failure';
import type { SessionItem } from './sidebar-utils';
import { unboundSessions } from './sidebar-workspaces';

interface FailureState {
  workspacesOff: boolean;
  workspaceApiMissing: boolean;
  retryable: boolean;
  alerts: string[];
}

export function failureState(
  runsFailure: Failure | null,
  boardFailure: Failure | null,
  controlFailure: Failure | null,
): FailureState {
  const workspaceApiMissing = controlFailure?.kind === 'missing';
  const workspacesOff = controlFailure !== null;
  const retryable = [runsFailure, boardFailure, controlFailure].some(
    (failure) => failure !== null && isTransient(failure),
  );
  const failures: { label: string; failure: Failure }[] = [];
  if (runsFailure) failures.push({ label: '会话列表', failure: runsFailure });
  if (boardFailure) failures.push({ label: '会话分组', failure: boardFailure });
  if (controlFailure && !workspaceApiMissing) {
    failures.push({ label: '工作区', failure: controlFailure });
  }
  const sameReason =
    failures.length > 1 && failures.every((item) => item.failure.text === failures[0].failure.text);
  const alerts = sameReason
    ? [`侧栏数据加载失败：${failures[0].failure.text}。`]
    : failures.map(({ label, failure }) => `${label}加载失败：${failure.text}。`);
  return { workspacesOff, workspaceApiMissing, retryable, alerts };
}

export function localImportBlocked(
  control: { allow_local_import: boolean; allowed_local_roots: string[] } | undefined,
): boolean {
  return Boolean(
    control && (!control.allow_local_import || control.allowed_local_roots.length === 0),
  );
}

export function unboundFor(
  workspacesOff: boolean,
  board: Parameters<typeof unboundSessions>[0],
  sessions: SessionItem[],
  query: string,
): SessionItem[] {
  if (workspacesOff) return unboundSessions(undefined, sessions);
  return unboundSessions(board, []).filter(() => !query.trim());
}

export function SidebarHead({
  searchOpen,
  showArchived,
  workspacesOff,
  canCreate,
  onToggleSearch,
  onToggleArchived,
  onCreate,
}: {
  searchOpen: boolean;
  showArchived: boolean;
  workspacesOff: boolean;
  canCreate: boolean;
  onToggleSearch: () => void;
  onToggleArchived: () => void;
  onCreate: () => void;
}) {
  return (
    <>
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
            onClick={onToggleSearch}
            aria-label="搜索会话"
            aria-pressed={searchOpen}
            title="搜索会话"
          >
            <SearchIcon />
          </button>
          <button
            className={`session-icon-btn${showArchived ? ' is-on' : ''}`}
            onClick={onToggleArchived}
            aria-label="显示已归档"
            aria-pressed={showArchived}
            title={showArchived ? '隐藏已归档' : '显示已归档'}
          >
            <SlidersIcon />
          </button>
          {!workspacesOff && (
            <button
              className="session-icon-btn"
              onClick={onCreate}
              disabled={!canCreate}
              aria-label="新建工作区"
              title="新建工作区（本地目录或 Git 地址）"
            >
              <FolderPlusIcon />
            </button>
          )}
        </div>
      </div>
    </>
  );
}

export function SearchInput({
  open,
  query,
  onQuery,
  onClose,
}: {
  open: boolean;
  query: string;
  onQuery: (value: string) => void;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <input
      className="session-search"
      type="search"
      value={query}
      onChange={(event) => onQuery(event.target.value)}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          onQuery('');
          onClose();
        }
      }}
      placeholder="搜索工作区与会话"
      aria-label="搜索会话"
      autoFocus
    />
  );
}

export function EmptyGroups({
  show,
  query,
  canCreate,
  onCreate,
}: {
  show: boolean;
  query: string;
  canCreate: boolean;
  onCreate: () => void;
}) {
  if (!show) return null;
  return (
    <div className="session-blank">
      <p className="session-blank-title">
        {query ? `没有匹配「${query}」的结果` : '还没有工作区'}
      </p>
      {!query && (
        <button className="session-blank-action" onClick={onCreate} disabled={!canCreate}>
          新建第一个工作区
        </button>
      )}
    </div>
  );
}
