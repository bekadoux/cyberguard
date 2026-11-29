import { AlertCircle, ArrowLeft, FileText, LoaderCircle } from 'lucide-react';
import { useEffect } from 'react';
import { Link, useLocation, useParams } from 'react-router';
import { ApiError } from '../../shared/api/client';
import { useAuth } from '../auth/use-auth';
import { IncidentSeverityBadge } from './IncidentSeverityBadge';
import { IncidentStatusBadge } from './IncidentStatusBadge';
import { incidentErrorMessage } from './messages';
import { categoryLabels, incidentListBackLink, isRecord } from './model';
import { useIncidentDetail } from './use-incident-detail';
import { AssessmentPanel } from './AssessmentPanel';
import { IncidentWorkflow } from './IncidentWorkflow';
import { IncidentDiscussion } from './IncidentDiscussion';
import { IncidentTimeline } from './IncidentTimeline';
import { isReporter } from './timeline';
import './incidents.css';
import './workflow.css';

const dateTime = (date: string) =>
  new Date(date).toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  });

export function IncidentDetailPage() {
  const { id = '' } = useParams();
  const { user } = useAuth();
  // A different record or authorization scope must never inherit a draft or response.
  return <ScopedDetail key={`${id}/${user?.id}/${user?.role}`} id={id} />;
}

