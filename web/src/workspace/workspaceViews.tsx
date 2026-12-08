import { Link } from 'react-router-dom';
import type { WorkspaceSummary } from '../types';
import { Dashboard } from '../pages/Dashboard';
import { Quality } from '../pages/Quality';
import { Cost } from '../pages/Cost';
import { WorkspacePane } from '../pages/workspaces/WorkspacePane';
import { ChatTab } from './chat/ChatTab';
import { CapabilityTab } from './CapabilityTab';
import { SecretsTab } from './SecretsTab';
import { SettingsTab } from './settings/SettingsTab';
import { TraceTab } from './TraceTab';
import { send } from './store/actions';
import type { TabKey, ViewMode } from './Workspace';

function shortCwd(path: string, keep = 2): string {
  const parts = path.split(/[\\/]+/).filter(Boolean);
  if (parts.length === 0) return path;
  return parts.length <= keep ? path : `…/${parts.slice(-keep).join('/')}`;
}

export function titleOf(
  mode: ViewMode,
  workspaceName: string | undefined,
  session: string | null,
  detailTitle: string | undefined,
  currentTitle: string | undefined,
): string {
  if (mode === 'workspace') return workspaceName ?? '工作区';
  if (!session) return '新会话';
  return detailTitle || currentTitle || session;
}

export function SessionCwd({
  mode,
  session,
  cwdPath,
  detail,
}: {
  mode: ViewMode;
  session: string | null;
  cwdPath: string;
  detail: { workspace_id?: string; workspace_name?: string; root_path?: string } | undefined;
}) {
  if (mode === 'session' && session) {
    const bound = Boolean(detail?.workspace_id);
    return (
      <span
        className={`workspace-cwd${bound ? '' : ' is-unbound'}`}
        title={
          detail?.root_path ? `执行目录：${detail.root_path}` : '未归属工作区：在部署默认目录里执行'
        }
      >
        {bound ? (
          <>
            <span className="workspace-cwd-name">{detail?.workspace_name}</span>
            <span className="workspace-cwd-path">{shortCwd(detail?.root_path ?? '')}</span>
          </>
        ) : (
          '未归属工作区 · 跑在默认目录'
        )}
      </span>
    );
  }
  if (mode === 'workspace' && cwdPath) {
    return (
      <span className="workspace-cwd" title={`执行目录：${cwdPath}`}>
        <span className="workspace-cwd-path">{shortCwd(cwdPath)}</span>
      </span>
    );
  }
  return null;
}

export function HeaderTabs({
  tabs,
  tab,
  mode,
  tabHref,
}: {
  tabs: readonly { key: TabKey; label: string }[];
  tab: TabKey;
  mode: ViewMode;
  tabHref: (key: TabKey) => string;
}) {
  return (
    <nav className="workspace-tabs" aria-label={mode === 'workspace' ? '工作区视图' : '会话视图'}>
      {tabs.map((item) => {
        const active = tab === item.key;
        return (
          <Link
            key={item.key}
            to={tabHref(item.key)}
            replace
            className="workspace-tab"
            data-view={item.key}
            aria-current={active ? 'page' : undefined}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function SessionTabContent({
  mode,
  tab,
  session,
  sessionId,
  draftWorkspace,
  activeWorkspaces,
  workspaceChoices,
  initialAsk,
  onFirstSend,
  onOpenTrace,
  onPickWorkspace,
}: {
  mode: ViewMode;
  tab: TabKey;
  session: string | null;
  sessionId: string;
  draftWorkspace: string | null;
  activeWorkspaces: WorkspaceSummary[];
  workspaceChoices: { isLoading: boolean; isError: boolean };
  initialAsk: string;
  onFirstSend: () => void;
  onOpenTrace: () => void;
  onPickWorkspace: (id: string) => void;
}) {
  if (mode !== 'session') return null;
  if (tab === 'chat') {
    return (
      <ChatTab
        key={sessionId}
        session={sessionId}
        workspace={session ? null : draftWorkspace}
        needsWorkspace={!session && !draftWorkspace}
        workspaces={activeWorkspaces}
        workspacesLoading={workspaceChoices.isLoading}
        workspacesUnavailable={workspaceChoices.isError}
        onPickWorkspace={onPickWorkspace}
        autoFocus={!session && Boolean(draftWorkspace)}
        initialInput={initialAsk}
        onFirstSend={onFirstSend}
        onOpenTrace={onOpenTrace}
      />
    );
  }
  if (tab === 'trace') {
    return (
      <TraceTab
        key={`trace-${session ?? 'all'}`}
        session={session}
        onAsk={
          session
            ? (text) => {
                send(sessionId, text);
                onOpenTrace();
              }
            : undefined
        }
      />
    );
  }
  if (tab === 'capability') {
    return <CapabilityTab key={`cap-${session ?? 'draft'}`} session={session} />;
  }
  return null;
}

export function WorkspaceTabContent({
  mode,
  tab,
  workspaceId,
  params,
  onRemoved,
}: {
  mode: ViewMode;
  tab: TabKey;
  workspaceId: string | null;
  params: URLSearchParams;
  onRemoved: () => void;
}) {
  if (mode !== 'workspace') return null;
  if (tab === 'overview') {
    return workspaceId ? (
      <WorkspacePane key={workspaceId} workspaceId={workspaceId} onRemoved={onRemoved} />
    ) : (
      <div className="workspace-placeholder">
        <h2>还没有选中工作区</h2>
        <p className="hint">在左侧点一个工作区的名称，查看它的详情、指标与配置。</p>
      </div>
    );
  }
  if (tab === 'metrics') return <Dashboard workspaceId={workspaceId} />;
  if (tab === 'quality') return <Quality />;
  if (tab === 'cost') return <Cost workspaceId={workspaceId} />;
  if (tab === 'secrets') return <SecretsTab />;
  if (tab === 'settings') {
    return (
      <SettingsTab
        key={`${params.get('section') ?? ''}:${params.get('domain') ?? ''}:${params.get('field') ?? ''}`}
        initialSection={params.get('section') ?? params.get('domain')}
        initialField={params.get('field')}
      />
    );
  }
  return null;
}
