/** 新建会话的工作区选择菜单：从顶栏直接选一个工作区开始，不必先去左栏找 +。 */
import { Link } from 'react-router-dom';
import type { WorkspaceSummary } from '../types';
import { FolderIcon } from './SidebarIcons';

interface Props {
  items: WorkspaceSummary[];
  loading: boolean;
  failed: boolean;
  onPick: (workspaceId: string) => void;
  onClose: () => void;
}

export function NewSessionMenu({ items, loading, failed, onPick, onClose }: Props) {
  return (
    <div id="new-session-menu" className="new-session-menu" role="group" aria-label="选择工作区">
      <p className="new-session-head">在哪个工作区开始？</p>
      {loading && <p className="new-session-note">正在加载工作区…</p>}
      {failed && <p className="new-session-note is-error">工作区加载失败，请稍后重试。</p>}
      {!loading && !failed && items.length === 0 && (
        <p className="new-session-note">
          还没有工作区。
          <Link to="/workspaces" onClick={onClose}>
            去添加一个
          </Link>
        </p>
      )}
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          className="new-session-item"
          title={item.root_path}
          aria-label={`在「${item.name}」开始新会话`}
          onClick={() => onPick(item.id)}
        >
          <span className="new-session-icon">
            <FolderIcon />
          </span>
          <span className="new-session-text">
            <span className="new-session-name">{item.name}</span>
            <span className="new-session-path mono">{item.root_path}</span>
          </span>
          <span className="new-session-count mono">{item.session_count ?? 0}</span>
        </button>
      ))}
    </div>
  );
}
