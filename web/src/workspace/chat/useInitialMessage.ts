import { useEffect, useRef } from 'react';

/** 命令面板交接：挂载后自动发首条消息。
 *
 * ref 挡住 StrictMode 的 effect 重放；sessionStorage 的草稿也只会被消费一次。
 */
export function useInitialMessage(
  message: string | undefined,
  enabled: boolean,
  send: (text: string) => void,
): void {
  const sent = useRef(false);
  useEffect(() => {
    if (!message || !enabled || sent.current) return;
    sent.current = true;
    send(message);
    // send 依赖会话的实时状态，这里只允许在首帧触发一次。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [message, enabled]);
}
