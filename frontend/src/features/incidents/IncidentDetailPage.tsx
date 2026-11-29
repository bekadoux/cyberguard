import { AlertCircle, ArrowLeft, MessageSquare } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router';
import { ApiError } from '../../shared/api/client';
import { useAuth } from '../auth/use-auth';
import { AssessmentPanel } from './AssessmentPanel';
import { IncidentAuditHistory } from './IncidentAuditHistory';
import { IncidentDiscussion } from './IncidentDiscussion';
import { IncidentDetails, IncidentOverview } from './IncidentOverview';
import { IncidentSeverityBadge } from './IncidentSeverityBadge';
import { IncidentStatusBadge } from './IncidentStatusBadge';
import { IncidentTimeline } from './IncidentTimeline';
import { IncidentWorkflow, type WorkflowAction } from './IncidentWorkflow';
import { incidentErrorMessage } from './messages';
import { incidentListBackLink, isRecord } from './model';
import { isReporter } from './timeline';
import { useIncidentDetail } from './use-incident-detail';
import { localTime, terminal } from './workflow-ui';
import './incidents.css';
import './incident-detail.css';
import './workflow.css';

const sections = [
  { id: 'overview', label: 'Overview' },
  { id: 'discussion', label: 'Discussion' },
  { id: 'history', label: 'History' },
  { id: 'assessment', label: 'AI Assessment' },
] as const;
type IncidentSection = (typeof sections)[number]['id'];

// First visit loads the section. Switching views does not discard its draft.
function IncidentPanel({ active, children }: { active: boolean; children: ReactNode }) {
  const [visited, setVisited] = useState(active);
  if (active && !visited) setVisited(true);
  return <div hidden={!active}>{(active || visited) && children}</div>;
}

export function IncidentDetailPage() {
  const { id = '' } = useParams();
  const { user } = useAuth();
  return <ScopedDetail key={`${id}/${user?.id}/${user?.role}`} id={id} />;
}

