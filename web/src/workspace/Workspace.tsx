import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { fetchWorkspace, fetchWorkspaceSession, fetchWorkspaces } from '../api/client';
import { SessionSidebar } from './SessionSidebar';
import { NewSessionMenu } from './NewSessionMenu';
import { PlusIcon } from './SidebarIcons';
import { useSessionList } from './sidebar-sessions';
import { failureOf, isTransient } from './sidebar-failure';
import { ensureHistory } from './store/history';
import { newId } from './id';
import {
  HeaderTabs,
  SessionCwd,
  SessionTabContent,
  WorkspaceTabContent,
  titleOf,
} from './workspaceViews';

const SESSION_TABS = [
  { key: 'chat', label: '对话' },
  { key: 'trace', label: '轨迹' },
  { key: 'capability', label: '能力' },
] as const;

const WORKSPACE_TABS = [
  { key: 'overview', label: '详情' },
  { key: 'metrics', label: '指标' },
  { key: 'quality', label: '质量' },
  { key: 'cost', label: '成本' },
  { key: 'secrets', label: '密钥' },
  { key: 'settings', label: '设置' },
] as const;

const TABS = [...SESSION_TABS, ...WORKSPACE_TABS] as const;

export type TabKey = (typeof TABS)[number]['key'];
export type ViewMode = 'session' | 'workspace';

const SESSION_KEYS = new Set<string>(SESSION_TABS.map((item) => item.key));
const WORKSPACE_KEYS = new Set<string>(WORKSPACE_TABS.map((item) => item.key));

/** 旧深链（`?tab=metrics` / `?tab=settings`）没有 workspace 参数：。 */
export function modeOf(
  session: string | null,
  workspace: string | null,
  rawTab: string | null,
): ViewMode {
  if (session) return 'session';
  if (workspace) return 'workspace';
  return rawTab && WORKSPACE_KEYS.has(rawTab) ? 'workspace' : 'session';
}

export function parseTab(value: string | null, mode: ViewMode = 'session'): TabKey {
  if (mode === 'workspace') {
    return value && WORKSPACE_KEYS.has(value) ? (value as TabKey) : 'overview';
  }
  return value && SESSION_KEYS.has(value) ? (value as TabKey) : 'chat';
}

interface Props {
  initialTab?: string | null;
  initialSession?: string | null;
}

