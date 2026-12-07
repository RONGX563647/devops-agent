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
  onRemoved: () => void;
}

export function WorkspacePane({ workspaceId, onRemoved }: Props) {
  const queryClient = useQueryClient();
  const detail = useQuery({
    queryKey: ['workspace', workspaceId],
    queryFn: () => fetchWorkspace(workspaceId),
    retry: 0,
  });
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
