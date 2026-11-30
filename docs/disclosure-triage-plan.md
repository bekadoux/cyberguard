# Assignment No. 2: Predictive and prescriptive disclosure triage

CyberGuard will use the text of a newly submitted incident to help analysts
prioritize suspected data disclosures and prepare measures before an analyst
confirms the threat. In this cybersecurity adaptation of predictive maintenance,
the undesirable condition is data disclosure. The preventive goal is to stop
further exposure, limit its impact, and reduce the chance of recurrence.

The VCDB preparation and label cohort already exist. Model training, the
recommendation rules, application integration, and the BPMN update are planned.

## 1. Data preparation

The pinned [VCDB preparation workflow](vcdb-data.md) cleans **11,032 incident
records**, documents duplicates and exclusions, and generates the two assignment
visualizations: **incidents by year** and **field coverage**. The full tables
remain the source for analysis. The modelling cohort keeps only the two labels
relevant to suspected disclosure:

| VCDB label | Incidents | Role |
| --- | ---: | --- |
| `Yes` | 7,922 | Confirmed disclosure in the historical record |
| `Potentially` | 2,091 | Possible disclosure without confirmation in that record |
| `No` | 85 | Excluded from binary training |
| `Unknown` | 224 | Excluded from binary training |
| Missing | 710 | Excluded from binary training |

The **10,013 eligible labels** are in `data/prepared/disclosure-cohort.parquet`
with incident IDs, years, and campaign IDs. The companion report records counts
and the pinned source revision. `No` is a disclosure outcome, not a label for a
false-positive report: a real incident can occur without disclosing data.

The cohort is a label manifest. To train a model that runs on submission text,
pair it with verified initial reports or use a separate set of initial reports
linked to documented investigation outcomes. Count the usable input–label pairs
and check them against the assignment’s 1,000-record minimum; the label count
alone does not establish that usable text exists for all those incidents. Keep
post-investigation summaries, breach counts, and other outcome-revealing details
out of the inputs. If suitable intake text cannot be obtained at that scale,
report the shortfall and distinguish any historical experiment or synthetic
demo from evaluation on genuine intake text.

## 2. Predictive models and evaluation

The predictive question is: **Given the information available at intake for a
plausible exposure, does this case resemble a confirmed disclosure (`Yes`) or
an exposure that warrants further investigation (`Potentially`)?** The
prediction is advisory; it does not confirm a leak or determine whether the
report as a whole is a false positive.

The AI Expert will select and justify **two ML algorithms**. Compare them using
the same eligible records, a consistent definition of intake information, and
the same train, validation, and test partitions. When using VCDB-linked inputs,
hold out newer incidents and keep cases with the same known campaign together.
Select thresholds and tune on validation data, then evaluate once on the held-out
test data. Report accuracy, macro-F1, a confusion matrix, and precision and
recall for `Potentially`. Include an always-`Yes` baseline on the same test
partition so the majority class does not make weak results look useful.

Evaluate the attention filter and disclosure eligibility checks separately
from the two-class model. Use representative intake examples, including verified
false positives, unusable submissions, and legitimate incidents unrelated to
exposure. Report how many reports reach the classifier and how many plausible
exposures the gates miss. Check English and Slovak inputs separately where the
evaluation set supports that comparison.

## 3. From submission to analyst review

1. **Capture intake text.** The employee submits the existing report. CyberGuard
   saves it and queues an assessment on the immutable submission snapshot. The
   module gets its information from the report text, without a new questionnaire.
2. **Screen for attention with Kev.** For this module, Kev’s job is to answer
   **“Is this report worth anybody’s attention?”** It is an attention filter,
   separate from the disclosure classifier and the analyst’s threat decision.
   If Kev does not pass the report, skip disclosure scoring and leave the report
   in normal triage. Kev never marks a report as a false positive.
3. **Check whether disclosure is in scope.** A report that merits attention can
   still be unrelated to data exposure, such as a credible service outage. Run
   the classifier only if the text suggests a plausible exposure. A report can
   qualify without asserting that data actually left the organization.
4. **Score and prepare recommendations.** For eligible reports, run the selected
   model and prepare playbook-based actions automatically. Urgent guidance from
   clear intake evidence can be drafted even if scoring is unavailable. The
   analyst does not have to confirm the threat before the draft is prepared.
5. **Review and act.** The analyst establishes whether there is an actual
   threat, checks the recommendations against the facts, and authorizes any
   action. The normal workflow remains available while assessment is pending.

