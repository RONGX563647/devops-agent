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

function DataStatus({ ctx }: { ctx: ReturnType<typeof useDeliveryContext> }) {
  if (ctx.error) return <span className="delivery-demo-badge">读取失败</span>;
  return (
    <span className="delivery-demo-badge" title={ctx.isLoading ? '正在读取接口' : '来自 /api/workflow'}>
      {ctx.isLoading ? '加载中' : '实时数据'}
    </span>
  );
}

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
              <DataStatus ctx={ctx} />
              {actions}
            </div>
          </div>
          {ctx.error && (
            <div className="cockpit-callout is-danger" role="alert">
              <div>
                <strong>接口不可达</strong>
                <span>未能读取 /api/workflow：{ctx.error}。页面展示空态，而不是示例数据。</span>
              </div>
              <button type="button" className="d-btn is-sm" onClick={ctx.reload}>
                重试
              </button>
            </div>
          )}
          {children}
        </div>
      </main>
    </div>
  );
}