export function Workspace({ initialTab = null, initialSession = null }: Props) {
  const [params, setParams] = useSearchParams();
  const session = params.get('session') ?? initialSession;
  const rawTab = params.get('tab') ?? initialTab;
  const workspaceId = params.get('workspace');
  const initialAsk = params.get('ask') ?? '';
  const mode = modeOf(session, workspaceId, rawTab);
  const tab = parseTab(rawTab, mode);
  const [draftId, setDraftId] = useState(() => newId('sess'));
  const [draftWorkspace, setDraftWorkspace] = useState<string | null>(null);
  const sessionId = session ?? draftId;

  const sessions = useSessionList();
  const queryClient = useQueryClient();
  const detail = useQuery({
    queryKey: ['session', session],
    queryFn: () => fetchWorkspaceSession(session as string),
    enabled: Boolean(session),
    retry: 0,
    staleTime: 30_000,
  });
  const workspaceDetail = useQuery({
    queryKey: ['workspace', workspaceId],
    queryFn: () => fetchWorkspace(workspaceId as string),
    enabled: Boolean(workspaceId),
    retry: 0,
    staleTime: 30_000,
  });
  const workspaceChoices = useQuery({
    queryKey: ['workspaces', 'active'],
    queryFn: () => fetchWorkspaces('active'),
    retry: (count, error) => count < 1 && isTransient(failureOf(error)),
    staleTime: 30_000,
  });
  const activeWorkspaces = workspaceChoices.data?.items ?? [];
  const [pickerOpen, setPickerOpen] = useState(false);
  const pickerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!pickerOpen) return;
    function onDown(event: MouseEvent) {
      if (!pickerRef.current?.contains(event.target as Node)) setPickerOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key !== 'Escape') return;
      setPickerOpen(false);
      pickerRef.current?.querySelector<HTMLButtonElement>('.new-session-btn')?.focus();
    }
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [pickerOpen]);
  const current = session ? sessions.find((item) => item.id === session) : undefined;
  const title = titleOf(mode, workspaceDetail.data?.name, session, detail.data?.title, current?.title);
  const totalRuns = sessions.reduce((sum, item) => sum + item.runCount, 0);
  const failedRuns = sessions.reduce((sum, item) => sum + item.failedCount, 0);

  useEffect(() => {
    if (session) void ensureHistory(session);
  }, [session]);

  function switchTab(key: TabKey) {
    const next = new URLSearchParams(params);
    next.set('tab', key);
    setParams(next, { replace: true });
  }

  function switchSession(id: string | null) {
    const next = new URLSearchParams(params);
    const leavingWorkspace = next.has('workspace');
    next.delete('workspace');
    if (id === null) next.delete('session');
    else next.set('session', id);
    if (id !== session || leavingWorkspace) next.set('tab', 'chat');
    setParams(next, { replace: true });
    if (id !== null) setDraftWorkspace(null);
  }

  function switchWorkspace(id: string) {
    const next = new URLSearchParams(params);
    next.delete('session');
    next.set('workspace', id);
    next.set('tab', 'overview');
    setParams(next, { replace: true });
    setDraftWorkspace(null);
  }

  function startNewInWorkspace(workspaceId: string) {
    setDraftId(newId('sess'));
    switchSession(null);
    setDraftWorkspace(workspaceId);
  }

  function handleFirstSend() {
    if (!session) {
      const next = new URLSearchParams(params);
      next.delete('workspace');
      next.delete('ask');
      next.set('session', draftId);
      next.set('tab', 'chat');
      setParams(next, { replace: true });
      setDraftWorkspace(null);
    } else if (params.has('ask')) {
      const next = new URLSearchParams(params);
      next.delete('ask');
      setParams(next, { replace: true });
    }
    void queryClient.invalidateQueries({ queryKey: ['workspace-sessions'] });
    void queryClient.invalidateQueries({ queryKey: ['session'] });
  }

  function tabHref(key: TabKey): string {
    const next = new URLSearchParams(params);
    next.set('tab', key);
    return `?${next.toString()}`;
  }

  const tabs = mode === 'workspace' ? WORKSPACE_TABS : SESSION_TABS;
  const cwdPath = workspaceId ? (workspaceDetail.data?.root_path ?? '') : '';

  return (
    <div className="workspace">
      <SessionSidebar
        selected={session}
        selectedWorkspace={mode === 'workspace' ? workspaceId : null}
        draft={
          !session && draftWorkspace
            ? { id: draftId, workspaceId: draftWorkspace, title: '新会话' }
            : null
        }
        onSelect={switchSession}
        onSelectWorkspace={switchWorkspace}
        onNewInWorkspace={startNewInWorkspace}
      />
      <div className="workspace-main">
        <header className="workspace-header">
          <div className="workspace-topline">
            <h1 className="workspace-title">{title}</h1>
            <span className="workspace-chip workspace-stats">
              {sessions.length} 个会话 · {totalRuns} 次运行
              {failedRuns ? ` · ${failedRuns} 次失败` : ''}
            </span>
            <Link className="workspace-chip" to="/workspaces">
              工作区
            </Link>
            <SessionCwd mode={mode} session={session} cwdPath={cwdPath} detail={detail.data} />
            <div className="new-session" ref={pickerRef}>
              <button
                type="button"
                className="new-session-btn"
                aria-expanded={pickerOpen}
                aria-controls={pickerOpen ? 'new-session-menu' : undefined}
                title="选择一个工作区并新建会话"
                onClick={() => setPickerOpen((open) => !open)}
              >
                <PlusIcon />
                新建会话
              </button>
              {pickerOpen && (
                <NewSessionMenu
                  items={activeWorkspaces}
                  loading={workspaceChoices.isLoading}
                  failed={workspaceChoices.isError}
                  onPick={(id) => {
                    setPickerOpen(false);
                    startNewInWorkspace(id);
                  }}
                  onClose={() => setPickerOpen(false)}
                />
              )}
            </div>
          </div>
          <HeaderTabs tabs={tabs} tab={tab} mode={mode} tabHref={tabHref} />
        </header>
        <main
          className={`workspace-body${tab === 'chat' ? ' is-chat' : ''}${
            tab === 'settings' ? ' is-settings' : ''
          }`}
        >
          <SessionTabContent
            mode={mode}
            tab={tab}
            session={session}
            sessionId={sessionId}
            draftWorkspace={draftWorkspace}
            activeWorkspaces={activeWorkspaces}
            workspaceChoices={workspaceChoices}
            initialAsk={initialAsk}
            onFirstSend={handleFirstSend}
            onOpenTrace={() => switchTab('trace')}
            onPickWorkspace={startNewInWorkspace}
          />
          <WorkspaceTabContent
            mode={mode}
            tab={tab}
            workspaceId={workspaceId}
            params={params}
            onRemoved={() => switchSession(null)}
          />
        </main>
      </div>
    </div>
  );
}

export { TABS };
