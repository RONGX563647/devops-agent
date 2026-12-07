import { ApiError } from '../api/http';

export type FailureKind = 'missing' | 'offline' | 'server' | 'unknown';

export interface Failure {
  kind: FailureKind;
  status: number | null;
  text: string;
}

const MISSING = new Set([404, 405, 501]);

function fromGateway(error: ApiError): boolean {
  const detail = error.detail as { upstream?: string } | null;
  return detail?.upstream === 'gateway';
}

export function failureOf(error: unknown): Failure {
  if (error instanceof ApiError) {
    const { status } = error;
    if (fromGateway(error) && status >= 500) {
      return {
        kind: 'offline',
        status,
        text: `后端没连上（代理返回 HTTP ${status}），确认后端已启动`,
      };
    }
    if (MISSING.has(status)) return { kind: 'missing', status, text: `后端没有这个接口（HTTP ${status}）` };
    if (status >= 500) return { kind: 'server', status, text: `后端返回 HTTP ${status}` };
    return { kind: 'unknown', status, text: `请求失败（HTTP ${status}）` };
  }
  if (error instanceof TypeError) {
    return { kind: 'offline', status: null, text: '连不上后端，请求没有到达服务' };
  }
  if (error instanceof SyntaxError) {
    return { kind: 'unknown', status: null, text: '响应不是 JSON，可能被代理拦截' };
  }
  const text = error instanceof Error ? error.message : String(error);
  return { kind: 'unknown', status: null, text };
}

/** 值得自动重试的失败：后端回来 / 抖动过去就会好。`missing` 不在此列。 */
export function isTransient(failure: Failure): boolean {
  return failure.kind === 'offline' || failure.kind === 'server';
}
