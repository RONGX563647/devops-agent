import type { ReactNode } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { ContextBar } from './components/ContextBar';
import { useDeliveryContext } from './useDeliveryContext';

const NAV = [
  { to: '/projects', label: '项目' },
  { to: '/deployments', label: '部署' },
  { to: '/containers', label: '容器' },
  { to: '/tasks', label: '任务' },
  { to: '/team', label: '编队' },
  { to: '/notifications', label: '通知' },
  { to: '/assistant', label: '助手' },
];

interface Props {
  title: string;
  subtitle: string;
  actions?: ReactNode;
  children: ReactNode;
  showEnv?: boolean;
  context?: boolean;
}

export function DeliveryShell({
  title,
  subtitle,
  actions,
  children,
  showEnv = true,
  context = true,
}: Props) {
  const ctx = useDeliveryContext();

  return (
    <div className="delivery-shell">
      <header className="delivery-bar">
        <Link to="/" className="delivery-brand">
          <span className="delivery-mark" aria-hidden="true">
            D
          </span>
          <span className="delivery-brand-name">DevOps Agent</span>
          <span className="delivery-brand-sub">交付</span>
        </Link>
        <nav className="delivery-nav" aria-label="交付视图">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => `delivery-link${isActive ? ' active' : ''}`}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <Link to="/" className="delivery-back">
          回工作台
        </Link>
      </header>
      <main className="delivery-body">
        <div className="delivery-page">
          <div className="delivery-head">
            <div className="delivery-head-text">
              <h1>{title}</h1>
              <p className="subtitle">{subtitle}</p>
            </div>
            <div className="delivery-head-tools">
              {context && <ContextBar ctx={ctx} showEnv={showEnv} />}
              <span
                className="delivery-demo-badge"
                title="接口未接入；字段按 PRD v4.2 构造，操作只在演示 store 内生效"
              >
                示例数据
              </span>
              {actions}
            </div>
          </div>
          {children}
        </div>
      </main>
    </div>
  );
}
