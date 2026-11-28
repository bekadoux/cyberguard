import { Bell, ClipboardList, LogOut, ShieldCheck, UserRound } from 'lucide-react';
import { useState } from 'react';
import { NavLink, Outlet } from 'react-router';
import { authErrorMessage } from '../features/auth/messages';
import { roleLabels } from '../features/auth/labels';
import { useAuth } from '../features/auth/use-auth';
import { Brand } from '../shared/ui/Brand';
import { ThemeSelect } from '../shared/ui/ThemeSelect';
import './workspace.css';

export function WorkspaceLayout() {
  const { user, pending, logout } = useAuth();
  const incidentsLabel = user?.role === 'employee' ? 'My incidents' : 'Analyst queue';
  const [error, setError] = useState<string | null>(null);
  async function signOut() {
    setError(null);
    try {
      await logout();
    } catch (error) {
      setError(authErrorMessage(error, 'logout'));
    }
  }
  return (
    <div className="workspace">
      <a className="skip-link" href="#workspace-main">
        Skip to content
      </a>
      <header className="workspace-header">
        <div className="workspace-brand">
          <Brand />
        </div>
        <span className="workspace-context">Workplace security</span>
        <div className="workspace-tools">
          {user && (
            <div className="workspace-identity">
              <strong title={user.username}>{user.username}</strong>
              <span>{roleLabels[user.role]}</span>
            </div>
          )}
          <ThemeSelect />
          <button
            type="button"
            className="button button-secondary workspace-logout"
            aria-label={pending ? 'Signing out…' : 'Sign out'}
            disabled={pending}
            onClick={() => void signOut()}
          >
            <LogOut size={17} aria-hidden="true" />
            <span>{pending ? 'Signing out…' : 'Sign out'}</span>
          </button>
        </div>
      </header>
      <nav aria-label="Workspace" className="workspace-nav">
        <NavLink to="/incidents">
          <ClipboardList size={19} aria-hidden="true" />
          {incidentsLabel}
        </NavLink>
        <NavLink to="/notifications">
          <Bell size={19} aria-hidden="true" />
          Notifications
        </NavLink>
        {user?.role === 'admin' && (
          <NavLink to="/admin">
            <ShieldCheck size={19} aria-hidden="true" />
            Admin
          </NavLink>
        )}
        <NavLink to="/account">
          <UserRound size={19} aria-hidden="true" />
          Account
        </NavLink>
      </nav>
      <main id="workspace-main" className="workspace-main" tabIndex={-1}>
        {error && (
          <p className="notice notice-error workspace-alert" role="alert">
            {error}
          </p>
        )}
        <Outlet />
      </main>
      <footer className="workspace-footer">Internal use only</footer>
    </div>
  );
}
