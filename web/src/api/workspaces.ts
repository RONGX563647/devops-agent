/** 工作区 API（SPEC-0020）：只做契约封装，状态与缓存交给调用页面。 */

import type {
  BrowseResult,
  CreateWorkspaceRequest,
  SandboxSyncRequest,
  SandboxSyncResult,
  WorkspaceArtifactList,
  WorkspaceControl,
  WorkspaceDetail,
  WorkspaceList,
  WorkspaceMemoryPage,
  WorkspaceSessionBoard,
  WorkspaceSessionItem,
  WorkspaceSessionPage,
  WorkspaceStatus,
  WorkspaceSummary,
} from '../types';
import { getJson, sendJson } from './http';

/** `status` 为空表示活跃 + 已归档都返回；列表页按「活跃 / 已归档」分栏取。 */
export function fetchWorkspaces(status?: WorkspaceStatus): Promise<WorkspaceList> {
  const suffix = status ? `?status=${status}` : '';
  return getJson<WorkspaceList>(`/api/workspaces${suffix}`);
}

/** 能力自述：来源是否可用、白名单根、配额；界面据此禁用不可用入口。 */
export function fetchWorkspaceControl(): Promise<WorkspaceControl> {
  return getJson<WorkspaceControl>('/api/workspaces/control');
}

export function fetchWorkspace(id: string): Promise<WorkspaceDetail> {
  return getJson<WorkspaceDetail>(`/api/workspaces/${encodeURIComponent(id)}`);
}

/** 把沙箱里这一轮的改动取回宿主 `artifacts`（不自动 apply）；无改动时 `path` 为空。 */
export function syncWorkspaceSandbox(
  id: string,
  req: SandboxSyncRequest = {},
): Promise<SandboxSyncResult> {
  return sendJson<SandboxSyncResult>(
    `/api/workspaces/${encodeURIComponent(id)}/sandbox/sync`,
    'POST',
    { session_id: req.session_id ?? '', reason: req.reason ?? 'manual' },
  );
}

/** 销毁 + 重建 + 重播 seed；沙箱坏了（`lost` / 镜像换了）时的唯一出口。 */
export function rebuildWorkspaceSandbox(
  id: string,
): Promise<{ rebuilt: boolean; sandbox_id: string; state: string }> {
  return sendJson<{ rebuilt: boolean; sandbox_id: string; state: string }>(
    `/api/workspaces/${encodeURIComponent(id)}/sandbox/rebuild`,
    'POST',
  );
}

/** 挂起（pause）：诊断用，下一次对话会 resume 回同一台沙箱。 */
export function suspendWorkspaceSandbox(
  id: string,
): Promise<{ state: string; sandbox_id: string }> {
  return sendJson<{ state: string; sandbox_id: string }>(
    `/api/workspaces/${encodeURIComponent(id)}/sandbox/suspend`,
    'POST',
  );
}

/** 列出回灌 patch；`partial` 的文件前端要禁用「应用」。 */
export function fetchWorkspaceArtifacts(id: string): Promise<WorkspaceArtifactList> {
  return getJson<WorkspaceArtifactList>(`/api/workspaces/${encodeURIComponent(id)}/artifacts`);
}

/** 把 patch 应用到宿主工作树；后端先 `git apply --check`，冲突返回 409。 */
export function applyWorkspaceArtifact(
  id: string,
  name: string,
): Promise<{ name: string; applied: boolean; bytes: number }> {
  return sendJson<{ name: string; applied: boolean; bytes: number }>(
    `/api/workspaces/${encodeURIComponent(id)}/artifacts/${encodeURIComponent(name)}/apply`,
    'POST',
  );
}

/** 清理超过保留期的 patch；返回被删文件名。 */
export function pruneWorkspaceArtifacts(
  id: string,
  olderThanDays = 30,
): Promise<{ removed: string[] }> {
  return sendJson<{ removed: string[] }>(
    `/api/workspaces/${encodeURIComponent(id)}/artifacts?older_than_days=${olderThanDays}`,
    'DELETE',
  );
}

