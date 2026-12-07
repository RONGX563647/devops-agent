import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchContext, fetchRuns } from '../api/client';
import { Skeleton } from '../components/Skeleton';
import { StatusBadge } from '../components/StatusBadge';
import type { Run, TraceStep, TraceTurn } from '../types';
import { RunTrace } from './RunTrace';
import { useSession } from './store/state';
import { buildLanes, turnsFromMessages } from './traceData/build';
import { groupCalls, isErrorStep } from './traceData/calls';
import { traceStats } from './traceData/stats';
import { TraceInspector } from './TraceInspector';
import { TraceLanes } from './TraceLanes';
import { TraceList, type TraceMode } from './traceViews/TraceList';
import { TraceToolbar } from './traceViews/TraceToolbar';
import { TraceStatusBar } from './traceViews/TraceStatusBar';
import { formatClock, formatDateTime, formatDuration } from './time';
import {
  buildCollapsed,
  handleTraceKey,
  resolveActiveStepId,
  resolveActiveTurn,
} from './traceNavigation';

interface Props {
  session: string | null;
  onAsk?: (text: string) => void;
}

function collapseKey(session: string): string {
  return `trace:collapsed:${session}`;
}

function loadCollapsed(session: string): Record<string, boolean> {
  try {
    const raw = sessionStorage.getItem(collapseKey(session));
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    return Object.fromEntries(
      Object.entries(parsed as Record<string, unknown>).map(([key, value]) => [key, Boolean(value)]),
    );
  } catch {
    return {};
  }
}

function saveCollapsed(session: string, value: Record<string, boolean>): void {
  try {
    sessionStorage.setItem(collapseKey(session), JSON.stringify(value));
  } catch {
  }
}

function RunTable({
  items,
  showSession,
  onSelect,
}: {
  items: Run[];
  showSession: boolean;
  onSelect: (id: number) => void;
}) {
  return (
    <table className="data-table">
      <thead>
        <tr>
          <th>ID</th>
          {showSession && <th>会话</th>}
          <th>域</th><th>状态</th><th>健康分</th><th>耗时</th><th>Token</th><th>开始时间</th>
        </tr>
      </thead>
      <tbody>
        {items.map((run) => (
          <tr key={run.id} className="trace-row" onClick={() => onSelect(run.id)}>
            <td>#{run.id}</td>
            {showSession && <td>{run.session_id}</td>}
            <td>{run.domain}</td>
            <td><StatusBadge status={run.status} /></td>
            <td>{run.health_score ?? '—'}</td>
            <td>{run.duration_ms === null ? '—' : formatDuration(run.duration_ms)}</td>
            <td>{run.total_tokens}</td>
            <td className="muted">{formatDateTime(run.started_at)}</td>
          </tr>
        ))}
        {items.length === 0 && (
          <tr>
            <td colSpan={showSession ? 8 : 7} className="muted">该会话暂无运行记录。</td>
          </tr>
        )}
      </tbody>
    </table>
  );
}

function slowestStep(turns: TraceTurn[]): { step: TraceStep; turn: TraceTurn } | null {
  let best: { step: TraceStep; turn: TraceTurn } | null = null;
  for (const turn of turns) {
    for (const step of turn.items) {
      if (step.synthetic || step.timing.source === 'estimated') continue;
      if (!best || step.durationMs > best.step.durationMs) best = { step, turn };
    }
  }
  return best;
}

function onlyFailedSteps(turns: TraceTurn[]): TraceTurn[] {
  return turns
    .map((turn) => ({ ...turn, items: turn.items.filter(isErrorStep) }))
    .filter((turn) => turn.items.length > 0);
}

