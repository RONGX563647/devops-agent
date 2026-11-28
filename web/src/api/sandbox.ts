/** 执行面 API（SPEC-0023）：状态 / 诊断 / 重试，只做契约封装。 */

import type { SandboxCheckReport, SandboxStatus } from '../types';
import { getJson, sendJson } from './http';

/** 只读状态：不触发初始化，可安全轮询。 */
export function fetchSandboxStatus(): Promise<SandboxStatus> {
  return getJson<SandboxStatus>('/api/sandbox/status');
}

/** 只读诊断：不建容器、不拉镜像。 */
export function runSandboxCheck(): Promise<SandboxCheckReport> {
  return sendJson<SandboxCheckReport>('/api/sandbox/check', 'POST');
}

/** 清缓存并重新探测 / 初始化；并发由后端合并。 */
export function retrySandbox(): Promise<SandboxStatus> {
  return sendJson<SandboxStatus>('/api/sandbox/retry', 'POST');
}
