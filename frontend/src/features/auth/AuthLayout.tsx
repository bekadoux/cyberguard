import type { ReactNode } from 'react';
import { Brand } from '../../shared/ui/Brand';
import { ThemeSelect } from '../../shared/ui/ThemeSelect';
import './auth.css';

export function AuthLayout({
  children,
  aside,
}: {
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <div className="auth-layout">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="auth-header">
        <div className="auth-header-inner">
          <Brand />
          <ThemeSelect segmented />
        </div>
      </header>
      <main id="main" className="auth-content" tabIndex={-1}>
        {children}
        {aside && (
          <aside className="auth-aside" aria-label="Account information">
            {aside}
          </aside>
        )}
      </main>
      <footer className="auth-footer">
        <div className="auth-footer-inner">Internal use only</div>
      </footer>
    </div>
  );
}
