import { Link } from 'react-router-dom';
import type {
  WorkspaceDetail as WorkspaceDetailData,
  WorkspaceMemoryItem,
  WorkspaceSandboxInfo,
  WorkspaceSessionItem,
} from '../../types';
import { formatAgo, formatDateTime } from '../../workspace/time';
import { ArchiveIcon, CheckIcon, CopyIcon, GitIcon, FolderIcon, RestoreIcon, TrashIcon } from './icons';
import { MEMORY_KIND_LABEL, shortPath, sourceLabel } from './meta';

const SANDBOX_STATE_LABEL: Record<string, string> = {
  none: '未创建',
  provisioning: '准备中',
  ready: '就绪',
  paused: '已挂起',
  lost: '已回收',
  deleting: '销毁中',
};

const SANDBOX_STATE_TONE: Record<string, string> = {
  ready: 'is-ok',
  paused: 'is-warn',
  lost: 'is-warn',
  deleting: 'is-warn',
};

function codeHint(mode: string, isWorktree: boolean): string {
  if (mode === 'opensandbox') {
    return '会话在远端沙箱里执行：仓库是沙箱内的 /workspace/repo，这个宿主目录只在 seed 与回灌时用到。改动要经过一次「同步改动」才出现在这里。';
  }
  if (mode === 'docker') {
    return '会话在容器里执行：这个目录挂载到容器的 /workspace，改动会立刻落在这里。';
  }
  return `会话就在这个目录里执行：shell 的工作目录与文件工具的路径基准都是它。${
    isWorktree ? '这是主仓库的一个工作树，你的检出不受影响。' : ''
  }`;
}

function stampLabel(value: string | null | undefined): string {
  return value ? formatDateTime(value) : '—';
}

function DetailSkeleton() {
  return (
    <div className="wsp-detail" aria-busy="true">
      <div className="wsp-skel wsp-skel-title" />
      <div className="wsp-skel wsp-skel-line" />
      <div className="wsp-skel wsp-skel-card" />
    </div>
  );
}

interface HeaderProps {
  item: WorkspaceDetailData;
  archived: boolean;
  git: boolean;
  busy: boolean;
  onRestore: () => void;
  onArchive: () => void;
  onAskDelete: () => void;
}

export function DetailHeader({ item, archived, git, busy, onRestore, onArchive, onAskDelete }: HeaderProps) {
  return (
    <header className="wsp-detail-head">
      <div className="wsp-detail-title">
        <p className="wsp-crumb">
          工作区<span aria-hidden="true">/</span>
          {sourceLabel(item)}
        </p>
        <h1>
          {item.name}
          {archived ? <span className="wsp-pill is-warn">已归档</span> : null}
        </h1>
        <p className="wsp-lede">
          {git
            ? '从远端克隆到受管目录，删除工作区会连带清理副本。'
            : '原地引用已有目录，删除工作区只注销登记，不动文件。'}
        </p>
      </div>
      <div className="wsp-detail-actions">
        {archived ? (
          <button type="button" className="wsp-btn" disabled={busy} onClick={onRestore}>
            <RestoreIcon />
            恢复
          </button>
        ) : (
          <button type="button" className="wsp-btn" disabled={busy} onClick={onArchive}>
            <ArchiveIcon />
            归档
          </button>
        )}
        <button type="button" className="wsp-btn is-danger" disabled={busy} onClick={onAskDelete}>
          <TrashIcon />
          删除
        </button>
      </div>
    </header>
  );
}

interface CodeSectionProps {
  item: WorkspaceDetailData;
  git: boolean;
  mode: string;
  copied: boolean;
  onCopy: () => void;
}

