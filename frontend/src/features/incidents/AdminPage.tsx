import { Ellipsis } from 'lucide-react';
import { Fragment, useEffect, useId, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { roleLabels } from '../auth/labels';
import { useAuth } from '../auth/use-auth';
import { DemoIncidentsPanel } from './DemoIncidentsPanel';
import { actionError, localTime } from './workflow-ui';
import { adminApi, type ManagedUser, type IdentityEvent } from './workflow-api';
import './workflow.css';
import './admin.css';

const roles: ManagedUser['role'][] = ['employee', 'analyst', 'admin'];
const passwordHelp =
  'Use 12–128 UTF-8 bytes, including a non-whitespace character and no NUL characters.';

function NewPasswordField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (password: string) => void;
}) {
  const hintId = useId();
  return (
    <div>
      <label>
        {label}
        <input
          type="password"
          required
          autoComplete="new-password"
          aria-describedby={hintId}
          value={value}
          onChange={({ currentTarget }) => {
            const next = currentTarget.value;
            const bytes = new TextEncoder().encode(next).length;
            const valid =
              bytes >= 12 &&
              bytes <= 128 &&
              /\P{White_Space}/u.test(next) &&
              !next.includes('\0');
            currentTarget.setCustomValidity(valid ? '' : passwordHelp);
            onChange(next);
          }}
        />
      </label>
      <small id={hintId}>{passwordHelp}</small>
    </div>
  );
}

