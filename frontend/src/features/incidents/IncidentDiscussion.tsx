import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router';
import { useAuth } from '../auth/use-auth';
import type { IncidentDetail } from './model';
import { workflowApi, type IncidentComment } from './workflow-api';
import { actionError, incidentActorLabel, localTime } from './workflow-ui';

type Visibility = IncidentComment['visibility'];

export function IncidentDiscussion({
  incident,
  professional,
  revision,
  onChanged,
}: {
  incident: IncidentDetail;
  professional: boolean;
  revision: number;
  onChanged: () => void;
}) {
  const { user, runProtected, pending } = useAuth();
  const location = useLocation();
  const reporter = incident.reporter_id === user?.id;
  const canPublic =
    reporter || user?.role === 'admin' || incident.assigned_analyst_id === user?.id;
  const [read, setRead] = useState<{
    source: string;
    comments: IncidentComment[];
    error: string;
  }>();
  const [drafts, setDrafts] = useState({ public: '', internal: '' });
  const [visibility, setVisibility] = useState<Visibility>(
    professional && !canPublic ? 'internal' : 'public',
  );
  const [postError, setPostError] = useState('');
  const [posted, setPosted] = useState('');
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const source = `${revision}/${refresh}`;
  const loading = read?.source !== source;
  useEffect(() => {
    const controller = new AbortController();
    void runProtected(() => workflowApi.comments(incident.id, controller.signal)).then(
      (items) => {
        if (!controller.signal.aborted)
          setRead({
            source,
            comments: professional
              ? items
              : items.filter((item) => item.visibility === 'public'),
            error: '',
          });
      },
      (error: unknown) => {
        if (!controller.signal.aborted)
          setRead({ source, comments: [], error: actionError(error) });
      },
    );
    return () => controller.abort();
  }, [incident.id, professional, runProtected, source]);

  // Losing public access must never reclassify a draft. Regaining it requires
  // choosing Public again to return to that draft.
  if (professional && !canPublic && visibility === 'public') setVisibility('internal');
  const text = drafts[visibility];
  const canPost = visibility === 'internal' ? professional : canPublic;
  const resumes = reporter && incident.status === 'awaiting_reporter';
  const reopens = reporter && incident.status === 'resolved';

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!text.trim() || !canPost || busy || pending) return;
    setBusy(true);
    setPostError('');
    setPosted('');
    try {
      await runProtected(() =>
        workflowApi.addComment(incident.id, text.trim(), visibility),
      );
      setDrafts((previous) => ({ ...previous, [visibility]: '' }));
      setPosted(
        visibility === 'internal' ? 'Internal note posted.' : 'Public comment posted.',
      );
      onChanged();
    } catch (error) {
      setPostError(actionError(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="panel detail-panel incident-discussion"
      aria-labelledby="comments-heading"
    >
      <div className="incident-discussion-header">
        <h2 id="comments-heading">{professional ? 'Discussion' : 'Public discussion'}</h2>
        <div>
          <Link
            to={{ search: location.search, hash: '#incident-message' }}
            state={location.state}
          >
            Jump to reply
          </Link>
          <button
            className="button button-secondary"
            onClick={() => setRefresh((v) => v + 1)}
            type="button"
            disabled={loading}
          >
            Refresh
          </button>
        </div>
      </div>
      <div className="incident-thread" aria-busy={loading}>
        {loading && <p role="status">Loading discussion…</p>}
        {!loading && read?.error ? (
          <div className="notice notice-error" role="alert">
            <p>{read.error}</p>
            <button
              className="button button-secondary"
              type="button"
              onClick={() => setRefresh((v) => v + 1)}
            >
              Retry discussion
            </button>
          </div>
        ) : read?.comments.length ? (
          <ul className="activity-list">
            {read.comments.map((comment) => (
              <li key={comment.id}>
                <div className="workflow-row">
                  <strong>
                    {incidentActorLabel(comment.author_id, user?.id, incident)}
                  </strong>
                  <div className="incident-message-meta">
                    <span className={`incident-visibility ${comment.visibility}`}>
                      {comment.visibility === 'internal'
                        ? 'Internal — staff only'
                        : 'Public — visible to reporter'}
                    </span>
                    <time className="muted" dateTime={comment.created_at}>
                      {localTime(comment.created_at)}
                    </time>
                  </div>
                </div>
                <p className="text-preserved">{comment.text}</p>
              </li>
            ))}
          </ul>
        ) : (
          !loading && <p>No comments yet.</p>
        )}
      </div>
      <form
        className="workflow-form incident-composer"
        data-visibility={visibility}
        onSubmit={(event) => void send(event)}
      >
        <h3>Add comment</h3>
        {professional ? (
          <label className="incident-compact-field">
            Visibility
            <select
              value={visibility}
              disabled={busy}
              onChange={(event) => setVisibility(event.target.value as Visibility)}
            >
              <option value="public" disabled={!canPublic}>
                Public — visible to reporter
              </option>
              <option value="internal">Internal — staff only</option>
            </select>
          </label>
        ) : (
          <p className="muted">Public — visible to you and security staff</p>
        )}
        {!canPublic && (
          <p className="muted">
            Only the reporter, assigned analyst, or admin can post publicly.
          </p>
        )}
        <label htmlFor="incident-message">
          Your message
          <textarea
            id="incident-message"
            required
            maxLength={5000}
            rows={3}
            value={text}
            disabled={busy}
            onChange={(event) => {
              const value = event.target.value;
              setDrafts((previous) => ({ ...previous, [visibility]: value }));
            }}
          />
        </label>
        {(reopens || resumes) && (
          <p className="muted">
            {visibility === 'internal'
              ? 'Your internal note will not change the incident status.'
              : reopens
                ? 'Your public reply will reopen the investigation.'
                : 'Your public reply will resume the investigation.'}
          </p>
        )}
        {postError && (
          <p className="notice notice-error" role="alert">
            {postError}
          </p>
        )}
        {posted && (
          <p role="status" className="notice notice-success">
            {posted}
          </p>
        )}
        <button
          type="submit"
          className="button button-primary"
          disabled={busy || pending || !text.trim() || !canPost}
        >
          {busy ? 'Posting…' : 'Post comment'}
        </button>
      </form>
    </section>
  );
}
