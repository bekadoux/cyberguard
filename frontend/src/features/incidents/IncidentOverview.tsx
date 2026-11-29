import { ClipboardCheck, FileText, Flag } from 'lucide-react';
import { useRef, useState } from 'react';
import { IncidentSeverityBadge } from './IncidentSeverityBadge';
import type { WorkflowAction } from './IncidentWorkflow';
import { categoryLabels, type IncidentDetail } from './model';

export function IncidentOverview({
  incident,
  reporter,
  staff,
  assignment,
  canEdit,
  onAction,
}: {
  incident: IncidentDetail;
  reporter: boolean;
  staff: boolean;
  assignment: string;
  canEdit: boolean;
  onAction: (action: WorkflowAction) => void;
}) {
  return (
    <div className="incident-section-stack">
      <section className="panel detail-panel" aria-labelledby="original-report-heading">
        <h2 id="original-report-heading">
          <FileText size={18} aria-hidden="true" /> Original report
        </h2>
        <p className="incident-report-by muted">
          Reported by{' '}
          {reporter
            ? 'you'
            : (incident.reporter_username ?? `User ${incident.reporter_id.slice(0, 8)}`)}
        </p>
        <p className="text-preserved incident-description">{incident.description}</p>
        <div className="incident-reported-system">
          <h3>Current affected system</h3>
          <p className="text-preserved">{incident.affected_system ?? 'Not provided'}</p>
          <p className="muted">This field can be updated by authorized staff.</p>
        </div>
      </section>
      <section className="panel detail-panel" aria-labelledby="confirmed-details-heading">
        <h2 id="confirmed-details-heading">
          <ClipboardCheck size={18} aria-hidden="true" /> Confirmed incident details
        </h2>
        <dl className="incident-facts">
          <div>
            <dt>Confirmed category</dt>
            <dd>
              {incident.category ? categoryLabels[incident.category] : 'Not assessed'}
            </dd>
          </div>
          {staff && Object.hasOwn(incident, 'severity') && (
            <div>
              <dt>Confirmed severity</dt>
              <dd>
                {incident.severity ? (
                  <IncidentSeverityBadge severity={incident.severity} />
                ) : (
                  'Not assessed'
                )}
              </dd>
            </div>
          )}
          <div>
            <dt>Affected system</dt>
            <dd className="text-preserved">
              {incident.affected_system ?? 'Not provided'}
            </dd>
          </div>
          <div>
            <dt>Assigned analyst</dt>
            <dd>{assignment}</dd>
          </div>
        </dl>
        {canEdit && (
          <button
            className="button button-secondary"
            type="button"
            onClick={() => onAction('edit')}
          >
            Edit details
          </button>
        )}
      </section>
      <section className="panel detail-panel" aria-labelledby="resolution-heading">
        <h2 id="resolution-heading" tabIndex={-1}>
          <Flag size={18} aria-hidden="true" /> Resolution
        </h2>
        <p className="text-preserved">
          {incident.resolution_note ?? 'No resolution has been recorded.'}
        </p>
        {reporter && incident.status === 'resolved' && (
          <div className="incident-resolution-actions">
            <button
              className="button button-primary"
              type="button"
              onClick={() => onAction('closed')}
            >
              Confirm and close
            </button>
            <button
              className="button button-secondary"
              type="button"
              onClick={() => onAction('investigating')}
            >
              Request another review
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

function CopyableIdentifier({
  label,
  value,
  name,
}: {
  label: string;
  value: string;
  name?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [feedback, setFeedback] = useState('');

  async function copy() {
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(value);
        setFeedback(`${label} copied.`);
        return;
      }
    } catch {
      // On local HTTP or when permissions are denied, leave the value selected.
    }
    input.current?.focus();
    input.current?.select();
    setFeedback(`${label} selected. Copy the selected text.`);
  }

  return (
    <div className="incident-id-field">
      <label>
        <span className="incident-id-caption">
          <span>{label}</span>
          {name && <strong>{name}</strong>}
        </span>
        <input ref={input} readOnly value={value} />
      </label>
      <button
        aria-label={`Copy ${label}`}
        className="button button-secondary"
        type="button"
        onClick={() => void copy()}
      >
        Copy
      </button>
      {feedback && <p role="status">{feedback}</p>}
    </div>
  );
}

export function IncidentDetails({
  incident,
  reporterName,
  assignment,
}: {
  incident: IncidentDetail;
  reporterName: string;
  assignment: string;
}) {
  return (
    <section
      className="panel detail-panel incident-identifiers"
      aria-labelledby="incident-details-heading"
    >
      <details open>
        <summary id="incident-details-heading">Details</summary>
        <CopyableIdentifier label="Incident ID" value={incident.id} />
        <CopyableIdentifier
          label="Reporter ID"
          value={incident.reporter_id}
          name={reporterName}
        />
        {incident.assigned_analyst && (
          <CopyableIdentifier
            label="Assigned analyst ID"
            value={incident.assigned_analyst.id}
            name={assignment}
          />
        )}
      </details>
    </section>
  );
}
