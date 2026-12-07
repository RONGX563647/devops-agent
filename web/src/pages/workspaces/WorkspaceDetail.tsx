import { useState } from 'react';
import { toast } from '../../components/Toast';
import type {
  WorkspaceArtifact,
  WorkspaceDetail as WorkspaceDetailData,
  WorkspaceMemoryItem,
  WorkspaceSessionItem,
} from '../../types';
import { ArtifactPanel } from './ArtifactPanel';
import { errorText, isGit } from './meta';
import {
  CodeSection,
  DeleteConfirm,
  DetailHeader,
  DetailSkeleton,
  MemorySection,
  SandboxSection,
  SessionsSection,
  StatsRow,
} from './WorkspaceDetailSections';

interface Props {
  item: WorkspaceDetailData | undefined;
  loading: boolean;
  memories: WorkspaceMemoryItem[];
  memoriesLoading: boolean;
  sessions: WorkspaceSessionItem[];
  sessionsLoading: boolean;
  onArchive: () => Promise<void>;
  onRestore: () => Promise<void>;
  onDelete: (force: boolean) => Promise<void>;
  onSync: () => Promise<void>;
  onRebuild: () => Promise<void>;
  onSuspend: () => Promise<void>;
  artifacts: WorkspaceArtifact[];
  artifactsLoading: boolean;
  onApplyArtifact: (name: string) => Promise<void>;
}

export function WorkspaceDetail({
  item,
  loading,
  memories,
  memoriesLoading,
  sessions: recent,
  sessionsLoading,
  onArchive,
  onRestore,
  onDelete,
  onSync,
  onRebuild,
  onSuspend,
  artifacts,
  artifactsLoading,
  onApplyArtifact,
}: Props) {
  const [copied, setCopied] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [force, setForce] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');

  if (loading || !item) return <DetailSkeleton />;

  const git = isGit(item);
  const archived = item.status === 'archived';
  const mode = item.execution?.mode ?? 'local';
  const sandbox = item.sandbox;
  const sandboxState = sandbox?.state ?? 'none';
  const showSandbox = mode === 'opensandbox' || sandboxState !== 'none';
  const sessions = item.session_count ?? 0;
  const memoryCount = item.long_term_count ?? 0;

  async function run(action: () => Promise<void>, success?: string) {
    setBusy(true);
    setNotice('');
    try {
      await action();
      if (success) toast(success);
    } catch (exc) {
      setNotice(errorText(exc));
      toast(errorText(exc), 'error');
    } finally {
      setBusy(false);
    }
  }

  async function copyPath() {
    try {
      await navigator.clipboard.writeText(item?.root_path ?? '');
      setCopied(true);
      toast('代码路径已复制');
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setNotice('复制失败：浏览器拒绝访问剪贴板，请手动选中路径');
      toast('复制失败：浏览器拒绝访问剪贴板', 'error');
    }
  }

  const confirmDelete = () =>
    void run(async () => {
      await onDelete(force);
      setConfirming(false);
    }, '工作区已删除');

  return (
    <div className="wsp-detail">
      <DetailHeader
        item={item}
        archived={archived}
        git={git}
        busy={busy}
        onRestore={() => void run(onRestore, '工作区已恢复')}
        onArchive={() => void run(onArchive, '工作区已归档')}
        onAskDelete={() => setConfirming(true)}
      />

      {notice ? (
        <p className="wsp-alert" role="alert">
          {notice}
        </p>
      ) : null}

      <CodeSection item={item} git={git} mode={mode} copied={copied} onCopy={() => void copyPath()} />

      {showSandbox ? (
        <SandboxSection
          sandbox={sandbox}
          sandboxState={sandboxState}
          busy={busy}
          onSync={() => void run(onSync, '改动已取回到工作区 artifacts')}
          onRebuild={() => void run(onRebuild, '沙箱已重建，代码会重新播种')}
          onSuspend={() => void run(onSuspend, '沙箱已挂起')}
        />
      ) : null}

      <ArtifactPanel items={artifacts} loading={artifactsLoading} onApply={onApplyArtifact} />

      <StatsRow sessions={sessions} memoryCount={memoryCount} profile={item.default_profile} />

      <MemorySection memories={memories} loading={memoriesLoading} total={memoryCount} />

      <SessionsSection sessions={recent} loading={sessionsLoading} total={sessions} />

      <p className="wsp-foot-note">
        同一工作区的会话共享长期记忆，会话上下文仍各自隔离；工作区 ID
        <code>{item.id}</code>
      </p>

      {confirming ? (
        <DeleteConfirm
          item={item}
          git={git}
          sessionCount={sessions}
          sandboxState={sandboxState}
          force={force}
          busy={busy}
          onForceChange={setForce}
          onCancel={() => setConfirming(false)}
          onConfirm={confirmDelete}
        />
      ) : null}
    </div>
  );
}
