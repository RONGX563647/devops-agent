/** 执行面状态（GET /api/sandbox/status）：与后端 manager.status() 对齐。 */

export type SandboxMode = 'local' | 'docker' | 'opensandbox';
export type SandboxState = 'unknown' | 'checking' | 'ready' | 'degraded' | 'failed';
export type IsolationLevel = 'none' | 'container' | 'remote';

/** 单个工作区的执行面状态；多工作区时逐目录给出，不互相覆盖。 */
export interface SandboxWorkspaceStatus {
  host_workdir: string;
  effective: SandboxMode | 'mixed';
  isolation: IsolationLevel;
  state: SandboxState;
  degraded: boolean;
  code: string;
  message: string;
  hint: string;
  retryable: boolean;
  init_ms: number;
  sandbox_id: string;
}

export interface SandboxProgress {
  stage: string;
  elapsed_ms: number;
}

/** 状态接口的完整响应。`effective` 是真实生效模式，`requested` 只表示配置。 */
export interface SandboxStatus {
  requested: string;
  mode: string;
  effective: SandboxMode | 'mixed';
  provider: string;
  isolation: IsolationLevel;
  state: SandboxState;
  required: boolean;
  degraded: boolean;
  reason: string;
  code: string;
  message: string;
  hint: string;
  retryable: boolean;
  checked_at?: string;
  init_ms: number;
  containers: number;
  progress: SandboxProgress;
  workspaces: SandboxWorkspaceStatus[];
}

export type CheckStatus = 'pass' | 'fail' | 'skip';

/** 一条只读诊断项；`fail` 必带 `fix`（可复制命令或一句话动作）。 */
export interface SandboxCheck {
  id: string;
  label: string;
  status: CheckStatus;
  detail?: string;
  fix?: string;
}

export interface SandboxCheckReport {
  checked_at: string;
  checks: SandboxCheck[];
}
