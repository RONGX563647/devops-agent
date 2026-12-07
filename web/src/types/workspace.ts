/** 工作区（SPEC-0020）与后端 Pydantic 响应对齐的前端类型。 */

export type WorkspaceStatus = 'active' | 'archived';
export type WorkspaceSource = 'local' | 'git' | 'worktree';

export interface WorkspaceSummary {
  id: string;
  name: string;
  owner: string;
  root_path: string;
  default_profile: string;
  status: WorkspaceStatus;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  source: WorkspaceSource | '';
  managed: boolean;
  remote_url: string;
  branch: string;
  base_commit: string;
  detected_git: boolean;
  session_count?: number;
  long_term_count?: number;
}

export interface WorkspaceList {
  items: WorkspaceSummary[];
}

export interface WorkspaceControl {
  enabled: boolean;
  allow_local_import: boolean;
  allow_git_import: boolean;
  allowed_local_roots: string[];
  git_available: boolean;
  max_workspaces: number;
  default_profile: string;
}

export interface BrowseItem {
  name: string;
  path: string;
}

export interface BrowseResult {
  root: string;
  items: BrowseItem[];
  parent?: string | null;
  roots?: string[];
}

/** 落盘方式：`auto` = git 仓库开工作树、其余原地引用。 */
export type LocalLanding = 'auto' | 'worktree' | 'in_place';

export interface LocalWorkspaceSource {
  kind: 'local';
  path: string;
  mode?: LocalLanding;
  branch?: string;
}

export interface GitWorkspaceSource {
  kind: 'git';
  url: string;
  branch?: string;
  credential_ref?: string;
  depth?: number;
}

/** 固定 workspace scope 的长期记忆条目；只取展示需要的字段。 */
export interface WorkspaceMemoryItem {
  id: number;
  kind: string;
  text: string;
  hits: number;
  created_at: string;
}

export interface WorkspaceMemoryPage {
  workspace_id: string;
  scope: string;
  scope_id: string;
  items: WorkspaceMemoryItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface CreateWorkspaceRequest {
  name: string;
  default_profile?: string;
  execution?: 'local' | 'docker' | 'opensandbox' | 'auto';
  source: LocalWorkspaceSource | GitWorkspaceSource;
}

/** 一条「工作区下的会话」：标题是后端截断后的最早一条输入。 */
export interface WorkspaceSessionItem {
  session_id: string;
  title: string;
  last_at: string;
  run_count: number;
  failed_count: number;
  bound_at: string;
  bound_by: string;
  archived_at?: string;
  workspace_id?: string;
  workspace_name?: string;
  root_path?: string;
  source?: string;
  branch?: string;
}

export interface WorkspaceSessionPage {
  workspace_id: string;
  items: WorkspaceSessionItem[];
  total: number;
  limit: number;
  offset: number;
}

/** 分组视图里的一栏：工作区本身 + 它最近的几条会话。 */
export interface WorkspaceSessionGroup extends WorkspaceSummary {
  session_count: number;
  sessions: WorkspaceSessionItem[];
}

/** 左栏一次拿全量分组；`unbound` 是没有归属行的老会话。 */
export interface WorkspaceSessionBoard {
  items: WorkspaceSessionGroup[];
  unbound: WorkspaceSessionItem[];
}

/** 沙箱绑定状态机（SPEC-0026 §4.2）。`none` = 从未创建，宿主就是唯一副本。 */
export type WorkspaceSandboxState = 'none' | 'provisioning' | 'ready' | 'paused' | 'lost' | 'deleting';

/** 一工作区一沙箱的绑定投影；字段与后端 `sandbox.summary()` 一一对应。 */
export interface WorkspaceSandboxInfo {
  state: WorkspaceSandboxState;
  bound: boolean;
  sandbox_id: string;
  image: string;
  epoch: number;
  bind_key: string;
  repo_path: string;
  seeded_at: string | null;
  last_sync_at: string | null;
  error_code: string;
}

/** 部署的生效执行面与绑定开关：决定「代码位置」怎么讲、要不要显示沙箱卡片。 */
export interface WorkspaceExecution {
  mode: 'local' | 'docker' | 'opensandbox' | 'auto';
  binding: boolean;
}

/** 详情响应：在列表字段上多出会话数、长期记忆数与沙箱绑定。 */
export interface WorkspaceDetail extends WorkspaceSummary {
  execution?: WorkspaceExecution;
  sandbox?: WorkspaceSandboxInfo;
}

/** patch 回灌的结果：`path` 为空表示这一轮没有改动（不是失败）。 */
export interface SandboxSyncResult {
  path: string;
  bytes: number;
  truncated: boolean;
  committed: boolean;
  code?: string;
}

/** 手动同步的入参：会话决定取哪棵树，reason 决定 patch 文件名。 */
export interface SandboxSyncRequest {
  session_id?: string;
  reason?: 'manual' | 'run_end' | 'session_archive' | 'delete' | 'pre_reap';
}

/** 一份回灌 patch 的元信息。`partial=true` 表示内容被截断，不能直接应用。 */
export interface WorkspaceArtifact {
  name: string;
  bytes: number;
  modified_at: string;
  partial: boolean;
}

/** patch 列表响应；与后端 `git.list_artifacts()` 一一对应。 */
export interface WorkspaceArtifactList {
  items: WorkspaceArtifact[];
}
