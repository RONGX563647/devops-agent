/** 桌面端全局导航轨：所有页面共用，替代各页重复的品牌行。
 *
 * 只放「去哪」和「新建」，不放业务状态；窄于 1100px 时收成 56px，
 * 移动端整体由 AppShell 换成底部 Tab。
 */
import {
  Activity,
  BadgeCheck,
  FolderGit2,
  LayoutDashboard,
  MessageSquare,
  Plus,
  Settings,
  Wallet,
} from 'lucide-react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { useNewSession } from '../session/NewSessionProvider';
import { ThemeToggle } from '../ui/theme-toggle';
import { WorkspaceMark } from '../pages/workspaces/icons';

const NAV = [
  { to: '/', label: '对话', icon: MessageSquare, end: true },
  { to: '/workspaces', label: '工作区', icon: FolderGit2 },
  { to: '/runs', label: '运行', icon: Activity },
  { to: '/dashboard', label: '总览', icon: LayoutDashboard },
  { to: '/quality', label: '质量', icon: BadgeCheck },
  { to: '/cost', label: '成本', icon: Wallet },
];

export function AppRail() {
  const { pathname, search } = useLocation();
  const { openNewSession } = useNewSession();
  const settingsActive = pathname === '/' && new URLSearchParams(search).get('tab') === 'settings';
  const chatActive = pathname === '/' && !settingsActive;

  return (
    <aside className="app-rail" aria-label="主导航">
      <Link to="/" className="app-rail-logo" aria-label="DevOps Agent 首页">
        <WorkspaceMark size={20} />
      </Link>

      <button
        type="button"
        className="app-rail-new"
        onClick={() => openNewSession()}
        aria-label="新建会话"
        data-tip="新建会话  ⌘K"
      >
        <Plus size={18} />
      </button>

      <nav className="app-rail-nav">
        {NAV.map((item) => {
          const active = item.to === '/' ? chatActive : pathname.startsWith(item.to);
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              data-tip={item.label}
              className={`app-rail-link${active ? ' is-active' : ''}`}
              aria-label={item.label}
            >
              <item.icon size={18} />
            </NavLink>
          );
        })}
      </nav>

      <div className="app-rail-foot">
        <Link
          to="/?tab=settings"
          className={`app-rail-link${settingsActive ? ' is-active' : ''}`}
          data-tip="设置"
          aria-label="设置"
        >
          <Settings size={18} />
        </Link>
        <ThemeToggle className="app-rail-theme" />
        <span className="app-rail-avatar" aria-hidden="true">
          DA
        </span>
      </div>
    </aside>
  );
}
