# CyberGuard — Prescriptive measures for suspected data disclosure

Author: Vitalina (domain expert) · Related: [Disclosure triage plan](disclosure-triage-plan.md), [Response playbooks](playbooks.md), [Domain specification](domain-specification.md)

This document completes section 4 of the [disclosure triage plan](disclosure-triage-plan.md).
It defines which preventive measures CyberGuard recommends after the disclosure
prediction, the rules that select them, and why. The rules are deterministic:
the same inputs always give the same recommendations and explanations.

**Version 1.1 (December 2026).** The demonstration classifier is now
ModernBERT-large with the Regularized Deep+ head. Its output is a historical
class (`Yes` or `Potentially`) and a score compared with a validation threshold;
the score is **not a calibrated probability** of disclosure. Section
[Risk level in the ModernBERT demo](#risk-level-in-the-modernbert-demo) defines
how the rules use this output. These demo rules must be agreed with the AI
expert before they are enabled in the worker.

## Principles

- **Advice, not action.** Recommendations are stored next to the assessment.
  They never change incident status or severity and never trigger external
  actions. The analyst decides what is done.
- **Two stages.** Stage 1 runs right after the prediction, before the analyst
  confirms the threat, because containment should start as early as possible
  (NIST SP 800-61 Rev. 3) and the GDPR 72-hour deadline does not wait for the end of the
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
| Disclosure score `s` | ModernBERT classifier | score of class `Yes`, 0–1; used only for comparison with `t`, not as a probability |
| Disclosure class | ModernBERT classifier | `Yes` (`s ≥ t`), `Potentially` (`s < t`), or `not_scored` with a reason |
| Potential impact | Kev | 0–3, or missing |
| Suggested category | Kev | one of the 8 categories, or none |
| Signals | Kev | `clicked_link`, `credentials_entered`, `files_encrypted`, `unauthorized_access` |
| Disclosure outcome (stage 2 only) | analyst | `confirmed`, `not_confirmed`, `unclear` |
| Personal data involved (stage 2 only) | analyst | yes / no / unknown |

`t` is the classification threshold chosen by the AI expert on validation data
(ModernBERT demo: **t = 0.70**, the value that maximises validation F1*).
A second, higher threshold `h` for "very likely" disclosures is **not defined**
for ModernBERT: no validated evidence supports it, so the demo rules do not use
one.

## Risk level in the ModernBERT demo

`Potentially` in VCDB means a possible but unconfirmed disclosure; it is not a
false alarm. Both classes therefore mean "possible data disclosure", and the
class only tells how strongly the description resembles confirmed cases.

| Model output | Risk level | Rationale |
| --- | --- | --- |
| `not_scored` (any reason below) | **R0** — not assigned | no model evidence; R0 means "unknown", not "no risk" |
| class `Potentially` (`s < 0.70`) | **R1** moderate | possible disclosure: investigate first, cheap measures only |
| class `Yes` (`s ≥ 0.70`) | **R2** high | resembles confirmed disclosures: contain the same day, inform the manager |
| class `Yes` or `Potentially` + Kev signal `files_encrypted` or `unauthorized_access` | one level higher (maximum R3) | direct evidence of attacker access, independent of the text classifier |

**Why no R3 from the score alone.** The score is not calibrated, and on the
historical test the precision for the rare class is only about 15 %. A
"very likely" level would claim a certainty the model has not shown. R3 is
reached only when the model and an independent Kev signal agree.

**Why the class is still useful.** The threshold was chosen on validation data,
not on the test, so the split into `Yes` and `Potentially` is the one decision
the model was tuned for. Using only this split, and not the raw score, keeps the
rules within what the model has been evaluated on.

### When the model cannot classify

Every case below gives `not_scored` with the reason stored in the assessment.
There is no silent fallback to another model.

| Case | Reason stored | What the analyst sees |
| --- | --- | --- |
| Kev marks the report as not relevant | `not_relevant` | normal triage only |
| Kev finds no possible data disclosure | `out_of_scope` | normal triage only |
| Model service unavailable or timed out | `model_unavailable` | general guidance M06, M07 and the category playbook |
| Wrong model format, variant or seed, or artifact check failed | `model_mismatch` | general guidance M06, M07 and the category playbook |
| Score missing, outside 0–1 or not a number | `invalid_output` | general guidance M06, M07 and the category playbook |
| Text empty or too short after screening | `insufficient_text` | normal triage; the analyst may ask the employee for details |

General guidance is shown as text, not as scored measures. It never sets a
priority. The analyst's own triage continues unchanged.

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

Four types of measures: contain the exposure, investigate it, notify and
escalate, prevent recurrence. They follow the incident response functions of
NIST SP 800-61 Rev. 3, which organises incident response by the NIST
Cybersecurity Framework (CSF) 2.0:

| Type | CSF 2.0 category | Measures |
| --- | --- | --- |
| Containment | RS.MI Incident Mitigation | M01–M05 |
| Investigation | RS.AN Incident Analysis | M06, M07 |
| Notification and escalation | RS.CO Incident Response Reporting and Communication; RS.MA Incident Management | M08–M12 |
| Prevention | ID.IM Improvement; PR.AA, PR.AT, PR.DS, PR.PS (Protect) | M13–M18 |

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
| M10 | Assess the duty to notify the supervisory authority and, if required, notify it within 72 h of becoming aware (GDPR Art. 33); information may be supplied in phases | Notification | 2 | Low | hours | legal penalty, loss of trust |
| M11 | Assess whether the breach is likely to result in a high risk to people and, if so, inform them without undue delay (GDPR Art. 34) | Notification | 2 | Medium | hours–days | affected people cannot protect themselves |
| M12 | Inform company management | Notification | 2 | Low | hours | business decisions made without knowing the incident |
| M13 | Root-cause analysis and lessons learned | Prevention | 2 | Medium | days | the same weakness is exploited again |
| M14 | Targeted security awareness training for the affected team | Prevention | 2 | Medium | days–weeks | repeated human error or phishing success |
| M15 | Enforce multi-factor authentication for the affected accounts or group | Prevention | 2 | Medium | days | stolen passwords alone give access |
| M16 | Tighten sharing rules or add a data loss prevention rule | Prevention | 2 | Medium | days | data sent or shared to the wrong place again |
| M17 | Patch and harden the affected system; review access rights; check backups | Prevention | 2 | Medium | days | the same technical weakness is exploited |
| M18 | Enforce full-disk encryption and device management | Prevention | 2 | High | weeks | a lost device exposes readable data |

## Stage 1 — immediate measures (after the prediction)

### Step 1. Risk level

Use the table in [Risk level in the ModernBERT demo](#risk-level-in-the-modernbert-demo).
If a future model has a validated and calibrated high threshold `h`, the level
`R3` may also be given for `s ≥ h`; until then it comes only from the signal
escalation.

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
| **Confirmed**, personal data involved | M10; M11 if impact ≥ 2; M12; M13; prevention by category | GDPR Art. 33 requires notification unless the breach is unlikely to result in a risk to people; Art. 34 requires informing people when the risk to them is high. Impact ≥ 2 is only the trigger to assess Art. 34, not the legal test |
| **Confirmed**, no personal data | M12 if priority P1–P2; M13; prevention by category | no GDPR duty, but the weakness must be fixed |
| **Not confirmed** | M13 (short version); prevention by category only if a real weakness was found | no leak, but the report still showed a gap |
| **Unclear** and personal data possibly involved | M10 with the information available, completed later; M13 | Art. 33(4) allows information in phases; a notification after 72 h must state the reasons for the delay |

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
| 1 | Employee entered a password on a fake bank page | `Yes`, s = 0.89; phishing; `credentials_entered`; impact 2 | R2 → P2 | M06, M07, M01, M05, M08 |
| 2 | Spreadsheet with customer data sent to the wrong address | `Yes`, s = 0.74; data_exposure; impact 1 | R2 → P2 | M06, M07, M02, M08 |
| 3 | Laptop left on the train, unsure if encrypted | `Potentially`, s = 0.42; lost_device; impact missing → 2 | R1 → P3 | M06, M07, M04 |
| 4 | Files have a `.locked` extension, ransom note | `Yes`, s = 0.88; malware; `files_encrypted`; impact 3 | R2 + signal = R3 → P1 | M06, M07, M03, M08, M09 |
| 5 | Website is slow | `not_scored` (`out_of_scope`) | R0 | none; normal triage |
| 6 | Customer data possibly leaked, model service down | `not_scored` (`model_unavailable`) | R0 | general guidance M06, M07 only |

Scores are illustrative; only the class and the signals change the result.

Example 1, stage 2: the analyst confirms that customer login data was exposed →
M10, M11, M12, M13, M14, M15.

These examples also serve as the expected results for the rule tests.

## Justification of the expert rules

| Question | Answer |
| --- | --- |
| Why rules and not the model? | The model only classifies text. Which action is proportionate is a domain decision; fixed rules make it repeatable, testable and explainable. |
| Why these thresholds? | `t = 0.70` comes from validation (maximum F1*), not from the test. No higher threshold is used, because the score is not calibrated. |
| Why the risk levels? | Both VCDB classes mean a possible disclosure, so neither gives "no risk". `Yes` raises the level by one; only independent evidence of access (Kev signal) can raise it to R3. |
| Why impact 2 when it is missing? | Unknown is not low: lowering the priority because information is missing would delay containment. |
| Why these response times? | They follow the severity guidance in the domain specification and leave room inside the GDPR 72-hour window for scope assessment and a decision. They are guidance, not an SLA. |
| Why the cost ceilings? | Proportionality: cheap measures (minutes, no disruption) are always allowed; measures that stop a user or system need P1–P2; external forensics need P1 with active compromise or the highest impact. |
| Why two stages? | Containment cannot wait for confirmation (CSF RS.MI), but legal notification and long-term prevention depend on the confirmed outcome (RS.CO, ID.IM). |
| How is GDPR interpreted? | Art. 33: notify the supervisory authority without undue delay and, where feasible, within 72 hours of becoming aware, unless the breach is unlikely to result in a risk; information may follow in phases. Art. 34: inform the people concerned when the risk to them is likely to be high. The system only reminds; a responsible person decides and sends. |
| What if the model fails? | `not_scored` with a stored reason, R0, no priority, general guidance only (see the table above). |

## Explaining the selected measures

Each measure's `reason` records the rule that selected it. The worker builds
`explanation` from the catalog's “Risk it reduces” column, one line per selected
ID in rule order. This keeps advice consistent with the structured list even
when the incident report or model output suggests additional actions.
The LLM drafts the separate incident brief.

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
  "explanation": "M01: Limits further use of potentially compromised credentials.\nM05: Helps protect other employees from the same message or link."
}
```

For `not_scored`, `measures` is empty and `reason` says why. Stage 2 is saved as
a new entry with `"stage": 2`; stage 1 is kept unchanged for the audit trail.

## Limitations

- Costs and time values are qualitative expert estimates. A real company would
  calibrate them with its own figures.
- The threshold `t` depends on the validated model and must be updated when
  the model changes. The ModernBERT score is not a calibrated probability and
  was trained on retrospective VCDB descriptions, not on employee reports.
- The demo risk rules are for demonstration only (`production_eligible=false`).
  Production use needs genuine intake/outcome pairs and calibrated thresholds.
- GDPR duties depend on the facts and on legal review; the rules only remind the
  analyst of the deadline and never send a notification.
