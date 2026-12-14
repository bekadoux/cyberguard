//go:build integration

package httpapi

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/bekadoux/cyberguard/backend/go/internal/auth"
	"github.com/bekadoux/cyberguard/backend/go/internal/config"
	"github.com/bekadoux/cyberguard/backend/go/internal/db/identity"
	incidentdb "github.com/bekadoux/cyberguard/backend/go/internal/db/incidents"
	"github.com/bekadoux/cyberguard/backend/go/internal/demoseed"
	"github.com/bekadoux/cyberguard/backend/go/internal/sessionstore"
	"github.com/bekadoux/cyberguard/backend/go/internal/testutil"
	"github.com/jackc/pgx/v5/pgtype"
)

func TestHandoffWorkflowDatabasePermissions(t *testing.T) {
	identities := testutil.Identity(t, "../../../../db/migrations/identity")
	reports := testutil.Incidents(t, "../../../../db/migrations/incidents")
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	accounts := []demoseed.Account{
		{Username: "employee_a", Role: "employee", Password: rand.Text()},
		{Username: "employee_b", Role: "employee", Password: rand.Text()},
		{Username: "analyst", Role: "analyst", Password: rand.Text()},
		{Username: "admin", Role: "admin", Password: rand.Text()},
	}
	if _, err := demoseed.Seed(ctx, identities.Migrator, accounts); err != nil {
		t.Fatal(err)
	}
	users := identity.New(identities.Runtime)
	cfg := config.AuthConfig{Environment: "development", CookieSecure: false, Lifetime: time.Hour, IdleTimeout: 30 * time.Minute,
		TrustedOrigins: []string{"http://127.0.0.1:5173"}}
	authn, router := concurrencyApp(t, users, cfg, sessionstore.NewPostgres(identities.Runtime))
	authn.limiter = auth.NewLoginLimiter(1000, time.Minute, 1000)
	api, err := NewIncidentAPI(incidentdb.New(reports.Runtime), users, authn)
	if err != nil {
		t.Fatal(err)
	}
	api.EnableHandoff(reports.Runtime, identities.Runtime, false)
	api.Mount(router)
	login := func(account demoseed.Account) *http.Cookie {
		t.Helper()
		data, _ := json.Marshal(map[string]string{"username": account.Username, "password": account.Password})
		result := authRequest(router, http.MethodPost, "/auth/login", string(data), nil)
		if result.Code != 200 {
			t.Fatalf("login %s failed: %d", account.Username, result.Code)
		}
		return sessionCookie(t, result, authn.sessions.Cookie.Name)
	}
	emp1, emp2, analyst, admin := login(accounts[0]), login(accounts[1]), login(accounts[2]), login(accounts[3])
	request := func(method, path, body string, login *http.Cookie, want int) {
		t.Helper()
		result := authRequest(router, method, path, body, login)
		if result.Code != want {
			t.Fatalf("%s %s: got %d want %d; body: %s", method, path, result.Code, want, result.Body.String())
		}
	}
	created := authRequest(router, "POST", "/incidents", validIncident, emp1)
	if created.Code != 201 {
		t.Fatalf("create: %s", created.Body.String())
	}
	id := incidentJSON(t, created)["incident"].(map[string]any)["id"].(string)
	base := "/incidents/" + id
	request("GET", base+"/comments", "", emp2, 404)
	request("POST", base+"/claim", "{}", emp1, 403)
	request("POST", base+"/claim", "{}", analyst, 200)
	request("POST", base+"/claim", "{}", admin, 409)
	// Synthetic stored results exercise the real runtime grants and transaction,
	// not model inference. A fixture source must be rejected before any review.
	var job pgtype.UUID
	err = reports.Migrator.QueryRow(ctx, `WITH completed AS (
        UPDATE assessment_jobs SET status='completed',finished_at=now()
        WHERE incident_id=$1 RETURNING id,incident_id
    ) INSERT INTO assessment_results(job_id,incident_id,assessment,source_kind)
      SELECT id,incident_id,'{"triage":{"suggested_category":"phishing"}}'::jsonb,'fake'
      FROM completed RETURNING job_id`, id).Scan(&job)
	if err != nil {
		t.Fatal(err)
	}
	feedbackURL := base + "/ai-feedback/" + job.String()
	request("GET", feedbackURL, "", emp1, 403)
	request("GET", feedbackURL, "", nil, 401)
	request("GET", base+"/ai-feedback/not-a-uuid", "", analyst, 404)
	unreviewed := authRequest(router, "GET", feedbackURL, "", analyst)
	if review, ok := incidentJSON(t, unreviewed)["review"]; unreviewed.Code != 200 || !ok || review != nil {
		t.Fatalf("unexpected unreviewed response: %d %s", unreviewed.Code, unreviewed.Body.String())
	}
	other := authRequest(router, "POST", "/incidents", validIncident, emp2)
	otherID := incidentJSON(t, other)["incident"].(map[string]any)["id"].(string)
	request("GET", "/incidents/"+otherID+"/ai-feedback/"+job.String(), "", analyst, 404)
	// A legacy review may retain its original mixed-case JSON spelling. Its
	// persisted decision is visible by UUID to an unassigned professional.
	var legacy pgtype.UUID
	err = reports.Migrator.QueryRow(ctx, `WITH stored AS (
	    INSERT INTO assessment_results(job_id,incident_id,assessment,source_kind)
	    SELECT id,incident_id,'{}','kev_llm' FROM assessment_jobs WHERE incident_id=$1 RETURNING job_id
	) INSERT INTO incident_actions(incident_id,action,reason,details)
	    SELECT $1,'ai_feedback_submitted','Insufficient evidence',
	        jsonb_build_object('job_id',upper(job_id::text),'decision','rejected','confirmed_category',null)
	    FROM stored RETURNING (details->>'job_id')::uuid`, otherID).Scan(&legacy)
	if err != nil {
		t.Fatal(err)
	}
	legacyRead := authRequest(router, "GET", "/incidents/"+otherID+"/ai-feedback/"+legacy.String(), "", analyst)
	legacyReview, ok := incidentJSON(t, legacyRead)["review"].(map[string]any)
	if legacyRead.Code != 200 || !ok || legacyReview["job_id"] != legacy.String() || legacyReview["decision"] != "rejected" ||
		legacyReview["category"] != nil || legacyReview["reason"] != "Insufficient evidence" {
		t.Fatalf("unexpected legacy review: %d %s", legacyRead.Code, legacyRead.Body.String())
	}
	feedback := fmt.Sprintf(`{"job_id":%q,"decision":"accepted","category":"phishing","reason":""}`, strings.ToUpper(job.String()))
	request("POST", base+"/ai-feedback", feedback, emp1, 403)
	request("POST", base+"/ai-feedback", feedback, analyst, 409)
	if _, err = reports.Migrator.Exec(ctx, `UPDATE assessment_results SET source_kind='kev_llm' WHERE job_id=$1`, job); err != nil {
		t.Fatal(err)
	}
	mismatch := fmt.Sprintf(`{"job_id":%q,"decision":"accepted","category":"malware","reason":""}`, job.String())
	request("POST", base+"/ai-feedback", mismatch, analyst, 400)
	request("POST", base+"/ai-feedback", feedback, analyst, 201)
	duplicate := fmt.Sprintf(`{"job_id":%q,"decision":"corrected","category":"malware","reason":"Duplicate must roll back"}`, job.String())
	request("POST", base+"/ai-feedback", duplicate, admin, 409)
	reviewed := authRequest(router, "GET", feedbackURL, "", admin)
	review, ok := incidentJSON(t, reviewed)["review"].(map[string]any)
	if reviewed.Code != 200 || !ok || review["job_id"] != job.String() || review["decision"] != "accepted" || review["category"] != "phishing" || review["reason"] != "" {
		t.Fatalf("unexpected persisted review: %d %s", reviewed.Code, reviewed.Body.String())
	}
	var savedJob string
	if err := reports.Runtime.QueryRow(ctx, `SELECT details->>'job_id' FROM incident_actions WHERE incident_id=$1 AND action='ai_feedback_submitted'`, id).Scan(&savedJob); err != nil || savedJob != job.String() {
		t.Fatalf("posted job ID not canonical: %q err=%v", savedJob, err)
	}
	var category string
	var reviews int
	err = reports.Runtime.QueryRow(ctx, `SELECT category,
        (SELECT count(*) FROM incident_actions WHERE incident_id=$1 AND action='ai_feedback_submitted')
        FROM incidents WHERE id=$1`, id).Scan(&category, &reviews)
	if err != nil || category != "phishing" || reviews != 1 {
		t.Fatalf("feedback category=%q reviews=%d err=%v", category, reviews, err)
	}
	request("PATCH", base+"/fields", `{"category":"phishing","severity":"high"}`, analyst, 200)
	disclosure := base + "/disclosure/" + job.String()
	decision := `{"expected_revision":0,"outcome":"confirmed","personal_data_involved":"yes","weakness_found":true}`
	request("GET", disclosure, "", emp1, 403)
	request("POST", disclosure, decision, emp1, 403)
	request("GET", "/incidents/"+otherID+"/disclosure/"+job.String(), "", admin, 404)
	request("POST", disclosure, decision, analyst, 409)
	request("POST", base+"/transition", `{"status":"investigating"}`, analyst, 200)
	request("POST", disclosure, `{}`, analyst, 400)
	request("POST", disclosure, decision, analyst, 409) // legacy assessment
	const scoredAssessment = `{
		"schema_version":"1.0","is_fake":false,"disclaimer":"Advisory test data",
		"triage":{"model":"test","suggested_category":"phishing","potential_impact":2,
			"category_probabilities":{"phishing":0.9},"indicator_probabilities":{"credentials_entered":0.95},
			"needs_human_review":true},
		"brief":{"summary":"Synthetic report","reported_facts":[],"unknowns":[],"follow_up_questions":[],"suggested_steps":[]},
		"disclosure":` + validScoredDisclosure + `}`
	if _, err := reports.Migrator.Exec(ctx, `UPDATE assessment_results
		SET assessment=$2::jsonb #- '{disclosure,score}' WHERE job_id=$1`, job, scoredAssessment); err != nil {
		t.Fatal(err)
	}
	request("POST", disclosure, decision, analyst, 409) // labelled but missing the score
	if _, err := reports.Migrator.Exec(ctx, `UPDATE assessment_results SET assessment=$2 WHERE job_id=$1`, job, scoredAssessment); err != nil {
		t.Fatal(err)
	}
	// Clearing a confirmed category still allows a non-rejected suggestion
	// for prevention, without classifying the incident again.
	request("PATCH", base+"/fields", `{"category":null}`, analyst, 200)
	request("POST", disclosure, decision, analyst, 201)
	var suggestedOnly bool
	err = reports.Runtime.QueryRow(ctx, `SELECT i.category IS NULL AND d.category='phishing'
		FROM disclosure_decisions d JOIN assessment_results ar USING (job_id)
		JOIN incidents i ON i.id=ar.incident_id WHERE d.job_id=$1`, job).Scan(&suggestedOnly)
	if err != nil || !suggestedOnly {
		t.Fatalf("expected a suggestion only in the disclosure decision: %v", err)
	}
	request("PATCH", base+"/fields", `{"category":"phishing"}`, analyst, 200)
	request("POST", disclosure, decision, admin, 409)
	request("POST", disclosure, `{"expected_revision":1,"outcome":"not_confirmed","personal_data_involved":"no","weakness_found":false}`, admin, 201)
	saved := authRequest(router, "GET", disclosure, "", analyst)
	if saved.Code != 200 || !strings.Contains(saved.Body.String(), `"measure_ids":["M10","M11","M12","M13","M14","M15"]`) ||
		!strings.Contains(saved.Body.String(), `"measure_ids":["M13"]`) {
		t.Fatalf("missing disclosure revisions: %s", saved.Body.String())
	}
	if _, err := reports.Runtime.Exec(ctx, "DELETE FROM disclosure_decisions"); !isPGCode(err, "42501") {
		t.Fatalf("runtime can delete decisions: %v", err)
	}

	// The reopened incident has no category and the legacy mixed-case job
	// review rejected the suggestion. Do not prescribe phishing prevention.
	otherBase := "/incidents/" + otherID
	request("POST", otherBase+"/claim", "{}", analyst, 200)
	request("POST", otherBase+"/transition", `{"status":"false_positive","reason":"Initially benign"}`, analyst, 200)
	request("POST", otherBase+"/transition", `{"status":"investigating","reason":"New evidence"}`, admin, 200)
	if _, err := reports.Migrator.Exec(ctx, `WITH completed AS (
		UPDATE assessment_jobs SET status='completed', finished_at=now() WHERE id=$1 RETURNING id
	) UPDATE assessment_results SET assessment=$2 FROM completed WHERE job_id=completed.id`, legacy, scoredAssessment); err != nil {
		t.Fatal(err)
	}
	otherDisclosure := otherBase + "/disclosure/" + legacy.String()
	fallback := authRequest(router, "POST", otherDisclosure, decision, analyst)
	if fallback.Code != 201 || !strings.Contains(fallback.Body.String(), `"measure_ids":["M10","M11","M12","M13"]`) {
		t.Fatalf("unexpected advice after rejection: %d %s", fallback.Code, fallback.Body)
	}
	request("PATCH", otherBase+"/fields", `{"category":"malware"}`, analyst, 200)
	confirmed := authRequest(router, "POST", otherDisclosure, strings.Replace(decision, `"expected_revision":0`, `"expected_revision":1`, 1), analyst)
	if confirmed.Code != 201 || !strings.Contains(confirmed.Body.String(), `"M17"`) {
		t.Fatalf("missing confirmed prevention after rejection: %d %s", confirmed.Code, confirmed.Body)
	}
	otherHistory := incidentJSON(t, authRequest(router, "GET", otherDisclosure, "", analyst))["decisions"].([]any)
	if len(otherHistory) != 2 || otherHistory[0].(map[string]any)["category"] != "malware" || otherHistory[1].(map[string]any)["category"] != "other" {
		t.Fatalf("unexpected category history: %v", otherHistory)
	}

	request("POST", base+"/comments", `{"text":"Internal evidence","visibility":"internal"}`, analyst, 201)
	request("GET", base+"/comments", "", emp1, 200)
	employeeComments := authRequest(router, "GET", base+"/comments", "", emp1)
	if len(incidentJSON(t, employeeComments)["comments"].([]any)) != 0 {
		t.Fatal("employee saw internal comments")
	}
	request("POST", base+"/comments", `{"text":"Can you share the email headers?","visibility":"public"}`, analyst, 201)
	request("POST", base+"/transition", `{"status":"awaiting_reporter"}`, analyst, 200)
	request("POST", base+"/comments", `{"text":"Here are the headers","visibility":"public"}`, emp1, 201)
	check := authRequest(router, "GET", base, "", analyst)
	if incidentJSON(t, check)["incident"].(map[string]any)["status"] != "investigating" {
		t.Fatal("reporter public reply did not resume investigation")
	}
	request("PATCH", base+"/fields", `{"resolution_note":"User was informed and sender blocked."}`, analyst, 200)
	request("POST", base+"/transition", `{"status":"resolved"}`, analyst, 200)
	request("POST", base+"/transition", `{"status":"closed"}`, emp2, 404)
	request("POST", base+"/transition", `{"status":"closed"}`, emp1, 200)
	request("GET", feedbackURL, "", analyst, 200)
	request("POST", base+"/transition", `{"status":"investigating","reason":"Reopen for further review"}`, admin, 200)
	request("GET", base+"/history", "", analyst, 200)
	request("GET", base+"/history", "", emp1, 403)
	request("GET", "/notifications", "", emp1, 200)
	request("GET", "/admin/users", "", emp1, 403)
	request("GET", "/admin/users", "", admin, 200)
	request("POST", "/admin/users", `{"username":"new_employee","password":"a-long-test-password","role":"employee"}`, admin, 201)
	request("POST", base+"/archive", `{"reason":"Test archived review visibility"}`, admin, 200)
	request("GET", feedbackURL, "", admin, 404)
	request("GET", disclosure, "", analyst, 404)
	request("GET", disclosure, "", emp1, 403)
	request("POST", disclosure, decision, admin, 404)
	archived := authRequest(router, "GET", disclosure, "", admin)
	if archived.Code != 200 || archived.Body.String() != saved.Body.String() {
		t.Fatalf("archived disclosure history changed: %d %s", archived.Code, archived.Body)
	}
	history := incidentJSON(t, authRequest(router, "GET", base+"/history", "", admin))["history"].([]any)
	var links int
	for _, entry := range history {
		event := entry.(map[string]any)
		if event["action"] != "disclosure_decision_recorded" {
			continue
		}
		links++
		details := event["details"].(map[string]any)
		if len(details) != 2 || details["job_id"] != job.String() || details["revision"] != float64(links) {
			t.Fatalf("unexpected disclosure audit link: %v", event)
		}
	}
	if links != 2 {
		t.Fatalf("expected two disclosure audit links, got %d", links)
	}
	if _, err = reports.Runtime.Exec(ctx, `UPDATE incidents SET title='not allowed' WHERE id=$1`, id); err == nil {
		t.Fatal("runtime role changed immutable original title")
	}
}