function ResetPasswordForm({
  username,
  confirmCurrentPassword,
  disabled,
  onSubmit,
  onCancel,
}: {
  username: string;
  confirmCurrentPassword: boolean;
  disabled: boolean;
  onSubmit: (password: string, currentPassword?: string) => void;
  onCancel: () => void;
}) {
  const [password, setPassword] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  return (
    <form
      className="workflow-form"
      aria-label={`Reset password for ${username}`}
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(password, confirmCurrentPassword ? currentPassword : undefined);
      }}
    >
      {confirmCurrentPassword && (
        <label>
          Current password for {username}
          <input
            type="password"
            autoComplete="current-password"
            required
            value={currentPassword}
            onChange={({ currentTarget }) => {
              const next = currentTarget.value;
              currentTarget.setCustomValidity(
                new TextEncoder().encode(next).length <= 128
                  ? ''
                  : 'Use at most 128 UTF-8 bytes.',
              );
              setCurrentPassword(next);
            }}
          />
        </label>
      )}
      <NewPasswordField
        label={`New password for ${username}`}
        value={password}
        onChange={setPassword}
      />
      <div className="workflow-actions">
        <button type="submit" className="button button-danger" disabled={disabled}>
          Confirm password reset
        </button>
        <button type="button" className="button button-secondary" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function AccountActions({
  account,
  isOwner,
  isSelf,
  ownerKnown,
  busy,
  pending,
  mutate,
}: {
  account: ManagedUser;
  isOwner: boolean;
  isSelf: boolean;
  ownerKnown: boolean;
  busy: boolean;
  pending: boolean;
  mutate: (action: () => Promise<unknown>, confirmation: string) => Promise<void>;
}) {
  const [reason, setReason] = useState('');
  const [resetOpen, setResetOpen] = useState(false);
  const resetOpener = useRef<HTMLButtonElement>(null);
  const mayReset = ownerKnown && (!isOwner || isSelf);
  const statusAction = account.is_blocked ? 'Unblock' : 'Block';

  function closeReset() {
    setResetOpen(false);
    resetOpener.current?.focus();
  }

  return (
    <section className="admin-account-actions" aria-label={`Manage ${account.username}`}>
      <p className="admin-session-note">
        Account changes invalidate the affected user’s existing sessions.
      </p>
      <label className="admin-action-reason">
        Reason for account changes (optional)
        <textarea
          rows={2}
          maxLength={1000}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      <div className="workflow-actions">
        <label>
          Role
          <select
            aria-label={`Role for ${account.username}`}
            value={account.role}
            disabled={busy || isSelf || isOwner}
            onChange={(event) => {
              const role = event.target.value as ManagedUser['role'];
              if (window.confirm(`Change role for ${account.username}?`))
                void mutate(
                  () => adminApi.role(account.id, role, reason),
                  'Role updated.',
                );
            }}
          >
            {roles.map((role) => (
              <option key={role} value={role}>
                {roleLabels[role]}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          className={`button ${account.is_blocked ? 'button-secondary' : 'button-danger'}`}
          disabled={busy || isSelf || isOwner}
          onClick={() => {
            if (window.confirm(`${statusAction} ${account.username}?`))
              void mutate(
                () => adminApi.block(account.id, !account.is_blocked, reason),
                'Account status updated.',
              );
          }}
        >
          {statusAction}
        </button>
        <button
          ref={resetOpener}
          type="button"
          className="button button-secondary"
          aria-label={`Reset password for ${account.username}`}
          aria-expanded={resetOpen && mayReset}
          disabled={busy || pending || !mayReset}
          onClick={() => setResetOpen(!resetOpen)}
        >
          Reset password
        </button>
      </div>
      {resetOpen && mayReset && (
        <ResetPasswordForm
          key={String(isOwner)}
          username={account.username}
          confirmCurrentPassword={isOwner && isSelf}
          disabled={busy || pending}
          onCancel={closeReset}
          onSubmit={(next, current) => {
            closeReset();
            void mutate(
              () => adminApi.password(account.id, next, reason, current),
              'Password reset.',
            );
          }}
        />
      )}
    </section>
  );
}

export function AdminPage() {
  const { user, pending, runProtected } = useAuth();
  const [params] = useSearchParams();
  const showAudit = params.get('view') === 'audit';
  const title = showAudit ? 'Audit Log' : 'Users & Access';
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [audit, setAudit] = useState<IdentityEvent[]>([]);
  const [ownerId, setOwnerId] = useState<string | null>();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const createOpener = useRef<HTMLButtonElement>(null);
  const [actionsId, setActionsId] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const [userFilter, setUserFilter] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const usernameQuery = userFilter.trim().toLowerCase();
  const visibleUsers = users.filter((account) => {
    const status = account.is_blocked ? 'blocked' : 'active';
    return (
      account.username.toLowerCase().includes(usernameQuery) &&
      (!roleFilter || account.role === roleFilter) &&
      (!statusFilter || status === statusFilter)
    );
  });
  const usernames = new Map(users.map((account) => [account.id, account.username]));
  useEffect(() => {
    document.title = `${title} · CyberGuard`;
  }, [title]);
  useEffect(() => {
    if (user?.role !== 'admin') return;
    const controller = new AbortController();
    void runProtected(() =>
      Promise.all([
        adminApi.users(controller.signal),
        adminApi.audit(controller.signal),
        adminApi.ownerId(controller.signal),
      ]),
    ).then(
      ([accounts, events, owner]) => {
        if (!controller.signal.aborted) {
          setUsers(accounts);
          setAudit(events);
          setOwnerId(owner);
        }
      },
      (e) => {
        if (!controller.signal.aborted) setError(actionError(e));
      },
    );
    return () => controller.abort();
  }, [user?.role, runProtected, revision]);
  async function mutate(action: () => Promise<unknown>, confirmation: string) {
    setBusy(true);
    setError('');
    setSuccess('');
    try {
      await runProtected(action);
      setSuccess(confirmation);
      setRevision((r) => r + 1);
    } catch (e) {
      setError(actionError(e));
    } finally {
      setBusy(false);
    }
  }
  function closeCreate() {
    setShowCreate(false);
    setUsername('');
    setPassword('');
    createOpener.current?.focus();
  }
  if (user?.role !== 'admin') return <p role="alert">Administrator access required.</p>;
  return (
    <section className="admin-page" aria-label="Administration">
      <div className="page-heading">
        <div>
          <span className="eyebrow">ADMINISTRATION</span>
          <h1>{title}</h1>
          <p>
            {showAudit
              ? 'Review recent account administration events.'
              : 'Manage employee accounts, roles and access to CyberGuard.'}
          </p>
        </div>
        <div className="admin-header-actions">
          <button
            type="button"
            className="button button-secondary"
            onClick={() => setRevision((r) => r + 1)}
          >
            Refresh
          </button>
          {!showAudit && (
            <button
              ref={createOpener}
              type="button"
              className="button button-primary"
              aria-expanded={showCreate}
              aria-controls="create-user-panel"
              onClick={() => (showCreate ? closeCreate() : setShowCreate(true))}
            >
              Create user
            </button>
          )}
        </div>
      </div>
      <nav className="admin-nav" aria-label="Administration views">
        <Link to="/admin" aria-current={!showAudit ? 'page' : undefined}>
          Users &amp; Access
        </Link>
        <Link to="/admin?view=audit" aria-current={showAudit ? 'page' : undefined}>
          Audit Log
        </Link>
      </nav>
      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
      {success && (
        <p role="status" className="notice notice-success">
          {success}
        </p>
      )}
      <div hidden={showAudit}>
        <section
          className="panel detail-panel admin-create-panel"
          id="create-user-panel"
          aria-labelledby="create-user-heading"
          hidden={!showCreate}
        >
          <h2 id="create-user-heading">Create user</h2>
          <p>New accounts are employees. To assign another role, use Manage users.</p>
          <form
            className="workflow-form"
            onSubmit={(event) => {
              event.preventDefault();
              void mutate(() => adminApi.create(username, password), 'User created.');
              setPassword('');
            }}
          >
            <label>
              Username
              <input
                required
                minLength={3}
                maxLength={64}
                pattern="[a-z0-9][a-z0-9_.\-]{2,63}"
                autoComplete="off"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
              />
            </label>
            <NewPasswordField
              label="Initial password"
              value={password}
              onChange={setPassword}
            />
            <div className="workflow-actions">
              <button
                type="submit"
                className="button button-primary"
                disabled={busy || pending}
              >
                Create account
              </button>
              <button
                type="button"
                className="button button-secondary"
                onClick={closeCreate}
              >
                Cancel
              </button>
            </div>
          </form>
        </section>
        <section
          className="panel detail-panel admin-users"
          aria-labelledby="manage-users-heading"
        >
          <h2 id="manage-users-heading">Manage users</h2>
          <div className="admin-filters" role="group" aria-label="Filter loaded users">
            <label>
              Filter loaded users
              <input
                type="search"
                value={userFilter}
                onChange={(event) => setUserFilter(event.target.value)}
              />
            </label>
            <label>
              Role filter
              <select
                value={roleFilter}
                onChange={(event) => setRoleFilter(event.target.value)}
              >
                <option value="">All roles</option>
                {roles.map((role) => (
                  <option key={role} value={role}>
                    {roleLabels[role]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Account status
              <select
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
              >
                <option value="">All statuses</option>
                <option value="active">Active</option>
                <option value="blocked">Blocked</option>
              </select>
            </label>
          </div>
          {visibleUsers.length > 0 && (
            <table className="admin-accounts" role="table">
              <caption className="sr-only">Loaded user accounts</caption>
              <thead>
                <tr role="row">
                  <th scope="col">User</th>
                  <th scope="col">Role</th>
                  <th scope="col">Status</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {visibleUsers.map((account) => {
                  const isOwner = account.id === ownerId;
                  const expanded = account.id === actionsId;
                  const panelId = `account-actions-${account.id}`;
                  return (
                    <Fragment key={account.id}>
                      <tr role="row" className="admin-account-row">
                        <th scope="row" role="rowheader">
                          <strong>{account.username}</strong>
                          {isOwner && (
                            <span className="admin-owner-label">Application owner</span>
                          )}
                        </th>
                        <td role="cell" className="admin-role-cell">
                          <span className="incident-status">
                            {roleLabels[account.role]}
                          </span>
                        </td>
                        <td role="cell" className="admin-status-cell">
                          <span
                            className={`incident-status ${account.is_blocked ? 'status-blocked' : 'status-active'}`}
                          >
                            {account.is_blocked ? 'Blocked' : 'Active'}
                          </span>
                        </td>
                        <td role="cell" className="admin-actions-cell">
                          <button
                            type="button"
                            className="button button-secondary admin-row-toggle"
                            aria-label={`Actions for ${account.username}`}
                            aria-expanded={expanded}
                            aria-controls={expanded ? panelId : undefined}
                            onClick={() => setActionsId(expanded ? null : account.id)}
                          >
                            <Ellipsis size={18} aria-hidden="true" />
                            <span>Actions</span>
                          </button>
                        </td>
                      </tr>
                      {expanded && (
                        <tr role="row" className="admin-account-panel">
                          <td role="cell" colSpan={4} id={panelId}>
                            <AccountActions
                              account={account}
                              isOwner={isOwner}
                              isSelf={account.id === user.id}
                              ownerKnown={ownerId !== undefined}
                              busy={busy}
                              pending={pending}
                              mutate={mutate}
                            />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          )}
          {users.length === 0 && <p className="muted">No users loaded.</p>}
          {users.length > 0 && visibleUsers.length === 0 && (
            <p className="muted">No loaded users match these filters.</p>
          )}
        </section>
        <DemoIncidentsPanel key={user.id} />
      </div>
      {showAudit && (
        <section
          className="panel detail-panel admin-audit"
          aria-label="Recent account events"
        >
          {audit.length > 0 ? (
            <table role="table">
              <caption className="sr-only">Recent account administration events</caption>
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Actor</th>
                  <th scope="col">Action</th>
                  <th scope="col">Target</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {audit.map((entry) => (
                  <tr role="row" key={entry.id}>
                    <td role="cell">
                      <span aria-hidden="true">Time</span>
                      <time dateTime={entry.created_at}>
                        {localTime(entry.created_at)}
                      </time>
                    </td>
                    <td role="cell">
                      <span aria-hidden="true">Actor</span>
                      {usernames.get(entry.actor_id) ?? entry.actor_id.slice(0, 8)}
                    </td>
                    <td role="cell">
                      <span aria-hidden="true">Action</span>
                      {entry.action.replaceAll('_', ' ')}
                    </td>
                    <td role="cell">
                      <span aria-hidden="true">Target</span>
                      {usernames.get(entry.subject_id) ?? entry.subject_id.slice(0, 8)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="muted">No audit events recorded.</p>
          )}
        </section>
      )}
    </section>
  );
}
