import { FileText } from 'lucide-react';
import type { ReactNode } from 'react';
import { categoryLabels, type IncidentDetail } from './model';
import { localTime } from './workflow-ui';

export function IncidentOverview({
  incident,
  reporter,
  children,
}: {
  incident: IncidentDetail;
  reporter: boolean;
  children?: ReactNode;
}) {
  const reviewResolution = reporter && incident.status === 'resolved';
  const resolution = incident.resolution_note !== null && (
    <section className="panel detail-panel" aria-labelledby="resolution-heading">
      <h2 id="resolution-heading">Resolution</h2>
      <p className="text-preserved">{incident.resolution_note}</p>
    </section>
  );
  return (
    <div className="incident-overview">
      <div className="incident-report-content">
        {reviewResolution && resolution}
        {children}
        <section className="panel detail-panel" aria-labelledby="original-report-heading">
          <h2 id="original-report-heading">
            <FileText size={18} aria-hidden="true" />
            Original report
          </h2>
          <p className="text-preserved incident-description">{incident.description}</p>
          <h3>Affected system</h3>
          <p className="text-preserved">{incident.affected_system ?? 'Not provided'}</p>
        </section>
        {!reviewResolution && resolution}
      </div>
      <aside
        className="panel detail-panel incident-metadata"
        aria-labelledby="information-heading"
      >
        <h2 id="information-heading">Incident information</h2>
        <dl>
          <div>
            <dt>Category</dt>
            <dd>
              {incident.category ? categoryLabels[incident.category] : 'Not assessed'}
            </dd>
          </div>
          <div>
            <dt>Reported by</dt>
            <dd>{reporter ? 'You' : `User ${incident.reporter_id.slice(0, 8)}`}</dd>
          </div>
          <div>
            <dt>Last updated</dt>
            <dd>
              <time dateTime={incident.updated_at}>{localTime(incident.updated_at)}</time>
            </dd>
          </div>
          {incident.resolution_note === null && (
            <div>
              <dt>Resolution</dt>
              <dd>No resolution has been recorded.</dd>
            </div>
          )}
        </dl>
        <details className="incident-identifiers">
          <summary>Identifiers</summary>
          <dl>
            <div>
              <dt>Incident ID</dt>
              <dd className="metadata-id">{incident.id}</dd>
            </div>
            <div>
              <dt>Reporter ID</dt>
              <dd className="metadata-id">{incident.reporter_id}</dd>
            </div>
            {incident.assigned_analyst && (
              <div>
                <dt>Assigned analyst ID</dt>
                <dd className="metadata-id">{incident.assigned_analyst.id}</dd>
              </div>
            )}
          </dl>
        </details>
      </aside>
    </div>
  );
}
