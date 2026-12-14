-- +goose Up
-- One immutable entry per human revision. The unique result job determines
-- the incident; the identity database is separate, so actor IDs are snapshots.
CREATE TABLE disclosure_decisions (
    job_id UUID NOT NULL REFERENCES assessment_results(job_id),
    revision INTEGER NOT NULL CHECK (revision > 0),
    analyst_id UUID NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('confirmed','not_confirmed','unclear')),
    personal_data_involved TEXT NOT NULL CHECK (personal_data_involved IN ('yes','no','unknown')),
    weakness_found BOOLEAN NOT NULL,
    category TEXT NOT NULL,
    recommendations JSONB NOT NULL CHECK (
        jsonb_typeof(recommendations) = 'object'
        AND recommendations @> '{"stage":2}'
        AND recommendations ? 'measure_ids'
        AND jsonb_typeof(recommendations->'measure_ids') = 'array'
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (job_id, revision)
);
GRANT SELECT, INSERT ON disclosure_decisions TO go_incidents;

-- +goose Down
DROP TABLE disclosure_decisions;
