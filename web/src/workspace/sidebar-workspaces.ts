import type { WorkspaceSessionBoard, WorkspaceSessionItem, WorkspaceStatus } from '../types';
import { toSessionTitle, type SessionItem } from './sidebar-utils';

export interface WorkspaceGroupView {
  id: string;
  name: string;
  rootPath: string;
  status: WorkspaceStatus;
  archived: boolean;
  count: number;
  sessions: SessionItem[];
}

/** 还没发出第一轮的草稿：只在界面上挂到某个工作区底下，不发请求也不落库。 */
export interface DraftSession {
  id: string;
  workspaceId: string;
  title: string;
}

export function toSessionItem(item: WorkspaceSessionItem): SessionItem {
  return {
    id: item.session_id,
    title: toSessionTitle(item.title),
    lastAt: item.last_at,
    runCount: item.run_count,
    failedCount: item.failed_count,
    archived: Boolean(item.archived_at),
  };
}

export function buildWorkspaceGroups(board?: WorkspaceSessionBoard): WorkspaceGroupView[] {
  if (!board || !Array.isArray(board.items)) return [];
  return board.items
    .filter((group) => typeof group?.id === 'string' && Array.isArray(group.sessions))
    .map((group) => ({
      id: group.id,
      name: group.name || group.root_path || group.id,
      rootPath: group.root_path,
      status: group.status,
      archived: group.status !== 'active',
      count:
        typeof group.session_count === 'number' ? group.session_count : group.sessions.length,
      sessions: group.sessions.map(toSessionItem),
    }));
}

/** 把未发送的草稿挂到它选中的工作区顶部；服务端已经有这条会话时不再重复插入。 */
export function injectDraft(
  groups: WorkspaceGroupView[],
  draft?: DraftSession | null,
): WorkspaceGroupView[] {
  if (!draft) return groups;
  return groups.map((group) => {
    if (group.id !== draft.workspaceId) return group;
    if (group.sessions.some((item) => item.id === draft.id)) return group;
    return {
      ...group,
      sessions: [
        {
          id: draft.id,
          title: draft.title,
          lastAt: '',
          runCount: 0,
          failedCount: 0,
          draft: true,
        },
        ...group.sessions,
      ],
    };
  });
}

export interface GroupFilter {
  query?: string;
  showArchived?: boolean;
}

/** 过滤后的分组。 */
export function filterGroups(
  groups: WorkspaceGroupView[],
  { query = '', showArchived = false }: GroupFilter = {},
): WorkspaceGroupView[] {
  const q = query.trim().toLowerCase();
  return groups
    .filter((group) => showArchived || !group.archived)
    .map((group) => {
      if (!q) {
        return {
          ...group,
          sessions: group.sessions.filter((item) => showArchived || !item.archived),
        };
      }
      if (group.name.toLowerCase().includes(q)) {
        return {
          ...group,
          sessions: group.sessions.filter((item) => showArchived || !item.archived),
        };
      }
      return {
        ...group,
        sessions: group.sessions.filter(
          (item) =>
            (showArchived || !item.archived) &&
            (item.title.toLowerCase().includes(q) || item.id.toLowerCase().includes(q)),
        ),
      };
    })
    .filter((group) => !q || group.sessions.length > 0 || group.name.toLowerCase().includes(q));
}

/** 未归属 = 后端的 unbound ∪ 本地缓存；已出现在工作区分组里的会话要去掉，避免重复。 */
export function unboundSessions(
  board: WorkspaceSessionBoard | undefined,
  legacy: SessionItem[],
): SessionItem[] {
  const bound = new Set(
    buildWorkspaceGroups(board).flatMap((group) => group.sessions.map((item) => item.id)),
  );
  const merged = new Map<string, SessionItem>();
  for (const item of board?.unbound ?? []) {
    merged.set(item.session_id, toSessionItem(item));
  }
  for (const item of legacy) {
    if (bound.has(item.id)) continue;
    const existing = merged.get(item.id);
    if (existing) {
      existing.messageCount = item.messageCount;
      if (existing.runCount === 0) existing.lastAt = item.lastAt;
      continue;
    }
    merged.set(item.id, { ...item });
  }
  return [...merged.values()]
    .filter((item) => !bound.has(item.id))
    .sort((a, b) => b.lastAt.localeCompare(a.lastAt));
}
