import { AlertCircle, ArrowLeft, LoaderCircle } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { Link, useLocation, useParams } from 'react-router';
import { ApiError } from '../../shared/api/client';
import { useAuth } from '../auth/use-auth';
import { AssessmentPanel } from './AssessmentPanel';
import { IncidentAuditHistory } from './IncidentAuditHistory';
import { IncidentDiscussion } from './IncidentDiscussion';
import { IncidentOverview } from './IncidentOverview';
import { IncidentSeverityBadge } from './IncidentSeverityBadge';
import { IncidentStatusBadge } from './IncidentStatusBadge';
import { IncidentTimeline } from './IncidentTimeline';
import { IncidentWorkflow } from './IncidentWorkflow';
import { incidentErrorMessage } from './messages';
import { incidentListBackLink, isRecord } from './model';
import { isReporter } from './timeline';
import { useIncidentDetail } from './use-incident-detail';
import { localTime } from './workflow-ui';
import './incidents.css';
import './workflow.css';

const sections = [
  { id: 'overview', label: 'Overview' },
  { id: 'workflow', label: 'Workflow', staffOnly: true },
  { id: 'discussion', label: 'Discussion' },
  { id: 'assessment', label: 'AI assessment', staffOnly: true },
  { id: 'history', label: 'History' },
] as const;
type IncidentSection = (typeof sections)[number]['id'];

// Mount on first visit, then keep drafts and loaded data for this incident and identity.
function IncidentPanel({ active, children }: { active: boolean; children: ReactNode }) {
  const [visited, setVisited] = useState(active);
  if (active && !visited) setVisited(true);
  return (
    <div className="incident-tab-panel" hidden={!active}>
      {(active || visited) && children}
    </div>
  );
}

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
  const available = sections.filter((section) => {
    if ('staffOnly' in section) return professional;
    return section.id !== 'history' || professional || reporter;
  });
  const search = new URLSearchParams(location.search);
  const legacySection =
    location.hash === '#comments-heading'
      ? 'discussion'
      : location.hash === '#workflow-heading' && professional
        ? 'workflow'
        : 'overview';
  const requested = search.get('tab') ?? legacySection;
  const active = available.find(({ id }) => id === requested)?.id ?? 'overview';
  const ready = !detail.loading && incident !== null;

  function sectionLink(section: IncidentSection, hash = '') {
    const params = new URLSearchParams(location.search);
    if (section === 'overview') params.delete('tab');
    else params.set('tab', section);
    return { search: params.toString(), hash };
  }

  useEffect(() => {
    document.title = 'Incident detail · CyberGuard';
  }, []);
  useEffect(() => {
    if (
      ready &&
      (location.hash === '#comments-heading' || location.hash === '#workflow-heading')
    ) {
      const heading = document.getElementById(location.hash.slice(1));
      if (heading && !heading.closest('[hidden]')) heading.focus();
    }
  }, [ready, location.hash, location.key]);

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
            <div className="notice notice-error incident-load-warning" role="alert">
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
          <div className="panel incident-heading">
            <header className="page-heading incident-header">
              <div>
                <span className="eyebrow">INCIDENT · {incident.id.slice(0, 8)}</span>
                <h1 className="text-preserved">{incident.title}</h1>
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
                <div className="incident-heading-meta">
                  <span>
                    Reported{' '}
                    <time dateTime={incident.created_at}>
                      {localTime(incident.created_at)}
                    </time>
                  </span>
                  <span>
                    Assigned to{' '}
                    <strong>
                      {incident.assigned_analyst?.username ??
                        (incident.assigned_analyst_id
                          ? 'Analyst account unavailable'
                          : 'Unassigned')}
                    </strong>
                  </span>
                </div>
              </div>
              {(awaitingReply || reviewResolution) && (
                <div className="incident-next-action">
                  <p>
                    {awaitingReply
                      ? 'The security team is waiting for your reply.'
                      : 'You can confirm the resolution or request another review.'}
                  </p>
                  <Link
                    className="button button-primary"
                    to={
                      awaitingReply
                        ? sectionLink('discussion', '#comments-heading')
                        : sectionLink(
                            professional ? 'workflow' : 'overview',
                            '#workflow-heading',
                          )
                    }
                    state={location.state}
                  >
                    {awaitingReply ? 'Go to discussion' : 'Review options'}
                  </Link>
                </div>
              )}
            </header>
            <nav className="incident-tabs" aria-label="Incident sections">
              {available.map(({ id, label }) => (
                <Link
                  key={id}
                  to={sectionLink(id)}
                  state={location.state}
                  aria-current={active === id ? 'page' : undefined}
                >
                  {id === 'history' && !professional ? 'Status history' : label}
                </Link>
              ))}
            </nav>
          </div>
          <IncidentPanel active={active === 'overview'}>
            <IncidentOverview incident={incident} reporter={reporter}>
              {!professional && reporter && (
                <IncidentWorkflow incident={incident} onChanged={detail.changed} />
              )}
            </IncidentOverview>
          </IncidentPanel>
          {professional && (
            <IncidentPanel active={active === 'workflow'}>
              <IncidentWorkflow
                incident={incident}
                onChanged={detail.changed}
                discussionLink={
                  <Link
                    to={sectionLink('discussion', '#comments-heading')}
                    state={location.state}
                  >
                    Discussion
                  </Link>
                }
              />
            </IncidentPanel>
          )}
          <IncidentPanel active={active === 'discussion'}>
            <IncidentDiscussion
              incident={incident}
              professional={professional}
              revision={detail.revision}
              onChanged={detail.retry}
            />
          </IncidentPanel>
          {professional && (
            <IncidentPanel active={active === 'assessment'}>
              <AssessmentPanel
                incidentId={id}
                incident={incident}
                onChanged={detail.retry}
              />
            </IncidentPanel>
          )}
          {(reporter || professional) && (
            <IncidentPanel active={active === 'history'}>
              <div className="incident-report-content">
                {reporter && (
                  <IncidentTimeline incidentId={id} revision={detail.revision} />
                )}
                {professional && (
                  <IncidentAuditHistory incidentId={id} revision={detail.revision} />
                )}
              </div>
            </IncidentPanel>
          )}
        </>
      )}
    </section>
  );
}
