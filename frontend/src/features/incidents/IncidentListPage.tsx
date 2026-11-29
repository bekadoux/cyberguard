import {
  AlertCircle,
  ChevronDown,
  ClipboardList,
  LoaderCircle,
  Plus,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useAuth } from '../auth/use-auth';
import { IncidentSeverityBadge } from './IncidentSeverityBadge';
import { IncidentStatusBadge } from './IncidentStatusBadge';
import { incidentErrorMessage } from './messages';
import {
  assessmentStatusLabels,
  categoryLabels,
  readFilters,
  reporterStatusLabels,
  statusLabels,
} from './model';
import { useIncidentList } from './use-incident-list';
import './incidents.css';

export function IncidentListPage() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [filtersOpen, setFiltersOpen] = useState(false);
  const professional = user?.role === 'analyst' || user?.role === 'admin';
  const requestedFilters = readFilters(params);
  const filters =
    !professional && requestedFilters?.aiRecommendation ? null : requestedFilters;
  const list = useIncidentList(filters);
  const title = professional ? 'Analyst queue' : 'My incidents';
  const activeFilterCount = [
    filters?.status,
    filters?.category,
    filters?.aiRecommendation,
  ].filter(Boolean).length;
  const filtered = activeFilterCount > 0;
  useEffect(() => {
    document.title = `${title} · CyberGuard`;
  }, [title]);

  function filter(name: 'status' | 'category' | 'ai_recommendation', value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next);
  }

  return (
    <section aria-labelledby="incidents-heading">
      <div className="page-heading">
        <div>
          <span className="eyebrow">INCIDENTS</span>
          <h1 id="incidents-heading">{title}</h1>
          <p>
            {professional
              ? 'Review reported security incidents, assign analysts, and manage investigations.'
              : 'Your reported security incidents, with the latest information available from your security team.'}
          </p>
        </div>
        <Link className="button button-primary report-incident-link" to="/incidents/new">
          <Plus size={18} aria-hidden="true" />
          Report an incident
        </Link>
      </div>
      <div className="panel incident-list-panel">
        <div className="incident-filters" role="group" aria-label="Filter incidents">
          <span className="filter-label">
            <SlidersHorizontal size={16} aria-hidden="true" />
            Filters
          </span>
          <button
            type="button"
            className="button button-secondary incident-filter-toggle"
            aria-expanded={filtersOpen}
            aria-controls="incident-filter-controls"
            onClick={() => setFiltersOpen(!filtersOpen)}
          >
            <SlidersHorizontal size={16} aria-hidden="true" />
            Filters
            {filtered && (
              <span className="incident-filter-count">{activeFilterCount}</span>
            )}
            <ChevronDown size={14} aria-hidden="true" />
          </button>
          <div
            id="incident-filter-controls"
            className="incident-filter-controls"
            data-expanded={filtersOpen}
          >
            <div className="incident-filter">
              <label htmlFor="filter-status">Status</label>
              <select
                id="filter-status"
                value={filters?.status ?? ''}
                onChange={(event) => filter('status', event.target.value)}
              >
                <option value="">All statuses</option>
                {Object.entries(professional ? statusLabels : reporterStatusLabels).map(
                  ([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ),
                )}
              </select>
            </div>
            <div className="incident-filter">
              <label htmlFor="filter-category">Category</label>
              <select
                id="filter-category"
                value={filters?.category ?? ''}
                onChange={(event) => filter('category', event.target.value)}
              >
                <option value="">All categories</option>
                {Object.entries(categoryLabels).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            {professional && (
              <div className="incident-filter incident-ai-filter">
                <label htmlFor="filter-ai-recommendation">AI recommendation</label>
                <select
                  id="filter-ai-recommendation"
                  value={filters?.aiRecommendation ?? ''}
                  onChange={(event) => filter('ai_recommendation', event.target.value)}
                >
                  <option value="">All incidents</option>
                  <option value="none">No recommendation</option>
                </select>
              </div>
            )}
            {(filtered || !filters) && (
              <button
                type="button"
                className="button button-secondary"
                onClick={() => setParams({})}
              >
                Clear filters
              </button>
            )}
          </div>
          <button
            type="button"
            className="button button-secondary refresh-incidents"
            disabled={!filters || list.phase === 'loading' || list.phase === 'more'}
            onClick={list.refresh}
          >
            <RefreshCw size={15} aria-hidden="true" />
            Refresh list
          </button>
        </div>
        {!filters ? (
          <div className="page-state">
            <AlertCircle aria-hidden="true" />
            <h2>Unsupported filters</h2>
            <p>Use the available filter controls, or clear the filters to start again.</p>
          </div>
        ) : list.phase === 'loading' ? (
          <div className="loading-state" role="status">
            <LoaderCircle className="spinner" size={20} aria-hidden="true" />
            Loading incidents…
          </div>
        ) : list.phase === 'error' ? (
          <div className="page-state">
            <AlertCircle aria-hidden="true" />
            <h2>Unable to load incidents</h2>
            <p role="alert">{incidentErrorMessage(list.error)}</p>
            <button className="button button-secondary" onClick={list.refresh}>
              Try again
            </button>
          </div>
        ) : (
          <>
            {list.incidents.length === 0 ? (
              <div className="page-state">
                <ClipboardList size={30} aria-hidden="true" />
                <h2>
                  {filtered
                    ? 'No matching incidents'
                    : professional
                      ? 'The queue is empty'
                      : 'No reports yet'}
                </h2>
                <p>
                  {filtered
                    ? 'Try a different status or category, or clear your filters.'
                    : 'Reported incidents will appear here.'}
                </p>
                {filtered ? (
                  <button
                    type="button"
                    className="button button-secondary"
                    onClick={() => setParams({})}
                  >
                    Reset filters
                  </button>
                ) : (
                  !professional && (
                    <Link className="button button-secondary" to="/incidents/new">
                      Report your first incident
                    </Link>
                  )
                )}
              </div>
            ) : (
              <div className="incident-table-wrap">
                <table className="incident-table" role="table">
                  <caption className="sr-only">{title}, newest first</caption>
                  <thead>
                    <tr role="row">
                      <th scope="col">Incident</th>
                      <th scope="col">Status</th>
                      {professional && <th scope="col">Confirmed severity</th>}
                      <th scope="col">Category</th>
                      {professional && <th scope="col">AI assessment</th>}
                      <th scope="col">{professional ? 'Reported' : 'Last updated'}</th>
                    </tr>
                  </thead>
                  <tbody role="rowgroup">
                    {list.incidents.map((incident) => {
                      const date = professional
                        ? incident.created_at
                        : incident.updated_at;
                      return (
                        <tr key={incident.id} role="row">
                          <td role="cell">
                            <Link
                              className="incident-title text-preserved"
                              to={`/incidents/${incident.id}`}
                              state={{ listSearch: params.toString() }}
                            >
                              {incident.title}
                            </Link>
                            <span className="incident-reference">
                              {incident.id.slice(0, 8)}
                              {professional && incident.reporter_id === user?.id
                                ? ' · Reported by you'
                                : ''}
                            </span>
                          </td>
                          <td role="cell">
                            <span className="incident-cell-label" aria-hidden="true">
                              Status:
                            </span>
                            <IncidentStatusBadge
                              status={incident.status}
                              reporter={!professional}
                            />
                          </td>
                          {professional && (
                            <td role="cell">
                              <span className="incident-cell-label" aria-hidden="true">
                                Confirmed severity:
                              </span>{' '}
                              {incident.severity ? (
                                <IncidentSeverityBadge severity={incident.severity} />
                              ) : (
                                <span className="muted">Not assessed</span>
                              )}
                            </td>
                          )}
                          <td role="cell">
                            <span className="incident-cell-label" aria-hidden="true">
                              Category:
                            </span>{' '}
                            {incident.category ? (
                              categoryLabels[incident.category]
                            ) : (
                              <span className="muted">Not assessed</span>
                            )}
                          </td>
                          {professional && (
                            <td role="cell">
                              <span className="incident-cell-label" aria-hidden="true">
                                AI assessment:
                              </span>{' '}
                              {incident.ai_assessment_status ? (
                                <span
                                  className={`incident-status assessment-${incident.ai_assessment_status}`}
                                >
                                  {assessmentStatusLabels[incident.ai_assessment_status]}
                                </span>
                              ) : (
                                <span className="muted">
                                  {incident.ai_assessment_status === null
                                    ? 'No assessment'
                                    : 'Unavailable'}
                                </span>
                              )}
                            </td>
                          )}
                          <td role="cell">
                            <span className="incident-cell-label" aria-hidden="true">
                              {professional ? 'Reported:' : 'Last updated:'}
                            </span>{' '}
                            <time dateTime={date}>
                              {new Date(date).toLocaleDateString(undefined, {
                                year: 'numeric',
                                month: 'short',
                                day: 'numeric',
                              })}
                            </time>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <div className="incident-list-footer">
              <span role="status">
                {list.incidents.length}{' '}
                {list.incidents.length === 1 ? 'incident' : 'incidents'} loaded · Newest
                first
              </span>
              {list.cursor && (
                <button
                  type="button"
                  className="button button-secondary"
                  onClick={() => void list.loadMore()}
                  disabled={list.phase === 'more'}
                >
                  {list.phase === 'more' ? 'Loading more…' : 'Load more'}
                </button>
              )}
            </div>
            {list.error !== null && (
              <div className="notice notice-error incident-more-error" role="alert">
                {incidentErrorMessage(list.error)} Use “Load more” to retry.
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
