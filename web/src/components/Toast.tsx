import { useEffect, useRef, useSyncExternalStore } from 'react';

export type ToastTone = 'ok' | 'error';

interface ToastItem {
  id: number;
  text: string;
  tone: ToastTone;
}

const DURATION = 3200;

let items: readonly ToastItem[] = [];
let seq = 0;
const listeners = new Set<() => void>();
const timers = new Map<number, ReturnType<typeof setTimeout>>();

function emit() {
  for (const listener of listeners) listener();
}

function schedule(id: number) {
  timers.set(
    id,
    globalThis.setTimeout(() => dismiss(id), DURATION),
  );
}

function dismiss(id: number) {
  const timer = timers.get(id);
  if (timer !== undefined) globalThis.clearTimeout(timer);
  timers.delete(id);
  const hadFocus =
    typeof document !== 'undefined' && Boolean(document.activeElement?.closest('.toast'));
  items = items.filter((item) => item.id !== id);
  emit();
  if (hadFocus) {
    globalThis.setTimeout(() => {
      (document.querySelector('.toast-close') as HTMLElement | null)?.focus();
    }, 0);
  }
}

function pause(id: number) {
  const timer = timers.get(id);
  if (timer === undefined) return;
  globalThis.clearTimeout(timer);
  timers.delete(id);
}

function resume(id: number) {
  if (timers.has(id) || !items.some((item) => item.id === id)) return;
  schedule(id);
}

/** 弹一条提示；重复消息也按次堆叠，方便确认每次操作都到达。 */
export function toast(text: string, tone: ToastTone = 'ok'): void {
  const id = (seq += 1);
  items = [...items, { id, text, tone }];
  emit();
  schedule(id);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function snapshot(): readonly ToastItem[] {
  return items;
}

/** 挂在 App 根部；空列表时不显示。 */
export function Toaster() {
  const list = useSyncExternalStore(subscribe, snapshot);
  const regionRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const region = regionRef.current;
    if (!region) return;
    if (list.length > 0) {
      if (typeof region.showPopover === 'function' && !region.matches(':popover-open')) {
        try {
          region.showPopover();
        } catch {
        }
      }
    } else if (typeof region.hidePopover === 'function' && region.matches(':popover-open')) {
      try {
        region.hidePopover();
      } catch {
      }
    }
  }, [list.length]);

  return (
    <div
      ref={regionRef}
      className="toaster"
      role="region"
      aria-label="通知"
      aria-live="polite"
      {...({ popover: 'manual' } as Record<string, string>)}
    >
      {list.map((item) => (
        <div
          key={item.id}
          className={`toast${item.tone === 'error' ? ' is-error' : ''}`}
          onFocus={() => pause(item.id)}
          onBlur={() => resume(item.id)}
        >
          <span className="toast-text">{item.text}</span>
          <button
            type="button"
            className="toast-close"
            aria-label="关闭通知"
            onClick={() => dismiss(item.id)}
          >
            ×
          </button>
        </div>
      ))}
    </div>
  );
}
