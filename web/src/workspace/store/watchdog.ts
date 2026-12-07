import { finalize, type Entry } from './state';

const FIRST_EVENT_MS = 90_000;
const IDLE_MS = 45_000;
const WATCHDOG_TICK_MS = 5_000;

/** 看门狗句柄：touch() 在任意字节到达时调用；dispose() 在流收尾时清理。 */
export interface Watchdog {
  touch: () => void;
  dispose: () => void;
}

/** 建立流看门狗：字节层保活 + 首包/静默双阈值 + 回前台重校准。 */
export function startWatchdog(
  entry: Entry,
  generation: number,
  controller: AbortController,
): Watchdog {
  let lastEventAt = Date.now();
  let firstByteSeen = false;

  const expire = () => {
    if (generation !== entry.generation || !entry.running) return;
    const limit = firstByteSeen ? IDLE_MS : FIRST_EVENT_MS;
    if (Date.now() - lastEventAt < limit) return;
    entry.stream = {
      ...entry.stream,
      error: `服务端 ${Math.round(limit / 1000)} 秒无响应，已断开`,
      running: false,
    };
    controller.abort();
    finalize(entry, 'error');
  };

  const timer = setInterval(expire, WATCHDOG_TICK_MS);
  const onVisible = () => {
    if (document.visibilityState !== 'visible') return;
    if (generation !== entry.generation || !entry.running) return;
    if (Date.now() - lastEventAt < IDLE_MS) lastEventAt = Date.now();
  };
  document.addEventListener('visibilitychange', onVisible);

  return {
    touch: () => {
      lastEventAt = Date.now();
      firstByteSeen = true;
    },
    dispose: () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    },
  };
}
