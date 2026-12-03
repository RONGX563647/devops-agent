/** 侧栏宽度：拖拽、键盘步进与本地持久化。
 *
 * 状态与 ref 放在同一个 hook 里：连续 pointermove 需要同步读最新宽度，
 * 单独用 state 会读到上一帧。范围以「主区至少 420px」为上限动态收缩。
 */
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
    // 隐私模式或存储被禁用：宽度只在本次页面有效
  }
}

export function useSidebarWidth() {
  // width 为 null 表示没手动调过，此时沿用 CSS 默认值（窄屏 240px）。
  const [width, setWidth] = useState<number | null>(readSidebarWidth);
  const [resizing, setResizing] = useState(false);
  const asideRef = useRef<HTMLElement>(null);
  const widthRef = useRef<number | null>(width);
  const dragRef = useRef<{ pointerId: number; startX: number; startWidth: number } | null>(null);

  // 拖拽时锁住全局光标与文本选择：指针滑出侧栏也不会顺手选中正文。
  useEffect(() => {
    if (!resizing) return;
    document.body.classList.add('is-resizing-sidebar');
    return () => document.body.classList.remove('is-resizing-sidebar');
  }, [resizing]);

  // 窗口变窄时重新夹紧宽度，避免已保存的宽侧栏把主区挤没。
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

  /** 同步写回 ref 再进 state：连续 pointermove 里读到的永远是最新宽度。 */
  function applyWidth(next: number): number {
    const clamped = clampSidebarWidth(next);
    widthRef.current = clamped;
    setWidth(clamped);
    return clamped;
  }

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    // jsdom 没有布局，getBoundingClientRect 会返回 0，回退到状态 / 默认值。
    const startWidth =
      asideRef.current?.getBoundingClientRect().width || widthRef.current || SIDEBAR_DEFAULT;
    dragRef.current = { pointerId: event.pointerId, startX: event.clientX, startWidth };
    event.currentTarget.focus();
    event.preventDefault();
    // 指针捕获让指针离开手柄后仍能继续拖；不支持的环境退回普通事件流。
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

  /** 窗口分隔条键盘交互：左右步进，Home / End 直达两端。 */
  function resizeByKey(event: KeyboardEvent<HTMLDivElement>) {
    // 首次按键以真实渲染宽度为起点，窄屏下不会从 296px 突然跳变。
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
