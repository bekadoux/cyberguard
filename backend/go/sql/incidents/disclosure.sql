-- name: DisclosureHistory :one
SELECT COALESCE((
    SELECT jsonb_agg(jsonb_build_object(
        'revision',d.revision,'analyst_id',d.analyst_id,'created_at',d.created_at,
        'outcome',d.outcome,'personal_data_involved',d.personal_data_involved,
        'weakness_found',d.weakness_found,'category',d.category,
        'recommendations',d.recommendations) ORDER BY d.revision DESC)
    FROM disclosure_decisions d WHERE d.job_id=ar.job_id
), '[]'::jsonb)::jsonb AS decisions
FROM assessment_results ar JOIN incidents i ON i.id=ar.incident_id
WHERE i.id=sqlc.arg(incident_id) AND ar.job_id=sqlc.arg(job_id) AND i.archived_at IS NULL;

-- name: DisclosureContext :one
-- Caller holds the incident row lock through revision check and insert.
SELECT COALESCE((SELECT max(d.revision) FROM disclosure_decisions d
                 WHERE d.job_id=ar.job_id),0)::int AS revision,
    COALESCE(ar.assessment #>> '{disclosure,priority}','')::text AS priority,
    COALESCE((ar.assessment #>> '{triage,potential_impact}')::float8,2)::float8 AS impact,
    (ar.assessment @> '{"disclosure":{"credentials_entered":true}}')::boolean AS credentials,
    COALESCE(ar.source_kind='kev_llm' AND j.status='completed'
        AND ar.assessment #>> '{disclosure,schema_version}'='1.0'
        AND ar.assessment #>> '{disclosure,label}' IN ('likely','possible'),false)::boolean AS eligible
FROM assessment_results ar JOIN assessment_jobs j ON j.id=ar.job_id
WHERE ar.job_id=sqlc.arg(job_id) AND ar.incident_id=sqlc.arg(incident_id);

-- name: AppendDisclosureDecision :exec
INSERT INTO disclosure_decisions
    (job_id,revision,analyst_id,outcome,personal_data_involved,weakness_found,category,recommendations)
VALUES ($1,$2,$3,$4,$5,$6,$7,$8);
