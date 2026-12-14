package httpapi

import (
	"context"
	"encoding/json"
	"net/http"
	"time"

	db "github.com/bekadoux/cyberguard/backend/go/internal/db/incidents"
	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5/pgtype"
)

type disclosureInput struct {
	ExpectedRevision *int32 `json:"expected_revision"`
	Outcome          string `json:"outcome"`
	Personal         string `json:"personal_data_involved"`
	Weakness         *bool  `json:"weakness_found"`
}

func (d disclosureInput) valid() bool {
	return d.ExpectedRevision != nil && *d.ExpectedRevision >= 0 && d.Weakness != nil &&
		(d.Outcome == "confirmed" || d.Outcome == "not_confirmed" || d.Outcome == "unclear") &&
		(d.Personal == "yes" || d.Personal == "no" || d.Personal == "unknown")
}

func (a *HandoffAPI) disclosurePath(w http.ResponseWriter, r *http.Request) (pgtype.UUID, pgtype.UUID, bool) {
	if !professional(a.user(r)) {
		writeError(w, 403, "forbidden", "Professional role required.")
		return pgtype.UUID{}, pgtype.UUID{}, false
	}
	if r.URL.RawQuery != "" {
		writeError(w, 400, "invalid_request", "Unexpected query parameters.")
		return pgtype.UUID{}, pgtype.UUID{}, false
	}
	id, ok := incidentPath(w, r)
	if !ok {
		return id, pgtype.UUID{}, false
	}
	job, ok := uuidForPath(w, chi.URLParam(r, "job_id"))
	return id, job, ok
}

func (a *HandoffAPI) disclosureHistory(w http.ResponseWriter, r *http.Request) {
	id, job, ok := a.disclosurePath(w, r)
	if !ok {
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	history, err := db.New(a.incidentDB).DisclosureHistory(ctx, db.DisclosureHistoryParams{
		IncidentID: id, JobID: job, IncludeArchived: a.user(r).Role == "admin",
	})
	if err != nil {
		handoffStorageError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"decisions": json.RawMessage(history)})
}

func (a *HandoffAPI) recordDisclosure(w http.ResponseWriter, r *http.Request) {
	id, job, ok := a.disclosurePath(w, r)
	if !ok {
		return
	}
	var input disclosureInput
	if !decodeStrictHandoffJSON(w, r, &input) {
		return
	}
	if !input.valid() {
		writeError(w, 400, "invalid_request", "Invalid disclosure decision.")
		return
	}
	u := a.user(r)
	actor, _ := actorUUID(u)
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	tx, err := a.incidentDB.Begin(ctx)
	if err != nil {
		handoffStorageError(w, err)
		return
	}
	defer tx.Rollback(ctx)
	current, err := lockIncident(ctx, tx, id)
	if err != nil {
		handoffStorageError(w, err)
		return
	}
	if u.Role != "admin" && current.assigned != actor {
		writeError(w, 403, "forbidden", "Assigned analyst required.")
		return
	}
	if current.status != "investigating" {
		writeError(w, 409, "conflict", "An active investigation is required.")
		return
	}
	queries := db.New(tx)
	result, err := queries.DisclosureContext(ctx, db.DisclosureContextParams{JobID: job, IncidentID: id})
	if err != nil {
		handoffStorageError(w, err)
		return
	}
	rules, valid := disclosureRuleInputs(result.Inputs, current.category)
	if !result.Eligible || !valid || result.Revision != *input.ExpectedRevision {
		writeError(w, 409, "conflict", "A scored assessment and the latest decision revision are required.")
		return
	}
	advice, err := json.Marshal(map[string]any{"stage": 2, "rules_version": "1.0",
		"measure_ids": followUpMeasures(input, rules.category, rules.priority, rules.impact, rules.credentials)})
	if err != nil {
		handoffStorageError(w, err)
		return
	}
	revision := result.Revision + 1
	err = queries.AppendDisclosureDecision(ctx, db.AppendDisclosureDecisionParams{
		JobID: job, Revision: revision, AnalystID: actor, Outcome: input.Outcome,
		PersonalDataInvolved: input.Personal, WeaknessFound: *input.Weakness,
		Category: rules.category, Recommendations: advice,
	})
	if err != nil {
		handoffStorageError(w, err)
		return
	}
	if commitOrError(w, tx, ctx) {
		writeJSON(w, 201, map[string]any{"revision": revision, "recommendations": json.RawMessage(advice)})
	}
}

// Stage 2 of docs/prescriptive-measures.md. Unknown personal data warrants
// a precautionary review of M10, not a finding or an automatic notification.
func followUpMeasures(d disclosureInput, category, priority string, impact float64, credentials bool) []string {
	var ids []string
	if d.Outcome != "not_confirmed" && d.Personal != "no" {
		ids = append(ids, "M10")
	}
	if d.Outcome == "confirmed" {
		if d.Personal == "yes" && impact >= 2 {
			ids = append(ids, "M11")
		}
		if d.Personal != "no" || priority == "P1" || priority == "P2" {
			ids = append(ids, "M12")
		}
	}
	ids = append(ids, "M13")
	if d.Outcome == "unclear" || (d.Outcome == "not_confirmed" && !*d.Weakness) {
		return ids
	}
	switch category {
	case "phishing":
		ids = append(ids, "M14")
		if credentials {
			ids = append(ids, "M15")
		}
	case "account_compromise":
		ids = append(ids, "M15")
	case "data_exposure":
		ids = append(ids, "M16", "M14")
	case "malware":
		ids = append(ids, "M17")
	case "lost_device":
		ids = append(ids, "M18")
	case "policy_violation":
		ids = append(ids, "M14", "M17")
	}
	return ids
}
