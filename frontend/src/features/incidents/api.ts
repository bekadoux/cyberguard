import { ApiError, request } from '../../shared/api/client';
import {
  isUUID,
  invalidResponse,
  parseDetail,
  parsePage,
  type IncidentDetail,
  type IncidentFilters,
  type IncidentPage,
} from './model';
import { submissionBody, type IncidentInput } from './submission';

export const incidentsApi = {
  async create(input: IncidentInput): Promise<IncidentDetail> {
    return parseDetail(
      await request('/incidents', {
        method: 'POST',
        expectedStatus: 201,
        body: submissionBody(input),
      }),
    );
  },
  async get(id: string, signal?: AbortSignal): Promise<IncidentDetail> {
    if (!isUUID(id)) throw new ApiError(404, 'not_found');
    const incident = parseDetail(
      await request(`/incidents/${encodeURIComponent(id)}`, { signal }),
    );
    return incident.id.toLowerCase() === id.toLowerCase() ? incident : invalidResponse();
  },
  async list(
    filters: IncidentFilters,
    cursor?: string,
    signal?: AbortSignal,
  ): Promise<IncidentPage> {
    const params = new URLSearchParams({ limit: '20' });
    if (filters.status) params.set('status', filters.status);
    if (filters.category) params.set('category', filters.category);
    if (filters.aiRecommendation)
      params.set('ai_recommendation', filters.aiRecommendation);
    if (cursor) params.set('cursor', cursor);
    return parsePage(await request(`/incidents?${params}`, { signal }));
  },
};
