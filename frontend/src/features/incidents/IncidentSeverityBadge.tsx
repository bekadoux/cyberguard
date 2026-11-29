import { severityLabels, type IncidentSeverity } from './model';

const priorities: Record<IncidentSeverity, string> = {
  critical: 'P1',
  high: 'P2',
  medium: 'P3',
  low: 'P4',
};

export function IncidentSeverityBadge({ severity }: { severity: IncidentSeverity }) {
  return (
    <span className={`severity-badge severity-${severity}`}>
      {priorities[severity]} · {severityLabels[severity]}
    </span>
  );
}