## 4. Prescriptive measures

Prescriptions combine the model outcome with evidence stated in the report,
such as whether access may still be open or whether sensitive data may be
involved. Rank measures by **risk** (ongoing exposure and sensitivity) and
**time to act** (immediate, prompt, or planned). Show the reason alongside each
suggestion. Use the [data exposure playbook](playbooks.md#data_exposure) as the
starting point for the rules.

| Trigger | Suggested measure | Priority and rationale |
| --- | --- | --- |
| Exposure may still be ongoing, regardless of the model result | **Contain:** restrict access or revoke a public share, as appropriate. | **Immediate:** delay can allow further access or distribution. |
| `Potentially`, or a plausible exposure with no usable score | **Verify:** preserve access and sharing logs; establish what was reachable, by whom, and when. | **Prompt:** evidence can expire, and it helps distinguish exposure from confirmed access. |
| `Yes` with possible involvement of sensitive data | **Assess scope and escalate:** identify the data and recipients and request privacy or security review. | **Prompt:** the potential impact and time-sensitive obligations warrant specialist review. |
| The report indicates unsafe sharing defaults | **Prevent recurrence:** consider disabling public sharing by default or requiring approval for external sharing. | **Planned:** address the likely cause without delaying immediate containment. |

For example, “I shared a customer folder using a public link and it is still
open, but I don’t know who viewed it” may produce **Possible disclosure —
investigate**, with **restrict access** shown first and **preserve and review
access logs** second. The analyst can use those suggestions to mitigate promptly
while the question of actual disclosure remains open.

## 5. API, database, and frontend

Reuse the existing [AI assessment workflow](ai-backend.md): the Python worker
reads the immutable snapshot and saves an advisory result in the incidents
PostgreSQL database. Extend the stored assessment and
[`GET /ai/incidents/{id}/assessment`](../api/ai-assessment.openapi.yaml) with a
versioned disclosure section. Store the screening disposition, model label and
score when available, model and rule versions, and recommended actions with
their priority and rationale. Make the section optional so existing assessments
remain readable.

The [staff AI Assessment view](frontend.md#incident-and-assessment-views) will
show **Likely disclosure — verify**, **Possible disclosure — investigate**, or
**Not scored** with a reason. It will display prioritized recommendations beside
the assessment. Existing staff authorization and manual refresh apply. Advice
is stored separately from the analyst’s findings and has no automatic effect
on incident status, severity, or external actions.

## 6. BPMN and demonstration

Extend the [existing CyberGuard BPMN model](bpmn/) with a
disclosure triage subprocess. Use the existing Employee, CyberGuard, and
Security Analyst lanes. In the system lane, model the attention and exposure
checks as exclusive gateways, then show scoring, drafting, and saving the
advice. Both the scored and unscored paths lead to human triage. The analyst
lane shows the threat decision and the existing paths to investigation or a
documented false-positive disposition. During investigation, show selection of
the applicable measures, recording of findings and actions, and resolution.
This is the planned process preview; the assignment deliverable is the updated
BPMN 2.0 diagram.

```mermaid
flowchart TD
    A[Employee submits incident text] --> B[CyberGuard saves report and queues assessment]
    B --> C{Does the report warrant attention?}
    C -->|No or unclear| H[Analyst reviews in normal triage]
    C -->|Yes| D{Is disclosure plausible?}
    D -->|No or unclear| H
    D -->|Yes| E[Score likely vs. possible disclosure]
    E --> F[Draft and store prioritized measures]
    F --> H
    H --> I{Analyst's threat assessment}
    I -->|Analyst determines there is no threat| J[Record false-positive reason]
    I -->|More information needed| K[Request evidence or clarification]
    K --> H
    I -->|Threat warrants investigation| L[Investigate and approve applicable measures]
    L --> M[Record findings and measures taken, then resolve]
```

For the assignment demonstration, show the two data visualizations, the
two-model comparison and selection rationale, and the BPMN diagram. Submit a
report that should be screened out, a report that warrants attention but is
outside disclosure scope, and eligible examples covering both prediction
branches. Show that the worker drafts measures before analyst confirmation,
that an ongoing exposure gets containment guidance even on the `Potentially`
branch, and that reopening the incident view retrieves the result from the API
and database. The final report should document the algorithms, measured results,
input limitations, and the rules used to rank recommendations.
