package httpapi

import (
	"encoding/json/v2"
	"unicode/utf8"

	"github.com/bekadoux/cyberguard/backend/go/internal/incidents"
)

// Match the scored branch of Disclosure in api/ai-assessment.openapi.yaml.
// Pointers distinguish required false/zero values from missing or null fields.
type scoredDisclosure struct {
	SchemaVersion      string              `json:"schema_version"`
	Stage              int                 `json:"stage"`
	Label              string              `json:"label"`
	ModelVersion       string              `json:"model_version"`
	Score              *float64            `json:"score"`
	CredentialsEntered *bool               `json:"credentials_entered"`
	RiskLevel          string              `json:"risk_level"`
	Priority           string              `json:"priority"`
	RulesVersion       string              `json:"rules_version"`
	CostCeiling        string              `json:"cost_ceiling"`
	ResponseTarget     string              `json:"response_target"`
	Measures           []disclosureMeasure `json:"measures"`
	Explanation        string              `json:"explanation"`
}

type disclosureMeasure struct {
	ID     string `json:"id"`
	Type   string `json:"type"`
	Title  string `json:"title"`
	Cost   string `json:"cost"`
	Time   string `json:"time"`
	Reason string `json:"reason"`
}

func disclosureCost(s string) bool {
	return s == "low" || s == "medium" || s == "high"
}

func (d scoredDisclosure) valid() bool {
	if d.SchemaVersion != "1.0" || d.Stage != 1 || d.RulesVersion != "1.0" ||
		(d.Label != "likely" && d.Label != "possible") ||
		d.Score == nil || *d.Score < 0 || *d.Score > 1 || d.CredentialsEntered == nil ||
		(d.RiskLevel != "R1" && d.RiskLevel != "R2" && d.RiskLevel != "R3") ||
		(d.Priority != "P1" && d.Priority != "P2" && d.Priority != "P3" && d.Priority != "P4") ||
		!disclosureCost(d.CostCeiling) || !validHandoffText(d.ModelVersion, 100, true) ||
		!validHandoffText(d.ResponseTarget, 100, true) || utf8.RuneCountInString(d.Explanation) > 2000 ||
		len(d.Measures) == 0 || len(d.Measures) > 9 {
		return false
	}
	for _, m := range d.Measures {
		if len(m.ID) != 3 || m.ID[:2] != "M0" || m.ID[2] < '1' || m.ID[2] > '9' ||
			!disclosureCost(m.Cost) || !validHandoffText(m.Title, 500, true) ||
			!validHandoffText(m.Time, 100, true) || !validHandoffText(m.Reason, 500, true) {
			return false
		}
		switch m.Type {
		case "containment", "investigation", "notification", "escalation":
		default:
			return false
		}
	}
	return true
}

type disclosureRules struct {
	category    string
	priority    string
	impact      float64
	credentials bool
}

func disclosureRuleInputs(raw []byte, confirmed *string) (disclosureRules, bool) {
	var stored struct {
		Disclosure scoredDisclosure `json:"disclosure"`
		Impact     *float64         `json:"potential_impact"`
		Suggested  *string          `json:"suggested_category"`
	}
	if err := json.Unmarshal(raw, &stored, json.RejectUnknownMembers(true)); err != nil || !stored.Disclosure.valid() {
		return disclosureRules{}, false
	}
	// Unknown impact is treated as 2. A missing category adds no
	// category-specific prevention; neither fallback edits the incident.
	rules := disclosureRules{
		category: "other", impact: 2, priority: stored.Disclosure.Priority,
		credentials: *stored.Disclosure.CredentialsEntered,
	}
	if stored.Impact != nil {
		if *stored.Impact < 0 || *stored.Impact > 3 {
			return disclosureRules{}, false
		}
		rules.impact = *stored.Impact
	}
	if confirmed != nil {
		rules.category = *confirmed
	} else if stored.Suggested != nil {
		if !incidents.ValidCategory(*stored.Suggested) {
			return disclosureRules{}, false
		}
		rules.category = *stored.Suggested
	}
	return rules, true
}
