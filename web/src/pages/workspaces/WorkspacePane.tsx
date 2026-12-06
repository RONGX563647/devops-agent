/** 单个工作区的详情容器：查询、归档/恢复/删除都在这里。
 *
 * `/workspaces` 与工作台「工作区」视图共用这一份，避免两处各写一遍
 * 查询与失效逻辑——之前右侧详情只存在于管理页，工作台里点工作区名
 * 就看不到它记住了什么。
 */
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  applyWorkspaceArtifact,
  archiveWorkspace,
  deleteWorkspace,
  fetchWorkspace,
  fetchWorkspaceArtifacts,
  fetchWorkspaceMemory,
  fetchWorkspaceSessions,
  rebuildWorkspaceSandbox,
  restoreWorkspace,
  suspendWorkspaceSandbox,
  syncWorkspaceSandbox,
} from '../../api/client';
import { WorkspaceDetail } from './WorkspaceDetail';

interface Props {
  workspaceId: string;
  /** 归档/删除成功后调用：父组件负责把选中状态让出去。 */
  onRemoved: () => void;
}

export function WorkspacePane({ workspaceId, onRemoved }: Props) {
  const queryClient = useQueryClient();
  const detail = useQuery({
    queryKey: ['workspace', workspaceId],
    queryFn: () => fetchWorkspace(workspaceId),
    retry: 0,
  });
  // 详情页只要「最近 5 条」：完整列表由左栏分组承担。
  const memories = useQuery({
    queryKey: ['workspace-memory', workspaceId],
    queryFn: () => fetchWorkspaceMemory(workspaceId, 5),
    retry: 0,
    staleTime: 15_000,
  });
  const sessions = useQuery({
    queryKey: ['workspace-sessions', workspaceId],
    queryFn: () => fetchWorkspaceSessions(workspaceId, 5),
    retry: 0,
    staleTime: 15_000,
  });
  // 补丁列表：改动每轮结束后落成新文件，所以要跟详情一起失效。
  const artifacts = useQuery({
    queryKey: ['workspace-artifacts', workspaceId],
    queryFn: () => fetchWorkspaceArtifacts(workspaceId),
    retry: 0,
    staleTime: 15_000,
  });

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: ['workspaces'] });
    await queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId] });
  }

  async function onArchive() {
    await archiveWorkspace(workspaceId);
    await refresh();
    onRemoved();
  }

  async function onRestore() {
    await restoreWorkspace(workspaceId);
    await refresh();
  }

  async function onDelete(force: boolean) {
    await deleteWorkspace(workspaceId, force);
    await refresh();
    onRemoved();
  }

  /** 沙箱三个动作都只改绑定行与 artifacts，刷新详情就够（不必动左栏分组）。 */
  async function onSync() {
    await syncWorkspaceSandbox(workspaceId, { reason: 'manual' });
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId] });
    await queryClient.invalidateQueries({ queryKey: ['workspace-artifacts', workspaceId] });
  }

  async function onRebuild() {
    await rebuildWorkspaceSandbox(workspaceId);
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId] });
  }

  async function onSuspend() {
    await suspendWorkspaceSandbox(workspaceId);
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId] });
  }

  /** 应用补丁只改宿主工作树，列表不变；详情里的「工作树脏了」要跟上。 */
  async function onApplyArtifact(name: string) {
    await applyWorkspaceArtifact(workspaceId, name);
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId] });
  }

  return (
    <WorkspaceDetail
      key={workspaceId}
      item={detail.data}
      loading={detail.isLoading}
      memories={memories.data?.items ?? []}
      memoriesLoading={memories.isLoading}
      sessions={sessions.data?.items ?? []}
      sessionsLoading={sessions.isLoading}
      artifacts={artifacts.data?.items ?? []}
      artifactsLoading={artifacts.isLoading}
      onApplyArtifact={onApplyArtifact}
      onArchive={onArchive}
      onRestore={onRestore}
      onDelete={onDelete}
      onSync={onSync}
      onRebuild={onRebuild}
      onSuspend={onSuspend}
    />
  );
}
