import { useEffect, useState } from 'react';
import { useAuth } from '../auth/use-auth';
import type { IncidentDetail } from './model';
import { type AuditEvent, workflowApi } from './workflow-api';
import { actionError, incidentActorLabel, localTime } from './workflow-ui';

export function IncidentAuditHistory({
  incident,
  revision,
}: {
  incident: IncidentDetail;
  revision: number;
}) {
  const { user, runProtected } = useAuth();
  const incidentId = incident.id;
  const [retry, setRetry] = useState(0);
  const [visibleCount, setVisibleCount] = useState(20);
  const [result, setResult] = useState<{ events: AuditEvent[]; error: string } | null>(
    null,
  );
  useEffect(() => {
    const controller = new AbortController();
    void runProtected(() => workflowApi.history(incidentId, controller.signal)).then(
      (events) => {
        if (!controller.signal.aborted) setResult({ events, error: '' });
      },
      (error: unknown) => {
        if (!controller.signal.aborted)
          setResult({ events: [], error: actionError(error) });
      },
    );
    return () => controller.abort();
  }, [incidentId, revision, retry, runProtected]);

  return (
    <section className="panel detail-panel" aria-labelledby="audit-history-heading">
      <h2 id="audit-history-heading">Staff audit history</h2>
      {!result ? (
        <p role="status">Loading audit history…</p>
      ) : result.error ? (
        <>
          <p role="alert">{result.error}</p>
          <button
            type="button"
            className="button button-secondary"
            onClick={() => {
              setResult(null);
              setRetry((attempt) => attempt + 1);
            }}
          >
            Try again
          </button>
        </>
      ) : result.events.length === 0 ? (
        <p>No audit history recorded.</p>
      ) : (
        <>
          <ol className="activity-list">
            {result.events.slice(0, visibleCount).map((entry) => (
              <li key={entry.id}>
                <strong>{entry.action.replaceAll('_', ' ')}</strong>{' '}
                <span className="muted">· {localTime(entry.created_at)}</span>
                {entry.reason && <p className="text-preserved">Reason: {entry.reason}</p>}
                <p className="muted">
                  Actor: {incidentActorLabel(entry.actor_id, user?.id, incident)}
                </p>
              </li>
            ))}
          </ol>
          {result.events.length > visibleCount && (
            <button
              type="button"
              className="button button-secondary"
              onClick={() => setVisibleCount((count) => count + 20)}
            >
              Show more audit entries
            </button>
          )}
        </>
      )}
    </section>
  );
}
