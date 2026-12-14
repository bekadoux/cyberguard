# Assignment No. 2: Predictive and prescriptive disclosure triage

CyberGuard will use the text of a newly submitted incident to help analysts
prioritize suspected data disclosures and prepare measures before an analyst
confirms the threat. In this cybersecurity adaptation of predictive maintenance,
the undesirable condition is data disclosure. The preventive goal is to stop
further exposure, limit its impact, and reduce the chance of recurrence.

The VCDB preparation, label cohort, storage contract and stage 2 decision API
exist. Model training, stage 1 scoring and rule execution, and the staff
disclosure UI still need integration.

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
4. **Score and hand off to the prescriptive module.** For eligible reports, run
   the selected model and pass the result to the prescriptive module. The
   recommendations should be ready before the analyst confirms the threat.
5. **Review and act.** The analyst establishes whether there is an actual
   threat, checks the recommendations against the facts, and authorizes any
   action. The normal workflow remains available while assessment is pending.

## 4. Prescriptive measures

The [prescriptive measures](prescriptive-measures.md) document defines four
types of measures (containment, investigation, notification and escalation,
prevention), the rules that select them from the disclosure score, Kev's
category, signals and potential impact, and the rationale based on four
decision factors: risk, impact, time and cost. Stage 1 recommendations are
ready right after the prediction, before the analyst confirms the threat;
stage 2 adds follow-up measures once the analyst records the disclosure outcome.
The rules choose the measures; each selected measure has a fixed catalog
explanation for the analyst.

## 5. API, database, and frontend

### Worker → stored assessment (stage 1)

The [worker](ai-backend.md) reads the immutable snapshot. Populate the optional
`Assessment.disclosure` in [schemas.py](../backend/python/cyberguard_ai/schemas.py)
before returning the assessment. The existing worker stores it in JSONB and
[`GET /ai/incidents/{id}/assessment`](../api/ai-assessment.openapi.yaml) returns
it under `result.assessment.disclosure`. Use the OpenAPI `Disclosure` schema:

- Omit the field for disabled or legacy assessments. For a screening skip,
  construct `SkippedDisclosure(label="not_scored", reason="outside_scope")`.
  Other reasons are `attention`, `insufficient_information`, `model_unavailable`.
- For an eligible report, construct `ScoredDisclosure` with `model_version`,
  probability of `Yes` as `score`, `label` (`likely` or `possible`), and the
  stage 1 fields from [the rules](prescriptive-measures.md). Include the
  resolved boolean `credentials_entered` used for measure selection. Go does
  not threshold Kev probabilities or infer this signal from the narrative.
  Supply ordered measures M01–M09; explanation may be null.

### Analyst → Go (stage 2)

After applying incident migration `00012`, use the assessment's `job.id` at
[`/api/incidents/{id}/disclosure/{job_id}`](../api/go-handoff.openapi.yaml).
Staff GET returns `{"decisions":[]}` initially, then newest revision first.
Each `disclosure_decision_recorded` event in staff history identifies the job
and revision. After archiving, only admins may read the decisions by ID.
The assigned analyst or an admin POSTs during `investigating` on a scored,
completed non-fixture assessment:

```json
{"expected_revision":0,"outcome":"confirmed","personal_data_involved":"yes","weakness_found":true}
```

For the first worked example in the rules, the 201 response is:

```json
{"revision":1,"recommendations":{"stage":2,"rules_version":"1.0","measure_ids":["M10","M11","M12","M13","M14","M15"]}}
```

Use the latest revision for a correction. On a stale revision (409), read
the latest decision before submitting again. Go stores each decision and its
ordered catalog IDs together. The saved category is the one used for advice:
the incident's confirmed category, otherwise Kev's suggestion unless the
assessment was rejected, otherwise `other` (no category-specific prevention).
These fallbacks never set the incident's category. Incomplete or invalid
stage 1 results return 409. For
`not_confirmed`, `weakness_found` gates additional prevention. Unknown personal
data prompts review of M10 for `unclear` or `confirmed`; M11 requires `yes`
and impact ≥ 2. Unclear cases with no personal data receive M13 only.

The [staff AI Assessment view](frontend.md#incident-and-assessment-views) will
show **Likely disclosure — verify**, **Possible disclosure — investigate**, or
**Not scored** with a reason. It will display recommendations beside the
assessment. Existing staff authorization and manual refresh apply. Advice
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
    E --> F[Prepare and store recommendations]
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
branches. Once the prescriptive module is ready, show that its recommendations
are available before analyst confirmation and that reopening the incident view
retrieves the saved result through the API. The final report should document
the algorithms, measured results, input limitations, and recommendation logic.