function ScopedDetail({ id }: { id: string }) {
  const { user } = useAuth();
  const location = useLocation();
  const detail = useIncidentDetail(id);
  const incident = detail.incident;
  const notFound = detail.error instanceof ApiError && detail.error.status === 404;
  const professional = user?.role === 'analyst' || user?.role === 'admin';
  const reporter = incident !== null && isReporter(incident.reporter_id, user?.id);
  const awaitingReply = reporter && incident?.status === 'awaiting_reporter';
  const reviewResolution = reporter && incident?.status === 'resolved';
  const showAssignmentInSummary = professional && !awaitingReply && !reviewResolution;
  const assignmentLabel =
    incident?.assigned_analyst?.username ??
    (incident?.assigned_analyst_id ? 'Analyst account unavailable' : 'Unassigned');
  const ready = !detail.loading && incident !== null;
  useEffect(() => {
    document.title = 'Incident detail · CyberGuard';
  }, []);
  useEffect(() => {
    if (
      ready &&
      (location.hash === '#comments-heading' || location.hash === '#workflow-heading')
    )
      document.getElementById(location.hash.slice(1))?.focus();
  }, [ready, location.hash, location.key]);

  const originalReport = incident && (
    <section
      className="panel detail-panel incident-original-report"
      aria-labelledby="original-report-heading"
    >
      <h2 id="original-report-heading">
        <FileText size={18} aria-hidden="true" />
        Original report
      </h2>
      <p className="text-preserved incident-description">{incident.description}</p>
      <h3>Affected system</h3>
      <p className="text-preserved">{incident.affected_system ?? 'Not provided'}</p>
    </section>
  );
  const resolution = incident && incident.resolution_note !== null && (
    <section className="panel detail-panel" aria-labelledby="resolution-heading">
      <h2 id="resolution-heading">Resolution</h2>
      <p className="text-preserved">{incident.resolution_note}</p>
    </section>
  );
  const history = reporter && (
    <IncidentTimeline incidentId={id} revision={detail.revision} />
  );
  const discussion = incident && (
    <IncidentDiscussion
      incident={incident}
      professional={professional}
      revision={detail.revision}
      onChanged={detail.retry}
    />
  );
  return (
    <section className="incident-detail" aria-label="Incident detail">
      <Link className="back-link" to={incidentListBackLink(location.state)}>
        <ArrowLeft size={16} aria-hidden="true" />
        Back to incidents
      </Link>
      {detail.loading ? (
        <div className="panel loading-state" role="status">
          <LoaderCircle className="spinner" size={20} aria-hidden="true" />
          Loading incident…
        </div>
      ) : !incident ? (
        <div className="panel page-state">
          <AlertCircle aria-hidden="true" />
          <h1>{notFound ? 'Incident not found' : 'Unable to load incident'}</h1>
          <p role={notFound ? undefined : 'alert'}>
            {notFound
              ? 'This report does not exist or is not available to you.'
              : incidentErrorMessage(detail.error)}
          </p>
          {!notFound && (
            <button className="button button-secondary" onClick={detail.retry}>
              Try again
            </button>
          )}
        </div>
      ) : (
        <>
          {detail.error && (
            <div className="notice notice-error" role="alert">
              {incidentErrorMessage(detail.error)} Showing the last loaded incident.{' '}
              <button className="button button-secondary" onClick={detail.retry}>
                Try again
              </button>
            </div>
          )}
          {isRecord(location.state) && location.state.created === true && (
            <p className="notice notice-success submission-success" role="status">
              Incident submitted. Your report has been saved.
            </p>
          )}
          <div className="page-heading">
            <div>
              <span className="eyebrow">INCIDENT RECORD · {incident.id.slice(0, 8)}</span>
              <h1 className="text-preserved">{incident.title}</h1>
              <p>
                Reported{' '}
                <time dateTime={incident.created_at}>
                  {dateTime(incident.created_at)}
                </time>
              </p>
              <div className="incident-heading-badges">
                <IncidentStatusBadge
                  status={incident.status}
                  reporter={!professional && reporter}
                />
                {professional &&
                  Object.hasOwn(incident, 'severity') &&
                  (incident.severity ? (
                    <IncidentSeverityBadge severity={incident.severity} />
                  ) : (
                    <span className="muted">Severity: Not assessed</span>
                  ))}
              </div>
            </div>
          </div>
          {(professional || awaitingReply || reviewResolution) && (
            <section
              className="panel incident-next-action"
              aria-label="Assignment and next steps"
            >
              {awaitingReply && (
                <div>
                  <strong>The security team is waiting for your reply.</strong>
                  <p>A public reply resumes the investigation.</p>
                </div>
              )}
              {reviewResolution && (
                <div>
                  <strong>Review the resolution</strong>
                  <p>Confirm it or request another review.</p>
                </div>
              )}
              {showAssignmentInSummary && (
                <div>
                  <strong>Assigned analyst</strong>
                  <p>{assignmentLabel}</p>
                  {incident.assigned_analyst && (
                    <span className="metadata-id">{incident.assigned_analyst.id}</span>
                  )}
                </div>
              )}
              <div className="incident-next-links">
                {awaitingReply && (
                  <Link
                    className="button button-primary"
                    to={{ search: location.search, hash: '#comments-heading' }}
                    state={location.state}
                  >
                    Go to discussion
                  </Link>
                )}
                {(professional || reviewResolution) && (
                  <Link
                    className="button button-secondary"
                    to={{ search: location.search, hash: '#workflow-heading' }}
                    state={location.state}
                  >
                    {reviewResolution ? 'Review options' : 'Manage incident'}
                  </Link>
                )}
              </div>
            </section>
          )}
          <div
            className={
              professional
                ? 'incident-detail-grid'
                : 'incident-detail-grid incident-reporter-grid'
            }
          >
            <div className="incident-report-content incident-reporter-updates">
              {professional ? (
                <>
                  {originalReport}
                  {resolution}
                </>
              ) : (
                <>
                  {reviewResolution && resolution}
                  {reporter && (
                    <IncidentWorkflow incident={incident} onChanged={detail.changed} />
                  )}
                  {history}
                  {!reviewResolution && resolution}
                </>
              )}
            </div>
            <div className="incident-report-content incident-report-context">
              {!professional && originalReport}
              <aside
                className="panel detail-panel incident-metadata"
                aria-labelledby="information-heading"
              >
                <h2 id="information-heading">Incident information</h2>
                <dl>
                  <div>
                    <dt>Category</dt>
                    <dd>
                      {incident.category
                        ? categoryLabels[incident.category]
                        : 'Not assessed'}
                    </dd>
                  </div>
                  {!showAssignmentInSummary && (
                    <div>
                      <dt>Assigned analyst</dt>
                      <dd>
                        {assignmentLabel}
                        {incident.assigned_analyst && (
                          <span className="metadata-id">
                            {incident.assigned_analyst.id}
                          </span>
                        )}
                      </dd>
                    </div>
                  )}
                  <div>
                    <dt>Reported by</dt>
                    <dd>
                      {incident.reporter_id === user?.id ? (
                        'You'
                      ) : (
                        <span className="metadata-id">{incident.reporter_id}</span>
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt>Last updated</dt>
                    <dd>
                      <time dateTime={incident.updated_at}>
                        {dateTime(incident.updated_at)}
                      </time>
                    </dd>
                  </div>
                  <div>
                    <dt>Incident ID</dt>
                    <dd className="metadata-id">{incident.id}</dd>
                  </div>
                  {incident.resolution_note === null && (
                    <div>
                      <dt>Resolution</dt>
                      <dd className="muted">No resolution has been recorded.</dd>
                    </div>
                  )}
                </dl>
                <p className="metadata-hint">Times are shown in your local time zone.</p>
              </aside>
            </div>
            {!professional && (
              <div className="incident-public-discussion">{discussion}</div>
            )}
          </div>
          {professional && (
            <div className="incident-staff-content">
              <IncidentWorkflow incident={incident} onChanged={detail.changed} />
              <AssessmentPanel
                incidentId={incident.id}
                incident={incident}
                onChanged={detail.retry}
              />
              {history}
              {discussion}
            </div>
          )}
        </>
      )}
    </section>
  );
}
