package httpapi

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
)

const validScoredDisclosure = `{
	"schema_version":"1.0", "stage":1, "label":"likely", "model_version":"test-1",
	"score":0.93, "credentials_entered":true, "risk_level":"R3", "priority":"P1",
	"rules_version":"1.0", "cost_ceiling":"high", "response_target":"within 1 hour",
	"measures":[
		{"id":"M06","type":"investigation","title":"Preserve evidence","cost":"low","time":"minutes","reason":"Preserve logs"},
		{"id":"M07","type":"investigation","title":"Determine scope","cost":"low","time":"hours","reason":"Identify affected data"},
		{"id":"M01","type":"containment","title":"Reset passwords","cost":"low","time":"minutes","reason":"Credentials entered"},
		{"id":"M05","type":"containment","title":"Block sender","cost":"low","time":"minutes","reason":"Phishing"},
		{"id":"M08","type":"notification","title":"Notify manager","cost":"low","time":"minutes","reason":"High priority"}
	], "explanation":null
}`

func TestDisclosureTextContract(t *testing.T) {
	raw, err := os.ReadFile("../../../../api/testdata/disclosure-text.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Text  string `json:"text"`
		Valid bool   `json:"valid"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	var d scoredDisclosure
	if err := json.Unmarshal([]byte(validScoredDisclosure), &d); err != nil {
		t.Fatal(err)
	}
	m := &d.Measures[0]
	for _, field := range []*string{&d.ModelVersion, &d.ResponseTarget, &m.Title, &m.Time, &m.Reason} {
		original := *field
		for _, tc := range cases {
			*field = tc.Text
			if d.valid() != tc.Valid {
				t.Errorf("replacing %q with %q: expected valid=%v", original, tc.Text, tc.Valid)
			}
		}
		*field = original
	}
}

func TestDisclosureRuleInputs(t *testing.T) {
	const inputs = `{"disclosure":` + validScoredDisclosure + `,"potential_impact":null,"suggested_category":"phishing"}`
	confirmed := "malware"
	got, ok := disclosureRuleInputs([]byte(inputs), &confirmed)
	if !ok || got.category != confirmed || got.impact != 2 {
		t.Fatalf("confirmed category and missing impact: %+v, valid=%v", got, ok)
	}

	// Zero and false are real values, distinct from missing inputs.
	abstained := strings.NewReplacer(
		`"phishing"`, `null`, `"potential_impact":null`, `"potential_impact":0`,
		`"score":0.93`, `"score":0`, `"credentials_entered":true`, `"credentials_entered":false`,
		`"likely"`, `"possible"`,
	).Replace(inputs)
	got, ok = disclosureRuleInputs([]byte(abstained), nil)
	if !ok || got.category != "other" || got.impact != 0 || got.credentials {
		t.Fatalf("abstention and zero inputs: %+v, valid=%v", got, ok)
	}

	for _, invalid := range []struct{ field, replacement string }{
		{`"stage":1`, `"stage":2`},
		{`"score":0.93`, `"score":1.1`},
		{`"model_version":"test-1"`, `"model_version":null`},
		{`"credentials_entered":true,`, ``},
		{`"credentials_entered":true`, `"credentials_entered":"false"`},
		{`"priority":"P1"`, `"priority":"P0"`},
		{`"rules_version":"1.0"`, `"rules_version":"2.0"`},
		{`"id":"M06"`, `"id":"M10"`},
		{`"potential_impact":null`, `"potential_impact":"high"`},
		{`"potential_impact":null`, `"potential_impact":4`},
	} {
		raw := strings.Replace(inputs, invalid.field, invalid.replacement, 1)
		if _, ok := disclosureRuleInputs([]byte(raw), nil); ok {
			t.Errorf("accepted invalid replacement of %s with %s", invalid.field, invalid.replacement)
		}
	}
}

func TestExperimentalDisclosureCannotEnterScoredRules(t *testing.T) {
	const raw = `{"disclosure":{"schema_version":"1.0","stage":1,"label":"experimental","risk_level":"R0","measures":[],"research_only":true,"yes_score":0.95},"potential_impact":3,"suggested_category":"malware"}`
	if _, ok := disclosureRuleInputs([]byte(raw), nil); ok {
		t.Fatal("experimental prediction must not enable scored disclosure rules")
	}
}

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
