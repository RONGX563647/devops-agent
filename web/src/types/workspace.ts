/** 工作区（SPEC-0020）与后端 Pydantic 响应对齐的前端类型。 */

export type WorkspaceStatus = 'active' | 'archived';
// worktree = 本地仓库上开的工作树（主检出不动），见 workspace/creation.py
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
  /** 上一个可进入的目录；已到白名单根时为 null（由后端判定，前端不拼路径）。 */
  parent?: string | null;
  /** 白名单根的 realpath，用于「一键跳转」。 */
  roots?: string[];
}

/** 落盘方式：`auto` = git 仓库开工作树、其余原地引用。 */
export type LocalLanding = 'auto' | 'worktree' | 'in_place';

export interface LocalWorkspaceSource {
  kind: 'local';
  path: string;
  /** 默认 `auto`：仓库开工作树，主检出不动。 */
  mode?: LocalLanding;
  /** 只对工作树生效：留空自动生成 `agent/<名字>-<后缀>`。 */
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
  /** 环境选择意图；为空时由后端按部署配置的沙箱模式判断兼容性。 */
  execution?: 'local' | 'docker' | 'opensandbox' | 'auto';
  source: LocalWorkspaceSource | GitWorkspaceSource;
}

/** 一条「工作区下的会话」：标题是后端截断后的最早一条输入。 */
export interface WorkspaceSessionItem {
  session_id: string;
  title: string;
  /** 最近一次运行时间；刚绑定还没跑过时回落到 bound_at。 */
  last_at: string;
  run_count: number;
  failed_count: number;
  bound_at: string;
  bound_by: string;
  /** 非空表示已归档：前端据此置灰并在「显示已归档」时渲染。 */
  archived_at?: string;
  /** 归属工作区；空串表示未归属（老会话），此时它在部署默认目录里跑。 */
  workspace_id?: string;
  workspace_name?: string;
  /** 该会话的执行目录（工作区根）。 */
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
  /** 是否已经建立过沙箱：`false` 时「首次对话时创建」与「本部署没有沙箱」要靠 execution 区分。 */
  bound: boolean;
  sandbox_id: string;
  /** 黄金镜像；换镜像必须重建实例（epoch + 1）。 */
  image: string;
  /** 第几代沙箱：平台回收后 +1，旧 seed 指纹同时作废。 */
  epoch: number;
  bind_key: string;
  /** 沙箱内的仓库根（`/workspace/repo`）；空串表示未绑定。 */
  repo_path: string;
  /** 最近一次 seed 成功的时间。 */
  seeded_at: string | null;
  /** 最近一次 patch 回灌的时间。 */
  last_sync_at: string | null;
  /** 非空表示上一次操作失败的原因码（如 `sandbox_seed_too_large`）。 */
  error_code: string;
}

/** 部署的生效执行面与绑定开关：决定「代码位置」怎么讲、要不要显示沙箱卡片。 */
export interface WorkspaceExecution {
  mode: 'local' | 'docker' | 'opensandbox' | 'auto';
  /** 关掉绑定后回滚到「一目录一沙箱」的旧语义，此时不显示绑定信息。 */
  binding: boolean;
}

/** 详情响应：在列表字段上多出会话数、长期记忆数与沙箱绑定。 */
export interface WorkspaceDetail extends WorkspaceSummary {
  /** 老后端没有这一段：前端按 local 处理，不要崩。 */
  execution?: WorkspaceExecution;
  /** 老后端没有这一段：按「未创建沙箱」处理。 */
  sandbox?: WorkspaceSandboxInfo;
}

/** patch 回灌的结果：`path` 为空表示这一轮没有改动（不是失败）。 */
export interface SandboxSyncResult {
  path: string;
  bytes: number;
  truncated: boolean;
  committed: boolean;
  /** 非空表示导不出历史（空仓 / 非 git），对应 400。 */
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
  /** 截断文件：只可读，不能 apply —— 应用必然失败。 */
  partial: boolean;
}

/** patch 列表响应；与后端 `git.list_artifacts()` 一一对应。 */
export interface WorkspaceArtifactList {
  items: WorkspaceArtifact[];
}
