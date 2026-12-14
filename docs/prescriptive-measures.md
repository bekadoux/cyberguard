# CyberGuard — Prescriptive measures for suspected data disclosure

Author: Vitalina (domain expert) · Related: [Disclosure triage plan](disclosure-triage-plan.md), [Response playbooks](playbooks.md), [Domain specification](domain-specification.md)

This document completes section 4 of the [disclosure triage plan](disclosure-triage-plan.md).
It defines which preventive measures CyberGuard recommends after the disclosure
prediction, the rules that select them, and why. The rules are deterministic:
the same inputs always give the same recommendations. The LLM only explains the
selected measures for the specific incident; it does not choose them.

## Principles

- **Advice, not action.** Recommendations are stored next to the assessment.
  They never change incident status or severity and never trigger external
  actions. The analyst decides what is done.
- **Two stages.** Stage 1 runs right after the prediction, before the analyst
  confirms the threat, because containment should start as early as possible
  (NIST SP 800-61) and the GDPR 72-hour deadline does not wait for the end of the
  investigation. Stage 2 runs after the analyst records whether the disclosure
  was confirmed.
- **Proportionality.** The higher the risk, the more cost and disruption we
  accept and the less time we wait.
- **Unknown is not low.** Missing information never lowers the risk level, the
  same rule as for severity in the domain specification.

## Inputs

All inputs are available when the assessment worker finishes. No new questions
are asked of the employee.

| Input | Source | Values |
| --- | --- | --- |
| Disclosure score `s` | disclosure model | probability of `Yes` (likely disclosure), 0–1 |
| Disclosure label | disclosure model | `likely` (`s ≥ t`), `possible` (`s < t`), or `not_scored` with a reason |
| Potential impact | Kev | 0–3, or missing |
| Suggested category | Kev | one of the 8 categories, or none |
| Signals | Kev | `clicked_link`, `credentials_entered`, `files_encrypted`, `unauthorized_access` |
| Disclosure outcome (stage 2 only) | analyst | `confirmed`, `not_confirmed`, `unclear` |
| Personal data involved (stage 2 only) | analyst | yes / no / unknown |

`t` is the decision threshold chosen by the AI expert on validation data.
`t_high` is a second threshold for very likely disclosures (default 0.90, to be
replaced by the validated value).

## Decision factors

The rules use four factors. The assignment requires at least two.

| Factor | How it is measured | Role in the rules |
| --- | --- | --- |
| **Risk** | risk level R0–R3 from the disclosure score and signals | how likely it is that data has left the organisation |
| **Impact** | Kev potential impact 0–3 | how bad it would be |
| **Time** | response target, time to apply a measure, GDPR 72 h | how fast we must act; fast, cheap measures come first |
| **Cost** | Low / Medium / High per measure (below) | which measures are proportionate for the priority |

Risk and impact together give the **priority** (P1–P4). The priority sets the
response time and the highest cost that is recommended.

## Measure catalog

Four types of measures, following NIST SP 800-61: contain the exposure,
investigate it, notify and escalate, prevent recurrence.

Cost scale: **Low** = minutes of one person's work, no business disruption;
**Medium** = hours of work, or a user or system is temporarily unavailable;
**High** = external spending or company-wide effort. Costs are expert
estimates on a relative scale, not values from the dataset.

