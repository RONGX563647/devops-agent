/** 独立路由的轻外壳：/runs、/dashboard、/quality、/cost 不在工作台里，
 * 原先既没有内边距也没有回工作台的入口 —— 只能靠浏览器倒退。
 *
 * 这里补一条 52px 顶栏（产品标识 + 四个跨会话视图 + 回工作台）与一层内容留白，
 * 工作台内（/）不用它，避免出现两层栏。
 */
import type { ReactNode } from 'react';
import { Link, NavLink } from 'react-router-dom';

const LINKS = [
  { to: '/runs', label: '运行' },
  { to: '/dashboard', label: '总览' },
  { to: '/quality', label: '质量' },
  { to: '/cost', label: '成本' },
  { to: '/deployments', label: '交付' },
];

export function Standalone({ children }: { children: ReactNode }) {
  return (
    <div className="standalone">
      <header className="standalone-bar">
        <Link to="/" className="standalone-brand">
          <span className="standalone-mark" aria-hidden="true">
            D
          </span>
          DevOps Agent
        </Link>
        <nav className="standalone-nav" aria-label="全局视图">
          {LINKS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => `standalone-link${isActive ? ' active' : ''}`}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <Link to="/" className="standalone-back">
          回工作台
        </Link>
      </header>
      <main className="standalone-body">{children}</main>
    </div>
  );
}