function SessionTrace({
  session,
  runs,
  runsLoading,
  runsError,
  onOpenRun,
  onAsk,
}: {
  session: string;
  runs: Run[];
  runsLoading: boolean;
  runsError: boolean;
  onOpenRun: (id: number) => void;
  onAsk?: (text: string) => void;
}) {
  const view = useSession(session);
  const [mode, setMode] = useState<'trace' | 'runs'>('trace');
  const [layout, setLayout] = useState<TraceMode>('turn');
  const [query, setQuery] = useState('');
  const [ask, setAsk] = useState('');
  const [selectedStepId, setSelectedStepId] = useState<string | null>(null);
  const [selectedTurnId, setSelectedTurnId] = useState<string | null>(null);
  const [selectedGroupKey, setSelectedGroupKey] = useState<string | null>(null);
  const [overrides, setOverrides] = useState<Record<string, boolean>>(() => loadCollapsed(session));
  const [onlyErrors, setOnlyErrors] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    saveCollapsed(session, overrides);
  }, [session, overrides]);

  const context = useQuery({
    queryKey: ['agent-context', session],
    queryFn: () => fetchContext(session),
    staleTime: 5 * 60_000,
    retry: false,
  });
  const turns = useMemo(() => turnsFromMessages(view.messages), [view.messages]);
  const lanes = useMemo(() => buildLanes(turns), [turns]);
  const stats = useMemo(() => traceStats(turns, lanes), [turns, lanes]);
  const initial = useMemo(() => slowestStep(turns), [turns]);

  const shownTurns = useMemo(
    () => (onlyErrors ? onlyFailedSteps(turns) : turns),
    [turns, onlyErrors],
  );
  const groups = useMemo(() => groupCalls(shownTurns), [shownTurns]);
  const activeGroup = selectedGroupKey
    ? groups.find((group) => group.key === selectedGroupKey) ?? null
    : null;

  const lastIndex = shownTurns[shownTurns.length - 1]?.index;
  const collapsed = useMemo(
    () => buildCollapsed(shownTurns, overrides, lastIndex),
    [shownTurns, overrides, lastIndex],
  );

  const flat = useMemo(() => shownTurns.flatMap((turn) => turn.items), [shownTurns]);
  const activeStepId = resolveActiveStepId(selectedStepId, selectedTurnId, selectedGroupKey, initial);
  const activeStep = flat.find((step) => step.id === activeStepId) ?? null;
  const fallbackTurn = shownTurns.find((turn) => turn.id === initial?.turn.id) ?? null;
  const activeTurn = resolveActiveTurn(
    activeStep,
    shownTurns,
    selectedTurnId,
    activeGroup !== null,
    fallbackTurn,
  );

  function toggleTurn(id: string) {
    setOverrides((prev) => ({ ...prev, [id]: !(prev[id] ?? collapsed[id] ?? false) }));
  }

  function setAllCollapsed(value: boolean) {
    setOverrides(Object.fromEntries(shownTurns.map((turn) => [turn.id, value])));
  }

  function toggleAllTurns() {
    const anyExpanded = shownTurns.some((turn) => !collapsed[turn.id]);
    setAllCollapsed(anyExpanded);
  }

  function activate(key: TraceMode) {
    if (key === 'turn' && layout === 'turn') {
      toggleAllTurns();
      return;
    }
    setLayout(key);
    if (key !== 'call') setSelectedGroupKey(null);
  }

  function selectStep(step: TraceStep) {
    setSelectedStepId(step.id);
    setSelectedTurnId(null);
    setSelectedGroupKey(null);
  }

  function selectTurn(turn: TraceTurn) {
    setSelectedTurnId(turn.id);
    setSelectedStepId(null);
    setSelectedGroupKey(null);
  }

  function selectGroup(key: string) {
    setSelectedGroupKey(key);
    setSelectedTurnId(null);
    setSelectedStepId(null);
  }

  function submitAsk() {
    const text = ask.trim();
    if (!text || !onAsk) return;
    setAsk('');
    onAsk(text);
  }

  return (
    <div
      className="ws-trace"
      onKeyDown={(event) =>
        handleTraceKey(event, {
          flat,
          activeStepId,
          activeTurn,
          shownTurns,
          focusSearch: () => searchRef.current?.focus(),
          pickStep: (id) => {
            setSelectedTurnId(null);
            setSelectedGroupKey(null);
            setSelectedStepId(id);
          },
          selectTurn,
          toggleTurn,
          clearSelection: () => {
            setSelectedStepId(null);
            setSelectedTurnId(null);
            setSelectedGroupKey(null);
          },
        })
      }
    >
      <div className="ws-trace-head">
        <div>
          <h2 className="ws-trace-title">会话轨迹</h2>
          <p className="ws-trace-sub mono">
            {turns.length} 轮 · {stats.modelCalls} 次模型 · {stats.tools} 次工具 · 实测{' '}
            {formatDuration(stats.measuredMs)} · 墙钟 {formatDuration(stats.wallMs)}
            {view.running ? ' · 生成中' : ''}
          </p>
        </div>
        <div className="ws-trace-switch">
          <button className={mode === 'trace' ? 'active' : ''} onClick={() => setMode('trace')}>
            会话轨迹
          </button>
          <button className={mode === 'runs' ? 'active' : ''} onClick={() => setMode('runs')}>
            运行记录 {runs.length}
          </button>
        </div>
      </div>

      {mode === 'runs' ? (
        <div className="ws-runs">
          {runsError && <p className="query-error">运行记录加载失败。</p>}
          {runsLoading && runs.length === 0 ? (
            <Skeleton lines={4} />
          ) : (
            <RunTable items={runs} showSession={false} onSelect={onOpenRun} />
          )}
        </div>
      ) : (
        <>
          <TraceToolbar
            layout={layout}
            onSelectMode={activate}
            onlyErrors={onlyErrors}
            onToggleOnlyErrors={() => setOnlyErrors((value) => !value)}
            query={query}
            onQueryChange={setQuery}
            searchRef={searchRef}
          />

          <TraceLanes
            lanes={lanes}
            activeStepId={activeStepId}
            onSelect={(id) => {
              const step = flat.find((item) => item.id === id);
              if (step) selectStep(step);
            }}
          />

          <div className="trace-body" tabIndex={0} role="group" aria-label="轨迹步骤">
            <div className="trace-scroll">
              <TraceList
                turns={shownTurns}
                mode={layout}
                query={query}
                activeStepId={activeStepId}
                activeTurnId={activeTurn?.id ?? null}
                activeGroupKey={selectedGroupKey}
                context={context.data ?? null}
                collapsed={collapsed}
                onToggleTurn={toggleTurn}
                onSelectStep={selectStep}
                onSelectTurn={selectTurn}
                onSelectGroup={(group) => selectGroup(group.key)}
                onlyErrors={onlyErrors}
              />
            </div>
            <TraceInspector
              key={activeGroup ? `group:${activeGroup.key}` : activeStep?.id ?? 'turn'}
              step={activeStep}
              turn={activeTurn}
              group={activeGroup}
              totalMs={stats.measuredMs}
              profile={context.data?.profile}
              context={context.data ?? null}
              turns={turns}
              onSelectStep={selectStep}
            />
          </div>

          <TraceStatusBar stats={stats} running={view.running} />

          {onAsk && (
            <div className="trace-ask">
              <input
                value={ask}
                onChange={(e) => setAsk(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    submitAsk();
                  }
                }}
                placeholder="继续追问，回车发送并回到对话…"
                aria-label="继续追问"
              />
              <button type="button" onClick={submitAsk} disabled={!ask.trim()}>
                发送
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function TraceTab({ session, onAsk }: Props) {
  const [selected, setSelected] = useState<number | null>(null);
  const runs = useQuery({
    queryKey: ['runs', 'trace', session],
    queryFn: () => fetchRuns({ limit: 200 }),
    refetchInterval: 5000,
  });
  const all = runs.data?.items ?? [];
  const items = session === null ? all : all.filter((run) => run.session_id === session);

  if (selected !== null) {
    return <RunTrace runId={selected} onClose={() => setSelected(null)} />;
  }

  if (session === null) {
    return (
      <div className="page">
        <p className="subtitle">全部会话 · 点击运行查看轨迹与健康分</p>
        {runs.isError && <p className="query-error">运行记录加载失败。</p>}
        {runs.isLoading && all.length === 0 ? (
          <Skeleton lines={4} />
        ) : (
          <RunTable items={items} showSession onSelect={setSelected} />
        )}
      </div>
    );
  }

  return (
    <SessionTrace
      key={session}
      session={session}
      runs={items}
      runsLoading={runs.isLoading}
      runsError={runs.isError}
      onOpenRun={setSelected}
      onAsk={onAsk}
    />
  );
}

export { formatClock };