| ID | Measure | Type | Stage | Cost | Time to apply | Risk it reduces |
| --- | --- | --- | --- | --- | --- | --- |
| M01 | Reset passwords and end all sessions of the affected account | Containment | 1 | Low | minutes | attacker keeps using stolen credentials |
| M02 | Revoke shared links, remove published data, ask the recipient to delete it | Containment | 1 | Low | minutes–hours | data keeps spreading |
| M03 | Disconnect the affected device from the network (do not switch it off) | Containment | 1 | Medium | minutes | malware sends out more data or spreads |
| M04 | Remotely lock or wipe the lost device | Containment | 1 | Low | minutes | someone reads data from the device |
| M05 | Block the sender and the link domain | Containment | 1 | Low | minutes | more employees fall for the same message |
| M06 | Preserve evidence: logs, emails, file names, timestamps | Investigation | 1 | Low | minutes | evidence for scope and root cause is lost |
| M07 | Determine scope: what data, how much, who received it, personal data or not; record when the suspicion arose | Investigation | 1 | Low | hours | wrong or late decisions about notification |
| M08 | Notify the admin / security manager | Notification | 1 | Low | minutes | a serious case stays with one analyst |
| M09 | Engage the external security provider (forensics) | Escalation | 1 | High | hours | internal team cannot contain or investigate in time |
| M10 | Notify the supervisory authority within 72 h (GDPR Art. 33); information may be supplied in phases | Notification | 2 | Low | hours | legal penalty, loss of trust |
| M11 | Inform affected people when the risk to them is high (GDPR Art. 34) | Notification | 2 | Medium | hours–days | affected people cannot protect themselves |
| M12 | Inform company management | Notification | 2 | Low | hours | business decisions made without knowing the incident |
| M13 | Root-cause analysis and lessons learned | Prevention | 2 | Medium | days | the same weakness is exploited again |
| M14 | Targeted security awareness training for the affected team | Prevention | 2 | Medium | days–weeks | repeated human error or phishing success |
| M15 | Enforce multi-factor authentication for the affected accounts or group | Prevention | 2 | Medium | days | stolen passwords alone give access |
| M16 | Tighten sharing rules or add a data loss prevention rule | Prevention | 2 | Medium | days | data sent or shared to the wrong place again |
| M17 | Patch and harden the affected system; review access rights; check backups | Prevention | 2 | Medium | days | the same technical weakness is exploited |
| M18 | Enforce full-disk encryption and device management | Prevention | 2 | High | weeks | a lost device exposes readable data |

## Stage 1 — immediate measures (after the prediction)

### Step 1. Risk level

| Condition | Risk level |
| --- | --- |
| `not_scored` | **R0** — no module recommendations; normal triage and the category playbook apply |
| label `possible` (`s < t`) | **R1** moderate |
| label `likely`, `t ≤ s < t_high` | **R2** high |
| label `likely`, `s ≥ t_high` | **R3** very high |

**Signal escalation:** if Kev reports `files_encrypted` or `unauthorized_access`,
raise the level by one (maximum R3). Rationale: these are direct evidence of
attacker access, stronger than the text similarity the model scores.

### Step 2. Priority

Missing potential impact is treated as 2 (unknown is not low).

| Risk \ Impact | 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- |
| **R3** | P2 | P1 | P1 | P1 |
| **R2** | P3 | P2 | P2 | P1 |
| **R1** | P4 | P3 | P3 | P2 |

| Priority | Response target | Highest recommended cost | Rationale |
| --- | --- | --- | --- |
| **P1** | within 1 hour | High | data has very likely left; any delay increases damage and shortens the 72 h window |
| **P2** | within 4 hours (same working day) | Medium | likely disclosure; disruption of one user or system is justified |
| **P3** | within 1 working day | Low | possible disclosure; investigate first, avoid disrupting work |
| **P4** | queue order | Low | possible disclosure with no expected impact |

The response targets follow the severity guidance in the domain
specification. They are guidance, not an enforced SLA.

### Step 3. Select measures

Rules are applied in this order; a measure is listed once. A measure whose cost
is above the priority's ceiling is not recommended.

1. **Every scored incident (R1–R3):** M06 preserve evidence, M07 determine scope.
   *Why:* both are cheap and every later decision depends on them.
2. **Containment by category and signals:**

   | Condition | Measure |
   | --- | --- |
   | `credentials_entered`, or category `account_compromise` | M01 |
   | category `phishing` or `clicked_link` | M05 |
   | category `data_exposure` | M02 |
   | category `lost_device` | M04 |
   | category `malware` or `files_encrypted` | M03 (P1–P2 only, Medium cost) |

   *Why:* each measure stops the specific way data can keep leaving. If Kev
   suggests no category, only the signal rules apply.
3. **P1 or P2:** M08 notify the admin / security manager. *Why:* a likely leak
   needs a decision-maker and may lead to legal notification.
4. **P1 and (`files_encrypted` or impact 3):** M09 external provider. *Why:* the
   most expensive measure, justified only when active compromise and the
   highest impact meet.

## Stage 2 — measures after the analyst's outcome

