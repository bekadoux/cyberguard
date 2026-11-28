import { Bell, LoaderCircle } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { useAuth } from '../auth/use-auth';
import { actionError, localTime } from './workflow-ui';
import { notificationsApi, type Notification } from './workflow-api';
import './workflow.css';

export function NotificationsPage() {
  const { runProtected, pending } = useAuth();
  const [list, setList] = useState<{
    items: Notification[];
    revision: number;
    error: string;
  }>({ items: [], revision: -1, error: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const loading = revision !== list.revision;
  useEffect(() => {
    document.title = 'Notifications · CyberGuard';
    const controller = new AbortController();
    void runProtected(() => notificationsApi.list(controller.signal)).then(
      (data) => {
        if (!controller.signal.aborted) setList({ items: data, revision, error: '' });
      },
      (e) => {
        if (!controller.signal.aborted)
          setList((previous) => ({ ...previous, revision, error: actionError(e) }));
      },
    );
    return () => controller.abort();
  }, [runProtected, revision]);
  async function setRead(id: string, read: boolean) {
    setBusy(id);
    setError('');
    try {
      await runProtected(() =>
        read ? notificationsApi.read(id) : notificationsApi.unread(id),
      );
      setRevision((r) => r + 1);
    } catch (e) {
      setError(actionError(e));
    } finally {
      setBusy(null);
    }
  }
  return (
    <section aria-label="Notifications">
      <div className="page-heading">
        <div>
          <h1>Notifications</h1>
          <p>Recent updates to incidents you can access.</p>
        </div>
        <button
          type="button"
          className="button button-secondary"
          disabled={loading}
          onClick={() => setRevision((r) => r + 1)}
        >
          Refresh
        </button>
      </div>
      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
      <div className="panel detail-panel notification-panel" aria-busy={loading}>
        {loading && list.items.length === 0 && (
          <div className="loading-state" role="status">
            <LoaderCircle size={20} className="spinner" aria-hidden="true" />
            Loading notifications…
          </div>
        )}
        {!loading && list.error && (
          <p role="alert" className="notice notice-error">
            {list.items.length > 0 ? 'Showing your last loaded notifications. ' : ''}
            {list.error}
          </p>
        )}
        <ul className="activity-list">
          {list.items.map((item) => (
            <li key={item.id}>
              <div className="workflow-row">
                <div>
                  <strong className="notification-event">
                    {item.event_type.replaceAll('_', ' ')}
                  </strong>
                  {!item.read_at && <span className="unread-indicator">Unread</span>}
                </div>
                <time className="muted" dateTime={item.created_at}>
                  {localTime(item.created_at)}
                </time>
              </div>
              <p className="text-preserved">{item.message}</p>
              <div className="workflow-row">
                {item.incident_id && (
                  <Link to={`/incidents/${item.incident_id}`}>View incident</Link>
                )}
                <button
                  type="button"
                  className="button button-secondary"
                  disabled={pending || busy !== null}
                  onClick={() => void setRead(item.id, !item.read_at)}
                >
                  {item.read_at ? 'Mark unread' : 'Mark read'}
                </button>
              </div>
            </li>
          ))}
        </ul>
        {!loading && !list.error && list.items.length === 0 && (
          <div className="page-state">
            <Bell size={26} aria-hidden="true" />
            <h2>No notifications</h2>
            <p>Updates to your incidents will appear here.</p>
          </div>
        )}
      </div>
    </section>
  );
}
