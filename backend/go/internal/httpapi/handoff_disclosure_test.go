package httpapi

import (
	"strings"
	"testing"
)

func TestDisclosureFollowUp(t *testing.T) {
	for _, tt := range []struct {
		outcome, personal, category, priority string
		impact                                float64
		weakness, credentials                 bool
		want                                  string
	}{
		{"confirmed", "yes", "phishing", "P1", 2, true, true, "M10 M11 M12 M13 M14 M15"},
		{"confirmed", "yes", "data_exposure", "P2", 1, true, false, "M10 M12 M13 M16 M14"},
		{"confirmed", "no", "lost_device", "P3", 2, false, false, "M13 M18"},
		{"confirmed", "no", "malware", "P2", 2, false, false, "M12 M13 M17"},
		{"unclear", "unknown", "malware", "P1", 3, true, false, "M10 M13"},
		{"unclear", "no", "other", "P3", 1, false, false, "M13"},
		{"not_confirmed", "yes", "policy_violation", "P2", 2, true, false, "M13 M14 M17"},
		{"not_confirmed", "yes", "phishing", "P1", 3, false, true, "M13"},
	} {
		input := disclosureInput{Outcome: tt.outcome, Personal: tt.personal, Weakness: &tt.weakness}
		got := followUpMeasures(input, tt.category, tt.priority, tt.impact, tt.credentials)
		if strings.Join(got, " ") != tt.want {
			t.Errorf("%+v: got %v", tt, got)
		}
	}
}