export function CodeSection({ item, git, mode, copied, onCopy }: CodeSectionProps) {
  return (
    <section className="wsp-card" aria-labelledby="wsp-code-title">
      <div className="wsp-card-head">
        <h2 id="wsp-code-title">代码位置</h2>
        <span className={`wsp-card-tag${git ? ' is-git' : ''}`}>
          {git ? <GitIcon size={13} /> : <FolderIcon size={13} />}
          {git ? '受管克隆' : item.source === 'worktree' ? '工作树' : '原地引用'}
        </span>
      </div>
      <div className="wsp-path">
        <code title={item.root_path}>{item.root_path}</code>
        <button type="button" className="wsp-icon-btn" onClick={onCopy}>
          {copied ? <CheckIcon /> : <CopyIcon />}
          <span className="sr-only">{copied ? '已复制' : '复制路径'}</span>
        </button>
      </div>
      <p className="wsp-field-hint">{codeHint(mode, item.source === 'worktree')}</p>
      <dl className="wsp-dl">
        {git ? (
          <>
            <div>
              <dt>远端</dt>
              <dd className="wsp-mono">{item.remote_url || '—'}</dd>
            </div>
            <div>
              <dt>分支</dt>
              <dd className="wsp-mono">{item.branch || '默认分支'}</dd>
            </div>
            <div>
              <dt>基线提交</dt>
              <dd className="wsp-mono">{item.base_commit ? item.base_commit.slice(0, 10) : '—'}</dd>
            </div>
          </>
        ) : (
          <>
            <div>
              <dt>目录名</dt>
              <dd className="wsp-mono">{shortPath(item.root_path, 3)}</dd>
            </div>
            <div>
              <dt>Git 状态</dt>
              <dd>{item.detected_git ? `是 · ${item.branch || '未知分支'}` : '不是 Git 仓库'}</dd>
            </div>
          </>
        )}
        <div>
          <dt>登记时间</dt>
          <dd className="wsp-mono">{formatDateTime(item.created_at)}</dd>
        </div>
      </dl>
    </section>
  );
}

interface SandboxSectionProps {
  sandbox: WorkspaceSandboxInfo | undefined;
  sandboxState: string;
  busy: boolean;
  onSync: () => void;
  onRebuild: () => void;
  onSuspend: () => void;
}

export function SandboxSection({
  sandbox,
  sandboxState,
  busy,
  onSync,
  onRebuild,
  onSuspend,
}: SandboxSectionProps) {
  const tone = SANDBOX_STATE_TONE[sandboxState];
  return (
    <section className="wsp-card" aria-labelledby="wsp-sandbox-title">
      <div className="wsp-card-head">
        <h2 id="wsp-sandbox-title">执行沙箱</h2>
        <span className={`wsp-card-tag${tone ? ` ${tone}` : ''}`}>
          {SANDBOX_STATE_LABEL[sandboxState] ?? sandboxState}
        </span>
      </div>
      <p className="wsp-field-hint">
        一个工作区对应一台沙箱：代码在首次对话时推过去，之后每轮把改动取回来。
        沙箱可能被平台按空闲时长回收，回收后下一次对话会自动重建并重播代码。
      </p>
      <dl className="wsp-dl">
        <div>
          <dt>仓库位置</dt>
          <dd className="wsp-mono">{sandbox?.repo_path || '—'}</dd>
        </div>
        <div>
          <dt>沙箱 ID</dt>
          <dd className="wsp-mono">{sandbox?.sandbox_id || '尚未创建'}</dd>
        </div>
        <div>
          <dt>镜像</dt>
          <dd className="wsp-mono">{sandbox?.image || '—'}</dd>
        </div>
        <div>
          <dt>第几代</dt>
          <dd>{sandbox?.epoch ?? 0}</dd>
        </div>
        <div>
          <dt>最近播种</dt>
          <dd className="wsp-mono">{stampLabel(sandbox?.seeded_at)}</dd>
        </div>
        <div>
          <dt>最近回灌</dt>
          <dd className="wsp-mono">{stampLabel(sandbox?.last_sync_at)}</dd>
        </div>
      </dl>
      {sandbox?.error_code ? (
        <p className="wsp-alert" role="status">
          上一次操作失败：{sandbox.error_code}
        </p>
      ) : null}
      <div className="wsp-detail-actions">
        <button type="button" className="wsp-btn" disabled={busy} onClick={onSync}>
          同步改动
        </button>
        <button type="button" className="wsp-btn" disabled={busy} onClick={onRebuild}>
          重建沙箱
        </button>
        <button
          type="button"
          className="wsp-btn"
          disabled={busy || sandboxState === 'none'}
          onClick={onSuspend}
        >
          挂起
        </button>
      </div>
    </section>
  );
}

interface StatsRowProps {
  sessions: number;
  memoryCount: number;
  profile: string | null | undefined;
}

export function StatsRow({ sessions, memoryCount, profile }: StatsRowProps) {
  return (
    <div className="wsp-stats">
      <div className="wsp-stat">
        <span className="wsp-stat-value">{sessions}</span>
        <span className="wsp-stat-label">绑定会话</span>
      </div>
      <div className="wsp-stat">
        <span className="wsp-stat-value">{memoryCount}</span>
        <span className="wsp-stat-label">长期记忆</span>
      </div>
      <div className="wsp-stat">
        <span className="wsp-stat-value is-text">{profile || '—'}</span>
        <span className="wsp-stat-label">默认档位</span>
      </div>
    </div>
  );
}

