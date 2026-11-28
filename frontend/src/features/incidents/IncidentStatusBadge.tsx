import { statusLabels, type IncidentStatus } from './model';

export function IncidentStatusBadge({
  status,
  reporter = false,
}: {
  status: IncidentStatus;
  reporter?: boolean;
}) {
  const label =
    reporter && status === 'awaiting_reporter' ? 'Action needed' : statusLabels[status];
  return <span className={`incident-status status-${status}`}>{label}</span>;
}
