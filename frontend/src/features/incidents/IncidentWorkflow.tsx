import { X } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useAuth } from '../auth/use-auth';
import { ApiError } from '../../shared/api/client';
import type { IncidentDetail, IncidentStatus } from './model';
import { AssignmentPicker } from './AssignmentPicker';
import { ConfirmedFields } from './ConfirmedFields';
import { workflowApi, type IncidentFields } from './workflow-api';
import {
  actionError,
  availableTransitions,
  terminal,
  type WorkflowTransition,
} from './workflow-ui';

export type WorkflowAction = 'assign' | 'edit' | 'archive' | WorkflowTransition;

function reasonDraftKey(action: WorkflowAction, current: IncidentStatus) {
  return action === 'archive' ? action : `${current}/${action}`;
}

function actionLabel(action: WorkflowAction, current: IncidentStatus): string {
  switch (action) {
    case 'investigating':
      if (current === 'resolved') return 'Request another review';
      return current === 'triage' ? 'Start investigation' : 'Reopen investigation';
    case 'false_positive':
      return 'Mark false positive';
    case 'awaiting_reporter':
      return 'Request reporter reply';
    case 'resolved':
      return 'Mark resolved';
    case 'closed':
      return 'Confirm and close';
    case 'assign':
      return 'Assign / reassign';
    case 'edit':
      return 'Edit confirmed fields';
    case 'archive':
      return 'Archive incident';
  }
}

