package demoseed

import (
	"math/rand/v2"
	"slices"
)

const (
	ReporterCount = 3
	BatchLimit    = 10
)

type Scenario struct {
	ID          string
	Title       string
	Description string
	System      string
}

// Compiled into the Go image. These are synthetic reports, not expected AI
// labels or staff decisions. IDs are stable even if the report text changes;
// never recycle an ID. Keep titles recognizable in mixed incident lists.
var scenarios = [...]Scenario{
	{"password-verification", "[Demo] Unexpected password verification email", "A message claiming to be from IT asked me to verify my password through a link. I did not click it.", "Corporate email"},
	{"email-link-login", "[Demo] Entered login after following an email link", "I entered my work password and one-time code on a page linked from a payroll email. A minute later I received a sign-in alert from another country.", "Web browser"},
	{"renamed-files-ransom", "[Demo] Files renamed and ransom note appeared", "The documents in my team folder all end in .locked now, and there is a note asking for payment.", "Team file share"},
	{"mailbox-sent-messages", "[Demo] Messages sent from my mailbox", "Two colleagues received messages from my address this afternoon that I did not send.", "Corporate email"},
	{"wrong-spreadsheet-recipient", "[Demo] Spreadsheet went to the wrong recipient", "Autocomplete picked a former supplier instead of my colleague. They replied asking why I sent them a file with customer names, phone numbers and balances.", "Corporate email"},
	{"laptop-on-train", "[Demo] Laptop left on the train", "I left my work laptop on the train. I had saved a customer export locally for a meeting and I don't know if the drive is encrypted.", "Company laptop"},
	{"unapproved-remote-support", "[Demo] Unapproved remote support software", "I found a remote support application on a shared workstation. Our IT team says it did not install it.", "Shared workstation"},
	{"portal-timeout", "[Demo] Shift portal outage", "Nobody on our shift can open the scheduling portal. It has returned a gateway timeout for an hour and we cannot check our assignments.", "Shift portal"},
	{"display-zoom", "[Demo] Text looks too small", "I changed my browser zoom and now the text looks too small. How can I reset it?", "Web browser"},
	{"public-payroll-link", "[Demo] Payroll folder opens without signing in", "I tested the link from our team chat in a private window. I could read payslips and bank details without signing in. The folder says anyone with the link can view it.", "Cloud storage"},
	{"sk-shared-export", "[Demo] Export klientov v zdieľanom priečinku", "Do priečinka projektu som uložila zoznam klientov s adresami. Až potom som si všimla, že medzi členmi sú aj externisti. Neviem, či súbor otvorili.", "Projektový disk"},
	{"sk-misdirected-mail", "[Demo] Mzdový dokument u iného príjemcu", "Namiesto kolegovi som poslal výplatnú pásku dodávateľovi. Odpísal mi, že v prílohe vidí meno aj mzdu nášho zamestnanca.", "Firemný e-mail"},
	{"sk-courier-sms", "[Demo] Nezvyčajná SMS od kuriéra", "Prišla mi SMS s výzvou zaplatiť malý poplatok za doručenie cez odkaz. Odkaz som neotvoril.", "Služobný telefón"},
	{"sk-lost-phone", "[Demo] Stratený služobný telefón", "Po odchode z kancelárie som si všimla, že nemám služobný telefón. Na recepcii ho nenašli.", "Služobný telefón"},
	{"sk-unrecognized-login", "[Demo] Neznáme prihlásenie do účtu", "Dostal som upozornenie na prihlásenie do pracovného účtu v čase, keď som nebol pri počítači.", "Pracovný účet"},
}

func AvailableScenarios(used []string) []Scenario {
	available := make([]Scenario, 0, len(scenarios))
	for _, scenario := range scenarios {
		if !slices.Contains(used, scenario.ID) {
			available = append(available, scenario)
		}
	}
	return available
}

// SampleIncidents shuffles the caller's unused scenarios and selects up to BatchLimit.
func SampleIncidents(available []Scenario) []Scenario {
	rand.Shuffle(len(available), func(i, j int) { available[i], available[j] = available[j], available[i] })
	return available[:min(len(available), BatchLimit)]
}
