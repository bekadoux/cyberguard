-- +goose Up
-- Keep the job and revision discoverable from staff history after archiving.
-- The findings and recommendations remain in disclosure_decisions only.
LOCK TABLE disclosure_decisions IN SHARE ROW EXCLUSIVE MODE;
INSERT INTO incident_actions (incident_id, actor_id, action, details, created_at)
SELECT ar.incident_id, d.analyst_id, 'disclosure_decision_recorded',
       jsonb_build_object('job_id', d.job_id, 'revision', d.revision), d.created_at
FROM disclosure_decisions d JOIN assessment_results ar ON ar.job_id = d.job_id;

-- +goose StatementBegin
CREATE FUNCTION audit_disclosure_decision() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO incident_actions (incident_id, actor_id, action, details, created_at)
    SELECT ar.incident_id, NEW.analyst_id, 'disclosure_decision_recorded',
           jsonb_build_object('job_id', NEW.job_id, 'revision', NEW.revision), NEW.created_at
    FROM assessment_results ar WHERE ar.job_id = NEW.job_id;
    RETURN NEW;
END;
$$;
-- +goose StatementEnd
CREATE TRIGGER disclosure_decision_audit AFTER INSERT ON disclosure_decisions
    FOR EACH ROW EXECUTE FUNCTION audit_disclosure_decision();
REVOKE ALL ON FUNCTION audit_disclosure_decision() FROM PUBLIC;

-- +goose Down
-- Never reach 00011's unconditional DROP TABLE with recorded decisions.
LOCK TABLE disclosure_decisions IN ACCESS EXCLUSIVE MODE;
-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM disclosure_decisions) THEN
        RAISE EXCEPTION 'disclosure decisions exist; refusing destructive downgrade';
    END IF;
END;
$$;
-- +goose StatementEnd
DROP TRIGGER disclosure_decision_audit ON disclosure_decisions;
DROP FUNCTION audit_disclosure_decision();