The analyst records the disclosure outcome during investigation. The rules then
add the follow-up measures.

| Outcome | Measures | Rationale |
| --- | --- | --- |
| **Confirmed**, personal data involved | M10; M11 if impact ≥ 2; M12; M13; prevention by category | legal duty under GDPR; people at high risk must be told; management must know |
| **Confirmed**, no personal data | M12 if priority P1–P2; M13; prevention by category | no GDPR duty, but the weakness must be fixed |
| **Not confirmed** | M13 (short version); prevention by category only if a real weakness was found | no leak, but the report still showed a gap |
| **Unclear** and personal data possibly involved | M10 with the information available, completed later; M13 | GDPR allows notification in phases; waiting past 72 h is worse than an incomplete first notice |

**Prevention by category** (the confirmed category, or Kev's suggestion if not
yet confirmed and the assessment was not rejected; otherwise `other`):

| Category | Prevention |
| --- | --- |
| `phishing` | M14; plus M15 if credentials were entered |
| `account_compromise` | M15 |
| `data_exposure` | M16, M14 |
| `malware` | M17 |
| `lost_device` | M18 |
| `policy_violation` | M14, M17 (access review) |
| `service_disruption`, `other` | M13 only |

The cost ceiling does not apply to stage 2. Prevention measures are
planned work, not an emergency response, so the analyst and manager decide
when to schedule them.

## Worked examples

| # | Report (short) | Model and Kev output | Risk → priority | Stage 1 recommendations |
| --- | --- | --- | --- | --- |
| 1 | Employee entered a password on a fake bank page | `likely`, s = 0.93; phishing; `credentials_entered`; impact 2 | R3 → P1 | M06, M07, M01, M05, M08 |
| 2 | Spreadsheet with customer data sent to the wrong address | `likely`, s = 0.71; data_exposure; impact 1 | R2 → P2 | M06, M07, M02, M08 |
| 3 | Laptop left on the train, unsure if encrypted | `possible`, s = 0.42; lost_device; impact missing → 2 | R1 → P3 | M06, M07, M04 |
| 4 | Files have a `.locked` extension, ransom note | `likely`, s = 0.88; malware; `files_encrypted`; impact 3 | R2 + signal = R3 → P1 | M06, M07, M03, M08, M09 |
| 5 | Website is slow | `not_scored` (outside disclosure scope) | R0 | none; normal triage |

Example 1, stage 2: the analyst confirms that customer login data was exposed →
M10, M11, M12, M13, M14, M15.

These examples also serve as the expected results for the rule tests.

## Role of the LLM

After the rules select the measures, the LLM receives the report text, the
model and Kev outputs, and the selected measures with their rationale. It
writes a short explanation for the analyst:

- why these measures fit this particular report;
- what to check to find the root cause;
- what would prevent a recurrence.

It must not add, remove or reorder measures. The worker checks that the
response mentions only the selected measure IDs; otherwise the explanation is
dropped and only the rule-based list is shown. This follows the same principle
as the playbooks: the steps come from the repository, not from the model.

## Output format

A proposal for the versioned disclosure section of the assessment
(see section 5 of the plan). The integration team may adjust the names.

```json
{
  "rules_version": "1.0",
  "stage": 1,
  "risk_level": "R3",
  "priority": "P1",
  "response_target": "within 1 hour",
  "cost_ceiling": "high",
  "measures": [
    {"id": "M01", "type": "containment", "title": "Reset passwords and end all sessions", "cost": "low", "time": "minutes",
     "reason": "credentials_entered signal"},
    {"id": "M05", "type": "containment", "title": "Block the sender and the link domain", "cost": "low", "time": "minutes",
     "reason": "category phishing"}
  ],
  "explanation": "LLM text, or null"
}
```

For `not_scored`, `measures` is empty and `reason` says why. Stage 2 is saved as
a new entry with `"stage": 2`; stage 1 is kept unchanged for the audit trail.

## Limitations

- Costs and time values are qualitative expert estimates. A real company would
  calibrate them with its own figures.
- The thresholds `t` and `t_high` depend on the validated model and must be
  updated when it changes.
- GDPR duties depend on the facts and on legal review; the rules only remind the
  analyst of the deadline and never send a notification.
