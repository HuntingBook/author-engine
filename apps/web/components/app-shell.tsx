'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { ReactNode, useEffect } from 'react';
import { LiveStatusBar } from '@/components/live-status-bar';
import { TenantSwitcher, useAuth } from '@/lib/auth';

const navItems = [
  { href: '/studio', label: '工作台', icon: '◈' },
  { href: '/library', label: '课程库', icon: '📚' },
  { href: '/production', label: '生产流水线', icon: '⚙' },
  { href: '/observability', label: '运营监控', icon: '📊' },
  { href: '/settings', label: '系统设置', icon: '⚡' }
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { authenticated, loading } = useAuth();
  const isAuthPage = pathname.startsWith('/login') || pathname.startsWith('/register');

  useEffect(() => {
    if (!isAuthPage && !loading && !authenticated) {
      router.replace('/login');
    }
  }, [isAuthPage, loading, authenticated, router]);

  if (isAuthPage) {
    return <div className="auth-shell">{children}</div>;
  }

  if (!loading && !authenticated) return null;

  return (
    <div className="chrome">
      <aside className="sidebar" aria-label="主导航">
        <div className="brand-wrap">
          <span className="brand-badge" aria-hidden>
            ⧉
          </span>
          <div>
            <p className="brand-kicker">Author Engine</p>
            <h1 className="brand-title">智著平台</h1>
          </div>
        </div>

        <p className="nav-section-label">工作区</p>
        <nav className="nav-grid">
          {navItems.map((item) => {
            const isActive =
              item.href === '/'
                ? pathname === '/'
                : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                className={`nav-pill${isActive ? ' active' : ''}`}
                href={item.href}
              >
                <span className="nav-icon" aria-hidden>
                  {item.icon}
                </span>
                {item.label}
              </Link>
            );
          })}
        </nav>

        {/* <div className="sidebar-metrics">
          <h2>系统快照</h2>
          <dl>
            <div>
              <dt>缓存命中率</dt>
              <dd>{overview ? `${overview.cacheHitRate}%` : '--'}</dd>
            </div>
            <div>
              <dt>正在执行</dt>
              <dd>{overview ? `${overview.running} 个任务` : '--'}</dd>
            </div>
            <div>
              <dt>数据来源</dt>
              <dd>PostgreSQL</dd>
            </div>
          </dl>
        </div> */}

        <TenantSwitcher />
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="status-dot" aria-hidden />
          <LiveStatusBar />
        </header>
        <div className="content-pad">{children}</div>
      </main>
    </div>
  );
}