function ScopedDetail({ id }: { id: string }) {
  const { user } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [action, setAction] = useState<WorkflowAction | null>(null);
  const detail = useIncidentDetail(id);
  const incident = detail.incident;
  const back = incidentListBackLink(location.state);
  const notFound = detail.error instanceof ApiError && detail.error.status === 404;
  const staff = user?.role === 'analyst' || user?.role === 'admin';
  const reporter = incident !== null && isReporter(incident.reporter_id, user?.id);
  const canEdit =
    !!incident &&
    !terminal.includes(incident.status) &&
    (user?.role === 'admin' ||
      (user?.role === 'analyst' && incident.assigned_analyst_id === user.id));
  const available = sections.filter(({ id }) => id !== 'assessment' || staff);
  const query = new URLSearchParams(location.search);
  const directReply = ['#comments-heading', '#incident-message'].includes(location.hash);
  const requested = query.get('tab') ?? (directReply ? 'discussion' : 'overview');
  const active = available.find(({ id }) => id === requested)?.id ?? 'overview';
  const showAudit = staff && (!reporter || query.get('view') === 'audit');
  const ready = !detail.loading && incident !== null;

  function sectionLink(section: IncidentSection, hash = '', audit = false) {
    const params = new URLSearchParams(location.search);
    if (section === 'overview') params.delete('tab');
    else params.set('tab', section);
    if (section === 'history' && audit) params.set('view', 'audit');
    else params.delete('view');
    return { search: params.toString(), hash };
  }

  useEffect(() => {
    document.title = 'Incident detail · CyberGuard';
  }, []);
  useEffect(() => {
    if (!ready) return;
    const target = directReply
      ? 'incident-message'
      : ['#workflow-heading', '#resolution-heading'].includes(location.hash)
        ? location.hash.slice(1)
        : null;
    const element = target && document.getElementById(target);
    if (element && !element.closest('[hidden]')) element.focus();
  }, [ready, directReply, location.hash, location.key]);

  const assignment =
    incident?.assigned_analyst?.username ??
    (incident?.assigned_analyst_id ? 'Analyst account unavailable' : 'Unassigned');
  const discussionLink = (
    <Link
      to={sectionLink('discussion', '#incident-message')}
      state={location.state}
      onClick={() => setAction(null)}
    >
      Discussion
    </Link>
  );

  return (
    <section className="incident-detail" aria-label="Incident detail">
      <Link className="back-link" to={back}>
        <ArrowLeft size={16} aria-hidden="true" /> Back to incidents
      </Link>
      {detail.loading ? (
        <div role="status">
          <span className="sr-only">Loading incident…</span>
          <div className="panel incident-skeleton" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <div className="panel incident-skeleton" aria-hidden="true">
            <span />
            <span />
          </div>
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
              <span>
                {incidentErrorMessage(detail.error)} Showing the last loaded incident.
              </span>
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
            <header className="incident-header">
              <span className="eyebrow">INCIDENT · {incident.id.slice(0, 8)}</span>
              <h1 className="text-preserved">{incident.title}</h1>
              <div className="incident-heading-badges">
                <IncidentStatusBadge status={incident.status} reporter={reporter} />
                {staff &&
                  Object.hasOwn(incident, 'severity') &&
                  (incident.severity ? (
                    <IncidentSeverityBadge severity={incident.severity} />
                  ) : (
                    <span className="muted">Severity: Not assessed</span>
                  ))}
              </div>
              <div className="incident-heading-meta">
                <span>
                  Assigned to <strong>{assignment}</strong>
                </span>
                <span>
                  Reported{' '}
                  <time dateTime={incident.created_at}>
                    {localTime(incident.created_at)}
                  </time>
                </span>
                <span>
                  Last updated{' '}
                  <time dateTime={incident.updated_at}>
                    {localTime(incident.updated_at)}
                  </time>
                </span>
              </div>
            </header>
            <nav className="incident-tabs" aria-label="Incident sections">
              {available.map(({ id, label }) => (
                <Link
                  key={id}
                  to={sectionLink(id)}
                  state={location.state}
                  aria-current={active === id ? 'page' : undefined}
                >
                  {label}
                </Link>
              ))}
            </nav>
          </div>
          {reporter && incident.status === 'awaiting_reporter' && (
            <section className="incident-reply-callout" aria-label="Action needed">
              <MessageSquare size={20} aria-hidden="true" />
              <div>
                <strong>The security team is waiting for your reply.</strong>
                <p>A public reply will resume the investigation.</p>
              </div>
              <Link
                className="button button-primary"
                to={sectionLink('discussion', '#incident-message')}
                state={location.state}
              >
                Go to discussion
              </Link>
            </section>
          )}
          <div className="incident-workspace">
            <IncidentWorkflow
              incident={incident}
              canEdit={canEdit}
              action={action}
              onAction={setAction}
              onChanged={detail.changed}
              discussionLink={discussionLink}
              resolutionLink={
                <Link
                  className="button button-primary"
                  to={sectionLink('overview', '#resolution-heading')}
                  state={location.state}
                >
                  Review options
                </Link>
              }
              backToList={() => void navigate(back)}
            />
            <div className="incident-content">
              <IncidentPanel active={active === 'overview'}>
                <IncidentOverview
                  incident={incident}
                  reporter={reporter}
                  staff={staff}
                  assignment={assignment}
                  canEdit={canEdit}
                  onAction={setAction}
                />
              </IncidentPanel>
              <IncidentPanel active={active === 'discussion'}>
                <IncidentDiscussion
                  incident={incident}
                  professional={staff}
                  revision={detail.revision}
                  onChanged={detail.retry}
                />
              </IncidentPanel>
              {staff && (
                <IncidentPanel active={active === 'assessment'}>
                  <AssessmentPanel
                    incidentId={id}
                    incident={incident}
                    onChanged={detail.retry}
                  />
                </IncidentPanel>
              )}
              <IncidentPanel active={active === 'history'}>
                <div className="incident-section-stack">
                  {staff && reporter && (
                    <nav
                      className="panel incident-tabs history-tabs"
                      aria-label="History views"
                    >
                      <Link
                        to={sectionLink('history')}
                        state={location.state}
                        aria-current={!showAudit ? 'page' : undefined}
                      >
                        Status timeline
                      </Link>
                      <Link
                        to={sectionLink('history', '', true)}
                        state={location.state}
                        aria-current={showAudit ? 'page' : undefined}
                      >
                        Staff audit
                      </Link>
                    </nav>
                  )}
                  {reporter && (
                    <IncidentPanel active={active === 'history' && !showAudit}>
                      <IncidentTimeline incidentId={id} revision={detail.revision} />
                    </IncidentPanel>
                  )}
                  {staff && (
                    <IncidentPanel active={active === 'history' && showAudit}>
                      <IncidentAuditHistory
                        incident={incident}
                        revision={detail.revision}
                      />
                    </IncidentPanel>
                  )}
                </div>
              </IncidentPanel>
            </div>
            <IncidentDetails
              incident={incident}
              reporterName={
                incident.reporter_username ??
                (reporter ? user?.username : undefined) ??
                'Reporter account unavailable'
              }
              assignment={assignment}
            />
          </div>
        </>
      )}
    </section>
  );
}
