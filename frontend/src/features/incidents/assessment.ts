import { ApiError, request } from '../../shared/api/client';
import {
  categoryLabels,
  invalidResponse,
  isRecord,
  isUUID,
  type IncidentCategory,
} from './model';

export const jobLabels = {
  queued: 'Queued',
  running: 'Running',
  completed: 'Completed',
  failed: 'Failed',
} as const;
// Stored schema 1.0 assessments can use either rubric. The shared
// credentials_entered key has different meanings; keep their labels separate.
export const legacyIndicatorLabels = {
  clicked_suspicious_link: 'Suspicious link clicked',
  credentials_entered: 'Credentials entered into a suspicious form',
  files_encrypted: 'Files encrypted',
  unauthorized_access: 'Unauthorized access reported',
} as const;
export const currentIndicatorLabels = {
  clicked_link: 'Link clicked (not merely received)',
  credentials_entered: 'Password or authentication code entered',
  attachment_opened: 'Attachment opened or file executed',
  payment_made: 'Payment or money transfer made',
  data_sent_out: 'Data sent outside the company',
  device_abnormal: 'Unusual device behavior',
  multiple_affected: 'Multiple employees or systems affected',
  ongoing: 'Activity still ongoing',
} as const;
export const domainIndicatorKeys = [
  'clicked_link',
  'credentials_entered',
  'attachment_opened',
  'payment_made',
  'data_sent_out',
  'device_abnormal',
  'multiple_affected',
  'ongoing',
] as const;

type IndicatorRubric = 'legacy' | 'current';
type JobStatus = keyof typeof jobLabels;
type Probabilities = Record<string, number>;
export type ExperimentalDisclosure = {
  label: 'experimental';
  format: 'cyberguard-research-deep-plus-v1' | 'cyberguard-research-qv-v1';
  model: 'answerdotai/ModernBERT-large';
  revision: string;
  weights_sha256: string;
  seed: number;
  rank: 0 | 16;
  yes_score: number;
  historical_validation_threshold: number;
  experimental_label: 'Yes' | 'Potentially';
};

type DisclosureFinding =
  | ExperimentalDisclosure
  | {
      label: 'not_scored';
      reason:
        'attention' | 'outside_scope' | 'insufficient_information' | 'model_unavailable';
    };

export type Assessment = {
  job: {
    id: string;
    incident_id: string;
    status: JobStatus;
    incident_revision: number;
    attempt_count: number;
    created_at: string;
    updated_at: string;
    finished_at: string | null;
    error_code: string | null;
  };
  result: {
    source_kind: 'fake' | 'kev_llm';
    created_at: string;
    assessment: {
      schema_version: '1.0';
      is_fake: boolean;
      disclaimer: string;
      disclosure?: DisclosureFinding;
      triage: {
        model: string;
        suggested_category: IncidentCategory | null;
        potential_impact: number | null;
        needs_human_review: boolean;
        raw_model_confidence: number | null;
        category_probabilities: Probabilities;
        indicator_probabilities: Probabilities;
        indicator_rubric: IndicatorRubric;
      };
      brief: {
        summary: string;
        reported_facts: string[];
        unknowns: string[];
        follow_up_questions: string[];
        suggested_steps: string[];
      };
    };
  } | null;
};

const text = (value: unknown): value is string => typeof value === 'string';
const date = (value: unknown): value is string =>
  text(value) && Number.isFinite(Date.parse(value));
const integer = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
function strings(value: unknown): string[] {
  if (!Array.isArray(value) || value.length > 5 || !value.every(text))
    return invalidResponse();
  return [...value];
}
function probabilities(value: unknown, labels: object): Probabilities {
  if (!isRecord(value)) return invalidResponse();
  const result: Probabilities = {};
  for (const [key, probability] of Object.entries(value)) {
    if (
      !Object.hasOwn(labels, key) ||
      typeof probability !== 'number' ||
      !Number.isFinite(probability) ||
      probability < 0 ||
      probability > 1
    )
      return invalidResponse();
    result[key] = probability;
  }
  return result;
}

