/** 对话区的空状态：有工作区时给示例问题，还没有工作区时直接让人选一个。
 *
 * 单独成文件是为了让 ChatTab 留在行数棘轮以内——它已经背着输入框、附件、
 * 权限卡片与轨迹刻度条了。
 */
import { Link } from 'react-router-dom';
import type { WorkspaceSummary } from '../../types';
import { FolderIcon } from '../SidebarIcons';
import { SparkIcon } from './icons';

/** 空状态的示例问题：点一下直接发起会话。 */
const SAMPLES = [
  '这个仓库的 CI 流程是怎么跑的？',
  '解释一下 deployment 阶段的失败原因',
  '帮我给流水线加一个 lint 关卡',
  '最近失败最多的阶段是哪个？',
];

interface Props {
  /** 还没有挂到任何工作区：不显示示例问题，也不允许直接发问。 */
  needsWorkspace: boolean;
  onAsk: (text: string) => void;
  /** 空态内联的工作区列表：点一下就把草稿落进该工作区。 */
  workspaces?: WorkspaceSummary[];
  workspacesLoading?: boolean;
  /** 这次没取到工作区列表：不能说成「还没有工作区」，那是「确实一个都没有」。 */
  workspacesUnavailable?: boolean;
  onPickWorkspace?: (workspaceId: string) => void;
}

export function ChatEmptyState({
  needsWorkspace,
  onAsk,
  workspaces = [],
  workspacesLoading = false,
  workspacesUnavailable = false,
  onPickWorkspace,
}: Props) {
  return (
    <div className="chat-empty">
      <span className="chat-empty-icon">
        <SparkIcon />
      </span>
      {needsWorkspace ? (
        <>
          <h2 className="chat-empty-title">先选择一个工作区</h2>
          <p className="chat-empty-hint">
            会话都归属于某个工作区。选一个已有工作区直接开始，或先添加一个本地目录。
          </p>
          {workspacesLoading ? (
            <p className="chat-empty-hint is-muted">正在加载工作区…</p>
          ) : workspacesUnavailable ? (
            <p className="chat-empty-hint">
              没取到工作区列表，可能后端暂时连不上。
              <Link to="/workspaces">去工作区管理看看</Link>
            </p>
          ) : workspaces.length > 0 && onPickWorkspace ? (
            <div className="chat-ws-choices">
              {workspaces.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="chat-ws-choice"
                  title={item.root_path}
                  onClick={() => onPickWorkspace(item.id)}
                >
                  <span className="chat-ws-choice-icon">
                    <FolderIcon />
                  </span>
                  <span className="chat-ws-choice-body">
                    <span className="chat-ws-choice-name">{item.name}</span>
                    <span className="chat-ws-choice-meta mono">{item.session_count ?? 0} 个会话</span>
                  </span>
                  <span className="chat-ws-choice-go">开始 →</span>
                </button>
              ))}
              <Link className="chat-ws-manage" to="/workspaces">
                管理工作区
              </Link>
            </div>
          ) : (
            <p className="chat-empty-hint">
              还没有工作区。<Link to="/workspaces">去添加一个</Link>
            </p>
          )}
        </>
      ) : (
        <>
          <h2 className="chat-empty-title">开始一次会话</h2>
          <p className="chat-empty-hint">
            描述现象，Agent 会读代码、跑流水线、翻日志。每一步都以一行记录留在回答上方，
            点开就能看它到底调用了什么、拿回了什么。
          </p>
          <div className="chat-samples">
            {SAMPLES.map((q) => (
              <button key={q} className="chat-sample" onClick={() => onAsk(q)}>
                <span>{q}</span>
                <span className="chat-sample-arrow" aria-hidden="true">
                  →
                </span>
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
