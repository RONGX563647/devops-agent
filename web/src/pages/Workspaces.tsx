import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { fetchWorkspaceControl, fetchWorkspaces } from '../api/client';
import { toast } from '../components/Toast';
import { usePaneResize } from '../components/usePaneResize';
import type { WorkspaceStatus, WorkspaceSummary } from '../types';
import { NewWorkspaceDialog, type SourceKind } from './workspaces/NewWorkspaceDialog';
import { WorkspaceList } from './workspaces/WorkspaceList';
import { WorkspacePane } from './workspaces/WorkspacePane';
import { FolderIcon, GitIcon, WorkspaceMark } from './workspaces/icons';
import { errorText } from './workspaces/meta';

function matches(item: WorkspaceSummary, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return (
    item.name.toLowerCase().includes(q) ||
    item.root_path.toLowerCase().includes(q) ||
    item.remote_url.toLowerCase().includes(q)
  );
}

function UnavailableWorkspace({ error }: { error: unknown }) {
  return (
    <div className="wsp-offline">
      <h1>工作区功能不可用</h1>
      <p>
        {errorText(error)}。确认部署已开启工作区（<code>workspaces.enabled</code>），并且后端进程是包含
        <code>/api/workspaces/control</code> 的新版本。
      </p>
    </div>
  );
}

function EmptyWorkspace({
  localBlocked,
  gitBlocked,
  onCreate,
}: {
  localBlocked: boolean;
  gitBlocked: boolean;
  onCreate: (kind: SourceKind) => void;
}) {
  return (
    <div className="wsp-empty">
      <span className="wsp-empty-mark">
        <WorkspaceMark size={22} />
      </span>
      <h1>让 Agent 有个固定的代码库</h1>
      <p className="wsp-empty-lede">
        一个工作区 = 一个代码库 + 一份长期记忆：同一工作区的会话共享记忆，会话上下文仍各自隔离。
      </p>
      <p className="wsp-empty-sub">选一个本地目录，或者给它一个 Git 地址。</p>
      <div className="wsp-empty-options">
        <button type="button" className="wsp-option" disabled={localBlocked} onClick={() => onCreate('local')}>
          <span className="wsp-option-icon">
            <FolderIcon size={18} />
          </span>
          <span className="wsp-option-title">本地目录</span>
          <span className="wsp-option-desc">引用白名单内已有目录，不复制、不搬动</span>
          <span className="wsp-option-foot">
            {localBlocked ? '需要先在设置里配置白名单' : '逐级浏览后选用'}
          </span>
        </button>
        <button type="button" className="wsp-option" disabled={gitBlocked} onClick={() => onCreate('git')}>
          <span className="wsp-option-icon is-git">
            <GitIcon size={18} />
          </span>
          <span className="wsp-option-title">Git 地址</span>
          <span className="wsp-option-desc">克隆到受管目录，支持分支与凭据名</span>
          <span className="wsp-option-foot">{gitBlocked ? '本机 git 不可用或部署已关闭' : 'https / ssh / git@'}</span>
        </button>
      </div>
      <p className="wsp-empty-foot">
        本地目录白名单在
        <Link to="/?tab=settings&domain=workspace">「设置 · 工作区」</Link>
        维护；白名单为空时本地导入整体不可用，这是刻意的安全默认。
      </p>
    </div>
  );
}

export function Workspaces() {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<WorkspaceStatus>('active');
  const [picked, setPicked] = useState<string | null>(null);
  const [creating, setCreating] = useState<SourceKind | null>(null);
  const [createSeq, setCreateSeq] = useState(0);
  const queryClient = useQueryClient();
  const {
    resizing: paneResizing,
    containerRef: paneRef,
    handleProps: paneHandleProps,
    style: paneStyle,
  } = usePaneResize({
    storageKey: 'devops-agent:workspace-list-width',
    label: '调整工作区列表宽度',
    defaultWidth: 280,
    minWidth: 220,
    maxWidth: 480,
    reserve: 480,
  });

  const control = useQuery({
    queryKey: ['workspace-control'],
    queryFn: fetchWorkspaceControl,
    retry: 0,
    staleTime: 30_000,
  });

  const list = useQuery({
    queryKey: ['workspaces'],
    queryFn: () => fetchWorkspaces(),
    retry: 0,
    refetchInterval: 15_000,
  });

  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const counts = useMemo(
    () => ({
      active: items.filter((item) => item.status === 'active').length,
      archived: items.filter((item) => item.status === 'archived').length,
    }),
    [items],
  );

  const shown = useMemo(
    () => items.filter((item) => item.status === filter && matches(item, query)),
    [items, filter, query],
  );

  const activeId = picked ?? shown[0]?.id ?? null;

  function openCreate(kind: SourceKind) {
    setCreating(kind);
    setCreateSeq((seq) => seq + 1);
  }

  const localBlocked = Boolean(
    control.data &&
      (!control.data.allow_local_import || control.data.allowed_local_roots.length === 0),
  );
  const gitBlocked = Boolean(
    control.data && (!control.data.allow_git_import || control.data.git_available === false),
  );

  const featureOff = control.isError || list.isError;

  return (
    <div className="wsp-page">
      <header className="wsp-top">
        <Link to="/" className="wsp-brand">
          <span className="rail-mark">
            <WorkspaceMark />
          </span>
          <span className="wsp-brand-name">DevOps Agent</span>
          <span className="wsp-brand-sub">工作区</span>
        </Link>
        <div className="wsp-top-right">
          <span className="wsp-top-hint">一个工作区对应一个代码库</span>
          <Link to="/" className="wsp-btn is-quiet">
            返回对话
          </Link>
        </div>
      </header>

      <div className="wsp-body" ref={paneRef} style={paneStyle}>
        <WorkspaceList
          items={shown}
          activeId={activeId}
          onSelect={setPicked}
          loading={list.isLoading}
          failed={list.isError}
          query={query}
          onQuery={setQuery}
          filter={filter}
          onFilter={(next) => {
            setFilter(next);
            setPicked(null);
          }}
          counts={counts}
          quota={control.data ? { used: counts.active, max: control.data.max_workspaces } : null}
          onCreate={() => openCreate(localBlocked ? 'git' : 'local')}
        />

        <div
          className={`pane-resizer${paneResizing ? ' is-dragging' : ''}`}
          {...paneHandleProps}
        />

        <main className="wsp-main">
          {featureOff ? (
            <UnavailableWorkspace error={control.error ?? list.error} />
          ) : activeId ? (
            <WorkspacePane
              workspaceId={activeId}
              onRemoved={() => {
                setPicked(null);
                void queryClient.invalidateQueries({ queryKey: ['workspaces'] });
              }}
            />
          ) : (
            <EmptyWorkspace localBlocked={localBlocked} gitBlocked={gitBlocked} onCreate={openCreate} />
          )}
        </main>
      </div>

      {creating ? (
        <NewWorkspaceDialog
          key={createSeq}
          initialKind={creating}
          control={control.data}
          onDismiss={() => setCreating(null)}
          onCreated={(item) => {
            setCreating(null);
            setPicked(item.id);
            setFilter(item.status);
            queryClient.setQueryData(['workspace', item.id], item);
            void queryClient.invalidateQueries({ queryKey: ['workspaces'] });
            toast('工作区已创建');
          }}
        />
      ) : null}
    </div>
  );
}