/** 工作区固定 scope 的长期记忆（跨会话共享的那一份）。 */
export function fetchWorkspaceMemory(id: string, limit = 5): Promise<WorkspaceMemoryPage> {
  return getJson<WorkspaceMemoryPage>(
    `/api/workspaces/${encodeURIComponent(id)}/memory/long-term?limit=${limit}`,
  );
}

export function createWorkspace(req: CreateWorkspaceRequest): Promise<WorkspaceSummary> {
  return sendJson<WorkspaceSummary>('/api/workspaces', 'POST', req);
}

/** 左栏分组：一次拿全量工作区与各自最近会话，避免按工作区数量发 N 个请求。 */
export function fetchSessionBoard(
  limitPerWorkspace = 5,
  includeArchived = false,
): Promise<WorkspaceSessionBoard> {
  const archived = includeArchived ? '&include_archived=true' : '';
  return getJson<WorkspaceSessionBoard>(
    `/api/workspaces/sessions?limit=${limitPerWorkspace}${archived}`,
  );
}

/** 单条会话：改名 / 归档后刷新顶栏标题用，不必重取整块分组。 */
export function fetchWorkspaceSession(id: string): Promise<WorkspaceSessionItem> {
  return getJson<WorkspaceSessionItem>(`/api/workspaces/sessions/${encodeURIComponent(id)}`);
}

/** 会话改名 / 归档；只传要改的字段。 */
export function updateSession(
  id: string,
  patch: { title?: string; archived?: boolean },
): Promise<{ session_id: string }> {
  return sendJson<{ session_id: string }>(
    `/api/workspaces/sessions/${encodeURIComponent(id)}`,
    'PATCH',
    patch,
  );
}

/** 工作区改名 / 改默认档位。 */
export function updateWorkspace(
  id: string,
  patch: { name?: string; default_profile?: string },
): Promise<WorkspaceSummary> {
  return sendJson<WorkspaceSummary>(`/api/workspaces/${encodeURIComponent(id)}`, 'PATCH', patch);
}

/** 按工作区列会话（详情页与「展开更多」共用），最近运行优先。 */
export function fetchWorkspaceSessions(
  id: string,
  limit = 50,
  offset = 0,
): Promise<WorkspaceSessionPage> {
  return getJson<WorkspaceSessionPage>(
    `/api/workspaces/${encodeURIComponent(id)}/sessions?limit=${limit}&offset=${offset}`,
  );
}

export function browseWorkspaceDirs(path = ''): Promise<BrowseResult> {
  const suffix = path ? `?path=${encodeURIComponent(path)}` : '';
  return getJson<BrowseResult>(`/api/workspaces/browse${suffix}`);
}

export function archiveWorkspace(id: string): Promise<WorkspaceSummary> {
  return sendJson<WorkspaceSummary>(
    `/api/workspaces/${encodeURIComponent(id)}/archive`,
    'POST',
  );
}

/** 取消归档：归档只停新绑定与新 run，长期记忆仍保留，恢复后原样可用。 */
export function restoreWorkspace(id: string): Promise<WorkspaceSummary> {
  return sendJson<WorkspaceSummary>(`/api/workspaces/${encodeURIComponent(id)}/restore`, 'POST');
}

export async function deleteWorkspace(id: string, force = false): Promise<void> {
  const suffix = force ? '?force=true' : '';
  await sendJson<unknown>(
    `/api/workspaces/${encodeURIComponent(id)}${suffix}`,
    'DELETE',
  );
}

export function bindSessionWorkspace(
  sessionId: string,
  workspaceId: string,
): Promise<{ session_id: string; workspace_id: string }> {
  return sendJson<{ session_id: string; workspace_id: string }>(
    `/api/session/${encodeURIComponent(sessionId)}/workspace`,
    'POST',
    { workspace_id: workspaceId },
  );
}
