import type { KeyboardEvent } from 'react';
import type { TraceStep, TraceTurn } from '../types';

export function buildCollapsed(
  shownTurns: TraceTurn[],
  overrides: Record<string, boolean>,
  lastIndex: number | undefined,
): Record<string, boolean> {
  const map: Record<string, boolean> = {};
  for (const turn of shownTurns) {
    map[turn.id] = overrides[turn.id] ?? turn.index !== lastIndex;
  }
  return map;
}

export function resolveActiveStepId(
  selectedStepId: string | null,
  selectedTurnId: string | null,
  selectedGroupKey: string | null,
  initial: { step: TraceStep } | null,
): string | null {
  if (selectedStepId) return selectedStepId;
  if (selectedTurnId === null && selectedGroupKey === null) return initial?.step.id ?? null;
  return null;
}

export function resolveActiveTurn(
  activeStep: TraceStep | null,
  shownTurns: TraceTurn[],
  selectedTurnId: string | null,
  hasGroup: boolean,
  fallbackTurn: TraceTurn | null,
): TraceTurn | null {
  const byStep = activeStep
    ? shownTurns.find((turn) => turn.items.some((step) => step.id === activeStep.id))
    : null;
  return (
    byStep ??
    shownTurns.find((turn) => turn.id === selectedTurnId) ??
    (hasGroup ? null : fallbackTurn) ??
    null
  );
}

function stepDelta(key: string): number | null {
  if (key === 'j' || key === 'ArrowDown') return 1;
  if (key === 'k' || key === 'ArrowUp') return -1;
  return null;
}

function neighborStepId(flat: TraceStep[], activeStepId: string | null, delta: number): string | null {
  const index = flat.findIndex((step) => step.id === activeStepId);
  const next = Math.min(flat.length - 1, Math.max(0, index + delta));
  return flat[next]?.id ?? null;
}

function bracketTurn(
  key: string,
  shownTurns: TraceTurn[],
  activeTurn: TraceTurn | null,
): TraceTurn | null {
  const current = Math.max(0, shownTurns.findIndex((turn) => turn.id === activeTurn?.id));
  const next =
    key === ']'
      ? Math.min(shownTurns.length - 1, current + 1)
      : Math.max(0, current - 1);
  return shownTurns[next] ?? null;
}

type KeyContext = {
  flat: TraceStep[];
  activeStepId: string | null;
  activeTurn: TraceTurn | null;
  shownTurns: TraceTurn[];
  focusSearch: () => void;
  pickStep: (id: string | null) => void;
  selectTurn: (turn: TraceTurn) => void;
  toggleTurn: (id: string) => void;
  clearSelection: () => void;
};

function handleStepKey(event: KeyboardEvent<HTMLDivElement>, ctx: KeyContext): boolean {
  const delta = stepDelta(event.key);
  if (delta === null) return false;
  event.preventDefault();
  ctx.pickStep(neighborStepId(ctx.flat, ctx.activeStepId, delta));
  return true;
}

function handleSearchKey(event: KeyboardEvent<HTMLDivElement>, ctx: KeyContext): boolean {
  if (event.key !== '/') return false;
  event.preventDefault();
  ctx.focusSearch();
  return true;
}

function handleTurnKey(event: KeyboardEvent<HTMLDivElement>, ctx: KeyContext): boolean {
  if (event.key !== '[' && event.key !== ']') return false;
  event.preventDefault();
  const turn = bracketTurn(event.key, ctx.shownTurns, ctx.activeTurn);
  if (turn) ctx.selectTurn(turn);
  return true;
}

function handleEnterKey(event: KeyboardEvent<HTMLDivElement>, ctx: KeyContext): boolean {
  if (event.key !== 'Enter') return false;
  if (ctx.activeTurn === null) return false;
  if (event.target instanceof HTMLButtonElement) return false;
  event.preventDefault();
  ctx.toggleTurn(ctx.activeTurn.id);
  return true;
}

export function handleTraceKey(event: KeyboardEvent<HTMLDivElement>, ctx: KeyContext): void {
  const target = event.target;
  if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) return;
  if (handleStepKey(event, ctx)) return;
  if (handleSearchKey(event, ctx)) return;
  if (handleTurnKey(event, ctx)) return;
  if (handleEnterKey(event, ctx)) return;
  if (event.key === 'Escape') ctx.clearSelection();
}
