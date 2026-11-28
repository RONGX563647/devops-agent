import { FolderGit2, ListChecks, MessageSquare, Settings } from 'lucide-react';
import { NavLink, useLocation } from 'react-router-dom';
import { cn } from '../lib/utils';

const ITEMS = [
  { key: 'chat', to: '/', label: '会话', icon: MessageSquare },
  { key: 'workspaces', to: '/workspaces', label: '工作区', icon: FolderGit2 },
  { key: 'runs', to: '/runs', label: '运行', icon: ListChecks },
  { key: 'settings', to: '/?tab=settings', label: '设置', icon: Settings },
] as const;

export function MobileTabBar() {
  const { pathname, search } = useLocation();
  const onSettings = pathname === '/' && new URLSearchParams(search).get('tab') === 'settings';

  function active(key: (typeof ITEMS)[number]['key']): boolean {
    if (key === 'settings') return onSettings;
    if (key === 'chat') return pathname === '/' && !onSettings;
    if (key === 'runs') return pathname.startsWith('/runs');
    return pathname === '/workspaces';
  }

  return (
    <nav className="mobile-tabbar" aria-label="主导航">
      {ITEMS.map((item) => {
        const Icon = item.icon;
        const isActive = active(item.key);
        return (
          <NavLink
            key={item.key}
            to={item.to}
            className={cn(isActive && 'is-active')}
            aria-current={isActive ? 'page' : undefined}
          >
            <Icon size={20} strokeWidth={isActive ? 2.2 : 1.8} />
            <span>{item.label}</span>
          </NavLink>
        );
      })}
    </nav>
  );
}
