/** 交付控制台外壳：沿用全站顶栏与密度，新增项目 / 部署 / 容器 / 任务 / 编队 / 助手。
 *
 * 上下文（项目 + 环境）放在 URL 上，页面之间切换时保持同一个选择。
 */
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
  /** 项目页也显示上下文；任务 / 编队可自行决定是否隐藏环境。 */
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
