import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from 'react';

export const SIDEBAR_MIN = 200;
export const SIDEBAR_MAX = 560;
export const SIDEBAR_DEFAULT = 296;
const SIDEBAR_STEP = 16;
const SIDEBAR_WIDTH_KEY = 'devops-agent:sidebar-width';

/** 窗口变窄时上限跟着收缩，但不低于下限。 */
export function maxSidebarWidth(): number {
  return Math.max(SIDEBAR_MIN, Math.min(SIDEBAR_MAX, window.innerWidth - 420));
}

function clampSidebarWidth(px: number): number {
  return Math.round(Math.min(maxSidebarWidth(), Math.max(SIDEBAR_MIN, px)));
}

function readSidebarWidth(): number | null {
  try {
    const saved = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
    return saved > 0 ? clampSidebarWidth(saved) : null;
  } catch {
    return null;
  }
}

function saveSidebarWidth(px: number): void {
  try {
    window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(px));
  } catch {
  }
}

export function useSidebarWidth() {
  const [width, setWidth] = useState<number | null>(readSidebarWidth);
  const [resizing, setResizing] = useState(false);
  const asideRef = useRef<HTMLElement>(null);
  const widthRef = useRef<number | null>(width);
  const dragRef = useRef<{ pointerId: number; startX: number; startWidth: number } | null>(null);

  useEffect(() => {
    if (!resizing) return;
    document.body.classList.add('is-resizing-sidebar');
    return () => document.body.classList.remove('is-resizing-sidebar');
  }, [resizing]);

  useEffect(() => {
    function onResize() {
      if (widthRef.current === null) return;
      const next = clampSidebarWidth(widthRef.current);
      widthRef.current = next;
      setWidth(next);
    }
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  function applyWidth(next: number): number {
    const clamped = clampSidebarWidth(next);
    widthRef.current = clamped;
    setWidth(clamped);
    return clamped;
  }

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    const startWidth =
      asideRef.current?.getBoundingClientRect().width || widthRef.current || SIDEBAR_DEFAULT;
    dragRef.current = { pointerId: event.pointerId, startX: event.clientX, startWidth };
    event.currentTarget.focus();
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    setResizing(true);
  }

  function moveResize(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    applyWidth(drag.startWidth + event.clientX - drag.startX);
  }

  function endResize(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragRef.current = null;
    setResizing(false);
    if (widthRef.current !== null) saveSidebarWidth(widthRef.current);
  }

  function resizeByKey(event: KeyboardEvent<HTMLDivElement>) {
    const current =
      asideRef.current?.getBoundingClientRect().width || widthRef.current || SIDEBAR_DEFAULT;
    let next: number | null = null;
    if (event.key === 'ArrowLeft') next = current - SIDEBAR_STEP;
    else if (event.key === 'ArrowRight') next = current + SIDEBAR_STEP;
    else if (event.key === 'Home') next = SIDEBAR_MIN;
    else if (event.key === 'End') next = maxSidebarWidth();
    if (next === null) return;
    event.preventDefault();
    saveSidebarWidth(applyWidth(next));
  }

  function resetWidth() {
    saveSidebarWidth(applyWidth(SIDEBAR_DEFAULT));
  }

  return {
    width,
    resizing,
    asideRef,
    minWidth: SIDEBAR_MIN,
    maxWidth: maxSidebarWidth(),
    defaultWidth: SIDEBAR_DEFAULT,
    startResize,
    moveResize,
    endResize,
    resizeByKey,
    resetWidth,
  };
}