export function IncidentWorkflow({
  incident,
  canEdit,
  action,
  onAction,
  onChanged,
  discussionLink,
  resolutionLink,
  backToList,
}: {
  incident: IncidentDetail;
  canEdit: boolean;
  action: WorkflowAction | null;
  onAction: (action: WorkflowAction | null) => void;
  onChanged: (saved?: IncidentFields) => void;
  discussionLink: ReactNode;
  resolutionLink: ReactNode;
  backToList: () => void;
}) {
  const { user, pending, runProtected } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{
    action: WorkflowAction | 'claim';
    text: string;
  }>();
  const [success, setSuccess] = useState('');
  const [reasons, setReasons] = useState<Partial<Record<string, string>>>({});
  const [openedEdit, setOpenedEdit] = useState(false);
  const [openedAssign, setOpenedAssign] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const feedback = useRef<HTMLParagraphElement>(null);

  const canClaim =
    (user?.role === 'admin' || user?.role === 'analyst') &&
    incident.status === 'submitted' &&
    !incident.assigned_analyst_id;
  const canAssign =
    user?.role === 'admin' && !['resolved', ...terminal].includes(incident.status);
  const canArchive = user?.role === 'admin';
  const transitions = availableTransitions(incident, user?.role, user?.id);
  const reviewing = incident.status === 'resolved' && incident.reporter_id === user?.id;
  const active =
    action &&
    (action === 'edit'
      ? canEdit
      : action === 'assign'
        ? canAssign
        : action === 'archive'
          ? canArchive
          : transitions.includes(action));
  const disabled = busy || pending;
  const reasonRequired =
    action === 'archive' ||
    action === 'false_positive' ||
    (action === 'investigating' && incident.status !== 'triage');
  const reason = (action && reasons[reasonDraftKey(action, incident.status)]) || '';
  if (action === 'edit' && !openedEdit) setOpenedEdit(true);
  if (action === 'assign' && !openedAssign) setOpenedAssign(true);

  useEffect(() => {
    const sheet = dialog.current;
    if (!sheet) return;
    if (active && !sheet.open) sheet.showModal();
    if (!active && sheet.open) sheet.close();
  }, [active]);

  useEffect(() => {
    if (success && document.activeElement === document.body) feedback.current?.focus();
  }, [success, incident.status]);

  function prerequisite(status: WorkflowAction) {
    if (
      status === 'investigating' &&
      incident.status === 'triage' &&
      (!incident.category || !incident.severity)
    )
      return 'Save a confirmed category and severity first.';
    if (status === 'resolved' && !incident.resolution_note?.trim())
      return 'Save a resolution note before resolving the incident.';
    return '';
  }
  const editIsNext = transitions[0] && !!prerequisite(transitions[0]);

  async function submit(
    kind: WorkflowAction | 'claim',
    request: () => Promise<unknown>,
    message: string,
    afterSave: () => void = onChanged,
  ) {
    if (disabled) return;
    setBusy(true);
    setError(undefined);
    setSuccess('');
    try {
      await runProtected(request);
      if (kind !== 'claim') {
        dialog.current?.close();
        onAction(null);
        if (kind !== 'assign' && kind !== 'edit')
          setReasons((drafts) => ({
            ...drafts,
            [reasonDraftKey(kind, incident.status)]: '',
          }));
      }
      setSuccess(message);
      afterSave();
    } catch (cause) {
      setError({
        action: kind,
        text:
          kind === 'awaiting_reporter' &&
          cause instanceof ApiError &&
          cause.status === 409
            ? 'Post a new unanswered public question in Discussion before requesting a reply.'
            : actionError(cause),
      });
    } finally {
      setBusy(false);
    }
  }

  // The reporter's reply callout already supplies the next action in this state.
  if (user?.role === 'employee' && incident.status === 'awaiting_reporter' && !success)
    return null;

  return (
    <section
      className="panel detail-panel incident-action-center"
      aria-labelledby="workflow-heading"
    >
      <h2 id="workflow-heading" tabIndex={-1}>
        Next steps
      </h2>
      {success && (
        <p ref={feedback} role="status" tabIndex={-1} className="notice notice-success">
          {success}
        </p>
      )}
      {error?.action === 'claim' && (
        <p role="alert" className="notice notice-error">
          {error.text}
        </p>
      )}
      <div className="incident-action-list">
        {reviewing && (
          <div>
            <p className="muted">
              Review the recorded resolution and decide what happens next.
            </p>
            {incident.resolution_note && (
              <p className="text-preserved incident-resolution-preview">
                {incident.resolution_note.length > 180
                  ? `${incident.resolution_note.slice(0, 180)}…`
                  : incident.resolution_note}
              </p>
            )}
            {resolutionLink}
          </div>
        )}
        {canClaim && (
          <button
            type="button"
            className="button button-primary"
            disabled={disabled}
            onClick={() =>
              void submit(
                'claim',
                () => workflowApi.claim(incident.id),
                'Incident claimed.',
              )
            }
          >
            {busy ? 'Claiming…' : 'Claim incident'}
          </button>
        )}
        {!reviewing &&
          transitions.map((status, index) => {
            const blocked = prerequisite(status);
            return (
              <div key={status}>
                <button
                  type="button"
                  className={`button ${index === 0 && !blocked ? 'button-primary' : 'button-secondary'}`}
                  disabled={disabled || !!blocked}
                  aria-describedby={blocked ? `prerequisite-${status}` : undefined}
                  onClick={() => onAction(status)}
                >
                  {actionLabel(status, incident.status)}
                </button>
                {blocked && (
                  <p className="muted" id={`prerequisite-${status}`}>
                    {blocked}
                  </p>
                )}
              </div>
            );
          })}
        {canEdit && (
          <button
            type="button"
            className={`button ${editIsNext ? 'button-primary' : 'button-secondary'}`}
            disabled={disabled}
            onClick={() => onAction('edit')}
          >
            Edit confirmed fields
          </button>
        )}
        {canAssign && (
          <button
            type="button"
            className="button button-secondary"
            disabled={disabled}
            onClick={() => onAction('assign')}
          >
            Assign / reassign
          </button>
        )}
        {!reviewing &&
          !canClaim &&
          !canEdit &&
          !canAssign &&
          transitions.length === 0 && (
            <p className="muted">
              No workflow changes are available for your role or assignment.
            </p>
          )}
        {canArchive && (
          <details className="incident-disclosure">
            <summary>More actions</summary>
            <button
              type="button"
              className="button button-danger"
              disabled={disabled}
              onClick={() => onAction('archive')}
            >
              Archive incident
            </button>
          </details>
        )}
      </div>
      <dialog
        ref={dialog}
        className="incident-action-sheet"
        aria-labelledby="incident-action-title"
        onCancel={(event) => {
          if (busy) event.preventDefault();
        }}
        onClose={() => {
          if (!dialog.current?.open) onAction(null);
        }}
      >
        <div className="incident-sheet-heading">
          <h2 id="incident-action-title">
            {action && actionLabel(action, incident.status)}
          </h2>
          <button
            type="button"
            aria-label="Close action"
            className="button button-secondary"
            disabled={busy}
            onClick={() => dialog.current?.close()}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        {busy && <p role="status">Saving…</p>}
        {error && error.action === action && (
          <p role="alert" className="notice notice-error">
            {error.text}
          </p>
        )}
        {canEdit && openedEdit && (
          <div hidden={action !== 'edit'}>
            <ConfirmedFields
              incident={incident}
              disabled={disabled}
              save={(patch) =>
                void submit(
                  'edit',
                  () => workflowApi.fields(incident.id, patch),
                  'Incident fields saved.',
                  () => onChanged(patch),
                )
              }
            />
          </div>
        )}
        {canAssign && openedAssign && (
          <div hidden={action !== 'assign'}>
            <AssignmentPicker
              disabled={disabled}
              currentId={incident.assigned_analyst_id}
              assign={(id) =>
                void submit(
                  'assign',
                  () => workflowApi.assign(incident.id, id),
                  'Assignment updated.',
                )
              }
            />
          </div>
        )}
        {action && active && action !== 'edit' && action !== 'assign' && (
          <form
            className="workflow-form"
            onSubmit={(event) => {
              event.preventDefault();
              if ((reasonRequired && !reason.trim()) || prerequisite(action)) return;
              if (action === 'archive') {
                void submit(
                  action,
                  () => workflowApi.archive(incident.id, reason.trim()),
                  'Incident archived.',
                  backToList,
                );
              } else {
                void submit(
                  action,
                  () => workflowApi.transition(incident.id, action, reason.trim()),
                  'Incident status updated.',
                );
              }
            }}
          >
            {action === 'archive' && (
              <p>Archiving removes this incident from active incident lists.</p>
            )}
            {action === 'awaiting_reporter' && (
              <p>
                Before requesting a reply, post a new unanswered public question in{' '}
                {busy ? 'Discussion' : discussionLink}.
              </p>
            )}
            {action === 'investigating' && reviewing && (
              <p>
                Your reason will be posted publicly and the investigation will reopen.
              </p>
            )}
            {prerequisite(action) && <p>{prerequisite(action)}</p>}
            <label>
              {action === 'archive'
                ? 'Archive reason'
                : `Reason ${reasonRequired ? '(required)' : '(optional)'}`}
              <textarea
                required={reasonRequired}
                maxLength={2000}
                rows={3}
                value={reason}
                disabled={disabled}
                onChange={(event) => {
                  const value = event.target.value;
                  setReasons((drafts) => ({
                    ...drafts,
                    [reasonDraftKey(action, incident.status)]: value,
                  }));
                }}
              />
            </label>
            <button
              type="submit"
              className={`button ${action === 'archive' ? 'button-danger' : 'button-primary'}`}
              disabled={
                disabled || !!prerequisite(action) || (reasonRequired && !reason.trim())
              }
            >
              {action === 'archive'
                ? 'Confirm archive'
                : actionLabel(action, incident.status)}
            </button>
          </form>
        )}
      </dialog>
    </section>
  );
}
