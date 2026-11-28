/** 命令面板与聊天页之间的交接协议：只走 router state，不落 URL。 */
export interface SessionHandoff {
  workspaceId: string;
  message: string;
  /** 同一次交接的幂等标记：重复点击或 StrictMode 重放都不会发两轮。 */
  nonce: number;
}

export const LAST_WORKSPACE_KEY = 'devops:last-workspace';
export const PENDING_SESSION_KEY = 'devops:pending-session';
export const PENDING_TTL_MS = 5 * 60 * 1000;

export interface PendingSession {
  workspaceId: string;
  message: string;
  at: number;
}

export function readLastWorkspace(): string | null {
  try {
    return localStorage.getItem(LAST_WORKSPACE_KEY);
  } catch {
    return null;
  }
}

export function writeLastWorkspace(id: string): void {
  try {
    localStorage.setItem(LAST_WORKSPACE_KEY, id);
  } catch {
    // 存不进去不影响本次跳转。
  }
}

export function stashPending(session: PendingSession): void {
  try {
    sessionStorage.setItem(PENDING_SESSION_KEY, JSON.stringify(session));
  } catch {
    // 隐私模式忽略。
  }
}

/** 只读校验，不消费；用于挂载时判断是否需要恢复草稿。 */
export function peekPending(): PendingSession | null {
  try {
    const raw = sessionStorage.getItem(PENDING_SESSION_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as PendingSession;
    if (!value?.workspaceId || !value?.message) return null;
    if (Date.now() - value.at > PENDING_TTL_MS) return null;
    return value;
  } catch {
    return null;
  }
}

export function takePending(): PendingSession | null {
  const value = peekPending();
  try {
    sessionStorage.removeItem(PENDING_SESSION_KEY);
  } catch {
    // 忽略隐私模式异常。
  }
  return value;
}

/** 首轮发送已接管，刷新恢复的草稿不再需要。 */
export function clearPending(): void {
  try {
    sessionStorage.removeItem(PENDING_SESSION_KEY);
  } catch {
    // 忽略隐私模式异常。
  }
}
