/** 侧栏数据源的失败归因：把「加载失败」拆成三种完全不同的事。
 *
 * 这三种失败对用户的含义差得很远，混成一句话就会误导：
 * - `missing`：后端根本没有这个接口（老版本）。这时降级成只读列表是对的；
 * - `offline`：请求没到达后端（未启动 / 连接断开 / 代理报错）。等它起来就好，
 *   把它说成「工作区接口不可用」会让人去翻后端代码，其实只是没启动；
 * - `server`：后端在，但这一次 5xx。
 *
 * 另外只有前两者能靠「重试」解决，`missing` 重试一万次也不会变。
 */
import { ApiError } from '../api/http';

export type FailureKind = 'missing' | 'offline' | 'server' | 'unknown';

export interface Failure {
  kind: FailureKind;
  /** 拿不到状态码时为 null（请求根本没到后端）。 */
  status: number | null;
  /** 一句话说明发生了什么：给用户看，不含「请重试」这类没有信息量的话。 */
  text: string;
}

/** 后端把路由删了 / 未实现：这才是「老后端」的真实形状。 */
const MISSING = new Set([404, 405, 501]);

/** 传输层标注的「响应不是应用给的」：代理 / 网关自己拼的错误页。 */
function fromGateway(error: ApiError): boolean {
  const detail = error.detail as { upstream?: string } | null;
  return detail?.upstream === 'gateway';
}

export function failureOf(error: unknown): Failure {
  if (error instanceof ApiError) {
    const { status } = error;
    // 网关的 5xx 与后端的 5xx 处理方式相反：前者要等后端起来，后者要查后端日志。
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
  // fetch 自身失败（后端没起、代理断开、DNS 失败）抛 TypeError，没有状态码。
  if (error instanceof TypeError) {
    return { kind: 'offline', status: null, text: '连不上后端，请求没有到达服务' };
  }
  // 200 但响应体不是 JSON：多半是代理 / 网关返回了 HTML 错误页。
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