function indicatorProbabilities(value: unknown): {
  values: Probabilities;
  rubric: IndicatorRubric;
} {
  if (!isRecord(value)) return invalidResponse();
  const keys = Object.keys(value);
  const hasLegacyOnly = keys.some(
    (key) =>
      Object.hasOwn(legacyIndicatorLabels, key) &&
      !Object.hasOwn(currentIndicatorLabels, key),
  );
  const hasCurrentOnly = keys.some(
    (key) =>
      Object.hasOwn(currentIndicatorLabels, key) &&
      !Object.hasOwn(legacyIndicatorLabels, key),
  );
  // A mixed rubric has no defined meaning under schema 1.0.
  if (hasLegacyOnly && hasCurrentOnly) return invalidResponse();
  // credentials_entered alone cannot identify a rubric. Interpret it using
  // the archived meaning rather than falsely relabeling a historical score.
  const rubric = hasCurrentOnly ? 'current' : 'legacy';
  return {
    values: probabilities(
      value,
      rubric === 'legacy' ? legacyIndicatorLabels : currentIndicatorLabels,
    ),
    rubric,
  };
}

export function indicatorRows(
  scores: Probabilities,
  rubric: IndicatorRubric,
): { key: string; label: string; probability: number | null }[] {
  const labels: Record<string, string> =
    rubric === 'legacy' ? legacyIndicatorLabels : currentIndicatorLabels;
  const rows: { key: string; label: string; probability: number | null }[] =
    Object.entries(scores).map(([key, probability]) => ({
      key,
      label: labels[key] ?? invalidResponse(),
      probability,
    }));
  if (rubric === 'legacy') {
    rows.push({
      key: 'current_credentials_entered',
      label: currentIndicatorLabels.credentials_entered,
      probability: null,
    });
  }
  return rows;
}

function disclosureFinding(value: unknown): DisclosureFinding | undefined {
  if (value === undefined || value === null) return undefined;
  if (!isRecord(value)) return invalidResponse();
  // Existing scored results continue using the legacy workflow. Do not reinterpret them.
  if (value.label === 'likely' || value.label === 'possible') return undefined;
  if (value.label === 'not_scored') {
    if (
      !text(value.reason) ||
      ![
        'attention',
        'outside_scope',
        'insufficient_information',
        'model_unavailable',
      ].includes(value.reason)
    )
      return invalidResponse();
    return {
      label: 'not_scored',
      reason: value.reason as Extract<
        DisclosureFinding,
        { label: 'not_scored' }
      >['reason'],
    };
  }
  const score = value.yes_score;
  const threshold = value.historical_validation_threshold;
  if (
    value.label !== 'experimental' ||
    value.schema_version !== '1.0' ||
    value.stage !== 1 ||
    value.risk_level !== 'R0' ||
    !Array.isArray(value.measures) ||
    value.measures.length !== 0 ||
    value.research_only !== true ||
    value.production_eligible !== false ||
    value.verified_intake_pairs !== 0 ||
    value.model !== 'answerdotai/ModernBERT-large' ||
    value.revision !== '45bb4654a4d5aaff24dd11d4781fa46d39bf8c13' ||
    !text(value.weights_sha256) ||
    !/^[a-f0-9]{64}$/.test(value.weights_sha256) ||
    !integer(value.seed) ||
    value.seed < 42 ||
    value.seed > 46 ||
    !(
      (value.format === 'cyberguard-research-deep-plus-v1' && value.rank === 0) ||
      (value.format === 'cyberguard-research-qv-v1' &&
        (value.rank === 0 || value.rank === 16) &&
        value.seed <= 44)
    ) ||
    typeof score !== 'number' ||
    !Number.isFinite(score) ||
    score < 0 ||
    score > 1 ||
    typeof threshold !== 'number' ||
    !Number.isFinite(threshold) ||
    threshold <= 0 ||
    threshold >= 1 ||
    value.experimental_label !== (score >= threshold ? 'Yes' : 'Potentially')
  )
    return invalidResponse();
  return {
    label: 'experimental',
    format: value.format,
    model: value.model,
    revision: value.revision,
    weights_sha256: value.weights_sha256,
    seed: value.seed,
    rank: value.rank,
    yes_score: score,
    historical_validation_threshold: threshold,
    experimental_label: score >= threshold ? 'Yes' : 'Potentially',
  };
}

