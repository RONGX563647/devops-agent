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
