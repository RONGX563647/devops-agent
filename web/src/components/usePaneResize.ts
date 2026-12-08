import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
} from 'react';

const KEYBOARD_STEP = 16;

export interface PaneResizeOptions {
  storageKey: string;
  label: string;
  defaultWidth: number;
  minWidth: number;
  maxWidth: number;
  reserve: number;
}

interface DragState {
  pointerId: number;
  startX: number;
  startWidth: number;
}

function clampWidth(value: number, min: number, max: number): number {
  return Math.round(Math.min(max, Math.max(min, value)));
}

function readWidth(options: PaneResizeOptions): number {
  try {
    const saved = Number(window.localStorage.getItem(options.storageKey));
    return saved > 0
      ? clampWidth(saved, options.minWidth, options.maxWidth)
      : options.defaultWidth;
  } catch {
    return options.defaultWidth;
  }
}

function saveWidth(key: string, value: number): void {
  try {
    window.localStorage.setItem(key, String(value));
  } catch {}
}

export function usePaneResize(options: PaneResizeOptions) {
  const { storageKey, label, defaultWidth, minWidth, maxWidth, reserve } = options;
  const [width, setWidth] = useState(() => readWidth(options));
  const [resizing, setResizing] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const widthRef = useRef(width);
  const dragRef = useRef<DragState | null>(null);

  function upperBound(): number {
    const box = containerRef.current?.getBoundingClientRect().width;
    if (!box) return maxWidth;
    return Math.max(minWidth, Math.min(maxWidth, box - reserve));
  }

  function commit(next: number): number {
    const clamped = clampWidth(next, minWidth, upperBound());
    widthRef.current = clamped;
    setWidth(clamped);
    return clamped;
  }

  useEffect(() => {
    if (!resizing) return;
    document.body.classList.add('is-resizing-pane');
    return () => document.body.classList.remove('is-resizing-pane');
  }, [resizing]);

  useEffect(() => {
    function keepInBounds() {
      const box = containerRef.current?.getBoundingClientRect().width;
      if (!box) return;
      const max = Math.max(minWidth, Math.min(maxWidth, box - reserve));
      setWidth((current) => {
        const next = clampWidth(current, minWidth, max);
        widthRef.current = next;
        return next;
      });
    }
    keepInBounds();
    window.addEventListener('resize', keepInBounds);
    return () => window.removeEventListener('resize', keepInBounds);
  }, [minWidth, maxWidth, reserve]);

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startWidth: widthRef.current,
    };
    event.currentTarget.focus();
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    setResizing(true);
  }

  function moveResize(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    commit(drag.startWidth + event.clientX - drag.startX);
  }

  function endResize(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragRef.current = null;
    setResizing(false);
    saveWidth(storageKey, widthRef.current);
  }

  function resizeByKey(event: KeyboardEvent<HTMLDivElement>) {
    const current = widthRef.current;
    let next: number | null = null;
    if (event.key === 'ArrowLeft') next = current - KEYBOARD_STEP;
    else if (event.key === 'ArrowRight') next = current + KEYBOARD_STEP;
    else if (event.key === 'Home') next = minWidth;
    else if (event.key === 'End') next = upperBound();
    if (next === null) return;
    event.preventDefault();
    saveWidth(storageKey, commit(next));
  }

  function resetWidth() {
    saveWidth(storageKey, commit(defaultWidth));
  }

  const handleProps = {
    role: 'separator' as const,
    'aria-orientation': 'vertical' as const,
    'aria-label': label,
    'aria-valuemin': minWidth,
    'aria-valuemax': maxWidth,
    'aria-valuenow': width,
    tabIndex: 0,
    title: '拖动调整宽度，双击恢复默认',
    onPointerDown: startResize,
    onPointerMove: moveResize,
    onPointerUp: endResize,
    onPointerCancel: endResize,
    onLostPointerCapture: endResize,
    onDoubleClick: resetWidth,
    onKeyDown: resizeByKey,
  };

  const style = { '--pane-width': `${width}px` } as CSSProperties;

  return { width, resizing, containerRef, handleProps, style };
}