/** Project stored, advisory output only; never merge suggestions into incident fields. */
export function parseAssessment(data: unknown, incidentId: string): Assessment {
  if (!isRecord(data) || !isRecord(data.job)) return invalidResponse();
  const job = data.job;
  if (
    !isUUID(job.id) ||
    job.incident_id !== incidentId ||
    job.kind !== 'initial_assessment' ||
    !text(job.status) ||
    !Object.hasOwn(jobLabels, job.status) ||
    !integer(job.incident_revision) ||
    job.incident_revision < 1 ||
    !integer(job.attempt_count) ||
    !date(job.created_at) ||
    !date(job.updated_at) ||
    (job.finished_at !== null && !date(job.finished_at)) ||
    (job.error_code !== null &&
      (!text(job.error_code) || !/^[a-z_]{1,50}$/.test(job.error_code)))
  )
    return invalidResponse();
  let result: Assessment['result'] = null;
  if (job.status === 'completed') {
    const row = data.result;
    if (
      !isRecord(row) ||
      (row.source_kind !== 'fake' && row.source_kind !== 'kev_llm') ||
      !date(row.created_at) ||
      !isRecord(row.assessment)
    )
      return invalidResponse();
    const assessment = row.assessment;
    if (
      assessment.schema_version !== '1.0' ||
      typeof assessment.is_fake !== 'boolean' ||
      assessment.is_fake !== (row.source_kind === 'fake') ||
      !text(assessment.disclaimer) ||
      !isRecord(assessment.triage) ||
      !isRecord(assessment.brief)
    )
      return invalidResponse();
    const triage = assessment.triage;
    const brief = assessment.brief;
    if (
      !text(triage.model) ||
      !triage.model ||
      (triage.suggested_category !== null &&
        (!text(triage.suggested_category) ||
          !Object.hasOwn(categoryLabels, triage.suggested_category))) ||
      (triage.potential_impact !== null &&
        (typeof triage.potential_impact !== 'number' ||
          !Number.isFinite(triage.potential_impact) ||
          triage.potential_impact < 0 ||
          triage.potential_impact > 3)) ||
      typeof triage.needs_human_review !== 'boolean' ||
      (triage.raw_model_confidence !== null &&
        (typeof triage.raw_model_confidence !== 'number' ||
          !Number.isFinite(triage.raw_model_confidence))) ||
      !text(brief.summary) ||
      !brief.summary ||
      Array.from(brief.summary).length > 900
    )
      return invalidResponse();
    const indicators = indicatorProbabilities(triage.indicator_probabilities);
    result = {
      source_kind: row.source_kind as 'fake' | 'kev_llm',
      created_at: row.created_at,
      assessment: {
        schema_version: '1.0',
        is_fake: assessment.is_fake,
        disclaimer: assessment.disclaimer,
        disclosure:
          row.source_kind === 'fake'
            ? undefined
            : disclosureFinding(assessment.disclosure),
        triage: {
          model: triage.model,
          suggested_category: triage.suggested_category as IncidentCategory | null,
          potential_impact: triage.potential_impact as number | null,
          needs_human_review: triage.needs_human_review,
          raw_model_confidence: triage.raw_model_confidence as number | null,
          category_probabilities: probabilities(
            triage.category_probabilities,
            categoryLabels,
          ),
          indicator_probabilities: indicators.values,
          indicator_rubric: indicators.rubric,
        },
        brief: {
          summary: brief.summary,
          reported_facts: strings(brief.reported_facts),
          unknowns: strings(brief.unknowns),
          follow_up_questions: strings(brief.follow_up_questions),
          suggested_steps: strings(brief.suggested_steps),
        },
      },
    };
  } else if (data.result !== null) return invalidResponse();
  return {
    job: {
      id: job.id,
      incident_id: incidentId,
      status: job.status as JobStatus,
      incident_revision: job.incident_revision,
      attempt_count: job.attempt_count,
      created_at: job.created_at,
      updated_at: job.updated_at,
      finished_at: job.finished_at as string | null,
      error_code: job.error_code as string | null,
    },
    result,
  };
}

export async function getAssessment(
  id: string,
  signal: AbortSignal,
): Promise<Assessment> {
  if (!isUUID(id)) throw new ApiError(404, 'not_found');
  return parseAssessment(
    await request(`/incidents/${encodeURIComponent(id)}/assessment`, {
      service: 'ai',
      expectedStatus: 200,
      signal,
    }),
    id,
  );
}

export function assessmentError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 404)
      return 'No assessment is available for this report. Older reports may not have an assessment job.';
    if (error.status === 403) return 'You do not have access to this assessment.';
    if (error.status === 503 || error.status === 502)
      return 'AI assessment is temporarily unavailable or is not enabled in this environment.';
    if (error.code === 'invalid_response')
      return 'The assessment service returned an unexpected response. No result has been displayed.';
  }
  return 'Unable to load the assessment. Check your connection and try again.';
}

export function assessmentFailure(code: string | null): string {
  if (code === 'stale_context')
    return 'The report changed after this assessment was scheduled.';
  if (code === 'go_context_unavailable')
    return 'The worker could not retrieve the incident context.';
  return 'The assessment could not be completed. No verified AI result is available.';
}
