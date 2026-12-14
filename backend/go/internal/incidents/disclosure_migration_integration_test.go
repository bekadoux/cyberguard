//go:build integration

package incidents

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	db "github.com/bekadoux/cyberguard/backend/go/internal/db/incidents"
	"github.com/bekadoux/cyberguard/backend/go/internal/migrations"
	"github.com/bekadoux/cyberguard/backend/go/internal/testutil"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/stdlib"
)

func TestDisclosureAuditMigration(t *testing.T) {
	const directory = "../../../../db/migrations/incidents"
	f := testutil.IncidentsAtVersion(t, directory, 11)
	ctx, cancel := context.WithTimeout(t.Context(), time.Minute)
	defer cancel()
	sql := stdlib.OpenDB(*f.Migrator.Config().ConnConfig)
	defer sql.Close()
	provider, err := migrations.NewProvider(sql, os.DirFS(directory))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := provider.UpTo(ctx, 12); err != nil {
		t.Fatal(err)
	}
	if _, err := provider.DownTo(ctx, 11); err != nil {
		t.Fatalf("empty disclosure audit should be reversible: %v", err)
	}
	service, err := New(db.New(f.Runtime))
	if err != nil {
		t.Fatal(err)
	}
	incident, err := service.Create(ctx, testActor(), Input{Title: "Disclosure", Description: "Test upgrade"})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := f.Migrator.Exec(ctx, `WITH result AS (
		INSERT INTO assessment_results(job_id, incident_id, assessment, source_kind)
		SELECT id, incident_id, '{}', 'kev_llm' FROM assessment_jobs WHERE incident_id=$1
		RETURNING job_id
	) INSERT INTO disclosure_decisions
		(job_id, revision, analyst_id, outcome, personal_data_involved, weakness_found, category, recommendations)
		SELECT job_id, 1, gen_random_uuid(), 'unclear', 'no', false, 'other',
		    '{"stage":2,"rules_version":"1.0","measure_ids":["M13"]}' FROM result`, incident.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := provider.UpTo(ctx, 12); err != nil {
		t.Fatal(err)
	}
	_, err = provider.DownTo(ctx, 10)
	var pgerr *pgconn.PgError
	if !errors.As(err, &pgerr) || pgerr.Message != "disclosure decisions exist; refusing destructive downgrade" {
		t.Fatalf("expected refusal to drop disclosure history, got %v", err)
	}
	var count int
	err = f.Runtime.QueryRow(ctx, `SELECT count(*) FROM disclosure_decisions d
		JOIN incident_actions a ON a.actor_id=d.analyst_id AND a.created_at=d.created_at
		WHERE a.incident_id=$1 AND a.action='disclosure_decision_recorded'
		  AND a.details=jsonb_build_object('job_id',d.job_id,'revision',d.revision)`, incident.ID).Scan(&count)
	if err != nil || count != 1 {
		t.Fatalf("expected the original decision and its audit link: count=%d err=%v", count, err)
	}
}
