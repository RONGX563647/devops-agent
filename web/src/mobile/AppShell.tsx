import { Plus } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { AppRail } from '../layout/AppRail';
import { useNewSession } from '../session/NewSessionProvider';
import { MobileTabBar } from './MobileTabBar';
import { useIsMobile } from './use-breakpoint';

/** 移动壳：独立于桌面布局，负责底部导航与新建会话入口。 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const mobile = useIsMobile();
  const { pathname, search } = useLocation();
  const { openNewSession } = useNewSession();
  const tab = new URLSearchParams(search).get('tab');
  // 设置虽然挂在 / 下，但不是对话页：保留底部导航与普通滚动。
  const isChat = pathname === '/' && tab !== 'settings';

  if (!mobile)
    return (
      <div className="app-frame">
        <AppRail />
        <div className="app-stage">{children}</div>
      </div>
    );

  return (
    <div className={`mobile-app${isChat ? ' is-chat' : ''}`}>
      <div className="mobile-content">{children}</div>
      {!isChat && pathname !== '/workspaces' && tab !== 'settings' ? (
        <>
          <button
            type="button"
            className="mobile-fab"
            onClick={() => openNewSession()}
            aria-label="新建会话"
          >
            <Plus size={22} />
          </button>
          <MobileTabBar />
        </>
      ) : null}
    </div>
  );
}