interface MemorySectionProps {
  memories: WorkspaceMemoryItem[];
  loading: boolean;
  total: number;
}

export function MemorySection({ memories, loading, total }: MemorySectionProps) {
  const tag = loading ? '读取中…' : memories.length > 0 ? `最近 ${memories.length} 条 / 共 ${total} 条` : `共 ${total} 条`;
  return (
    <section className="wsp-card" aria-labelledby="wsp-memory-title">
      <div className="wsp-card-head">
        <h2 id="wsp-memory-title">长期记忆</h2>
        <span className="wsp-card-tag">{tag}</span>
      </div>
      {memories.length > 0 ? (
        <ul className="wsp-memory">
          {memories.map((memory) => (
            <li key={memory.id}>
              <span className="wsp-memory-kind">{MEMORY_KIND_LABEL[memory.kind] ?? memory.kind}</span>
              <span className="wsp-memory-text" title={memory.text}>
                {memory.text}
              </span>
              <span className="wsp-memory-time">{formatAgo(memory.created_at)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="wsp-memory-empty">
          {loading
            ? '正在读取这个工作区的长期记忆…'
            : '还没有长期记忆：对话里值得留下的结论会自动写进来，跨会话共享。'}
        </p>
      )}
    </section>
  );
}

interface SessionsSectionProps {
  sessions: WorkspaceSessionItem[];
  loading: boolean;
  total: number;
}

export function SessionsSection({ sessions, loading, total }: SessionsSectionProps) {
  return (
    <section className="wsp-card" aria-labelledby="wsp-sessions-title">
      <div className="wsp-card-head">
        <h2 id="wsp-sessions-title">最近会话</h2>
        <span className="wsp-card-tag">{loading ? '读取中…' : `共 ${total} 个`}</span>
      </div>
      {sessions.length > 0 ? (
        <ul className="wsp-sessions">
          {sessions.map((session) => (
            <li key={session.session_id}>
              <Link className="wsp-session-link" to={`/?session=${encodeURIComponent(session.session_id)}`}>
                <span className="wsp-session-title" title={session.title}>
                  {session.title || '未命名会话'}
                </span>
                <span className="wsp-session-meta">
                  {session.run_count} 次运行
                  {session.failed_count ? ` · ${session.failed_count} 次失败` : ''}
                  {session.last_at ? ` · ${formatAgo(session.last_at)}` : ''}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="wsp-memory-empty">
          {loading
            ? '正在读取这个工作区的会话…'
            : '还没有会话：在左栏点这个工作区名，新开一条就会归到这里。'}
        </p>
      )}
    </section>
  );
}

interface DeleteConfirmProps {
  item: WorkspaceDetailData;
  git: boolean;
  sessionCount: number;
  sandboxState: string;
  force: boolean;
  busy: boolean;
  onForceChange: (force: boolean) => void;
  onCancel: () => void;
  onConfirm: () => void;
}

export function DeleteConfirm({
  item,
  git,
  sessionCount,
  sandboxState,
  force,
  busy,
  onForceChange,
  onCancel,
  onConfirm,
}: DeleteConfirmProps) {
  return (
    <div className="wsp-confirm" role="alertdialog" aria-labelledby="wsp-confirm-title">
      <h2 id="wsp-confirm-title">删除「{item.name}」？</h2>
      <p>
        {git
          ? '受管克隆会被一并清理；若还有未提交改动，会先返回脏文件列表而不是直接删。'
          : '只注销登记，目录与文件保持不动，随时可以重新引用。'}
        {sessionCount > 0 ? ` 当前有 ${sessionCount} 个会话绑定，绑定关系会一并解除。` : ''}
        {sandboxState !== 'none'
          ? ' 沙箱里还有未回灌的改动时会先返回 409：先「同步改动」再删，避免改动丢失。'
          : ''}
      </p>
      <label className="wsp-check">
        <input type="checkbox" checked={force} onChange={(event) => onForceChange(event.target.checked)} />
        强制删除：忽略未提交改动与绑定会话
      </label>
      <div className="wsp-confirm-actions">
        <button type="button" className="wsp-btn" onClick={onCancel}>
          取消
        </button>
        <button type="button" className="wsp-btn is-danger" disabled={busy} onClick={onConfirm}>
          {busy ? '删除中…' : '确认删除'}
        </button>
      </div>
    </div>
  );
}

export { DetailSkeleton };
