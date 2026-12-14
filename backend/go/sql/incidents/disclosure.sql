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
WHERE i.id=sqlc.arg(incident_id) AND ar.job_id=sqlc.arg(job_id)
    AND (i.archived_at IS NULL OR sqlc.arg(include_archived)::boolean);

-- name: DisclosureContext :one
-- Caller holds the incident row lock through revision check and insert.
SELECT COALESCE((SELECT max(d.revision) FROM disclosure_decisions d
                 WHERE d.job_id=ar.job_id),0)::int AS revision,
    (ar.source_kind='kev_llm' AND j.status='completed'
        AND ar.assessment @> '{"schema_version":"1.0","is_fake":false,"triage":{}}')::boolean AS eligible,
    -- Keep JSON types intact so malformed inputs cannot turn into rule defaults.
    jsonb_build_object(
        'disclosure', ar.assessment->'disclosure',
        'potential_impact', ar.assessment #> '{triage,potential_impact}',
        -- Rejection leaves the stored assessment intact but rules out its category fallback.
        'suggested_category', CASE WHEN NOT EXISTS (
            SELECT 1 FROM incident_actions a
            WHERE a.incident_id=ar.incident_id AND a.action='ai_feedback_submitted'
                AND (a.details->>'job_id')::uuid=ar.job_id AND a.details->>'decision'='rejected'
        ) THEN ar.assessment #> '{triage,suggested_category}' END
    )::jsonb AS inputs
FROM assessment_results ar JOIN assessment_jobs j ON j.id=ar.job_id
WHERE ar.job_id=sqlc.arg(job_id) AND ar.incident_id=sqlc.arg(incident_id);

-- name: AppendDisclosureDecision :exec
INSERT INTO disclosure_decisions
    (job_id,revision,analyst_id,outcome,personal_data_involved,weakness_found,category,recommendations)
VALUES ($1,$2,$3,$4,$5,$6,$7,$8);
