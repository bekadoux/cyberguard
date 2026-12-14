# Disclosure AI Expert implementation and reproducibility

Base: CyberGuard `01c19b5`, 14 December 2026. Related: [assignment plan](disclosure-triage-plan.md), [domain rules](prescriptive-measures.md), [VCDB handoff](vcdb-data.md).

## Status and blocker

On 14 December 2026, the pinned VCDB dataset was prepared in the local development environment: 11,032 cleaned cases and 10,013 eligible disclosure labels (7,922 Yes; 2,091 Potentially). A separate historical-summary experiment was run (see sections 6–7). VCDB describes its data as public incident coding from sources such as regulatory notifications, media and press releases ([official overview](https://verisframework.org/vcdb.html)). A public description is not automatically an employee's initial report. **Zero genuine intake/outcome pairs have been verified in this work.** This does not establish that no such pairs exist. Never reconstruct intake text from a label or post-investigation summary and present it as genuine.

The training/evaluation workflow, optional worker integration and Stage 1 rules are implemented and have undergone local functional verification. Historical metrics and synthetic gate experiments are available below; neither establishes prospective intake performance. There is no validated intake model, no validated gate/signal threshold and no production-ready artifact. Keep the module disabled by default. Genuine data acquisition and acceptance testing remain incomplete.

## 1. Data audit and acquisition

Run from the root (Python 3.13 and uv; dependency download requires network):

```bash
uv run --locked scripts/prepare-vcdb.py prepare
uv run --locked scripts/prepare-vcdb.py disclosure-cohort
uv run scripts/train-disclosure.py audit-vcdb data/raw/vcdb-9fab77d0.json.zip
cp docs/examples/disclosure-intake-template.csv data/prepared/reviewed-intake.csv
```

The raw audit verifies the pinned SHA-256 and reports nonempty top-level text field counts. It does not automatically accept any text as intake. Request a de-identified, authorized export of immutable original reports and linked investigation outcomes from a SOC, helpdesk, or the team. Alternatively locate verifiable original reports linked to VCDB IDs, with recorded timestamps and provenance. Do not collect secrets, personal identifiers or operationally sensitive text; use an approved redaction process. Preserve provenance outside Git under access control. VCDB attribution and applicable source rights must be preserved.

CSV fields: `incident_id`, `incident_year`, `campaign_id` (blank only when unknown), `intake_text` (original description, 20–10,000 characters), `disclosure_status` (Yes/Potentially), `intake_at` and `outcome_at` (ISO 8601 with time zone), `intake_source`, `outcome_source` (traceable authorized references), `reviewer` (reviewer ID), `provenance` (`vcdb_linked_intake` or `independent_intake`), `review_status` (`approved` only after review), `language` (`en`, `sk`, etc.). No actual example row is provided as genuine. Only the original description is a model input. Labels, IDs, dates, source references and campaigns are never input features.

Review checklist: verify original submission timestamp precedes investigation outcome; verify exact linkage and label; remove investigation-added findings, breach totals and outcome text unavailable at intake (do not strip genuinely reported observations); exclude near-duplicate/template-derived or ambiguous records; record known campaign IDs consistently. For independent records use equivalent historical definitions of Yes/Potentially, not negative threat/false-positive labels. Manual review cannot be replaced by an `approved` string or timestamp check. The audit excludes exact normalized text duplicates, duplicate IDs, invalid labels, missing provenance, invalid ordering and VCDB mismatches. It cannot verify the truth of a reviewer's claim. Do not mix synthetic and genuine data.

```bash
uv run scripts/train-disclosure.py audit data/prepared/reviewed-intake.csv \
  --cohort data/prepared/disclosure-cohort.parquet
```

Fewer than 1,000 reviewed rows returns exit 2. A second minimum check after temporal/campaign exclusions also returns exit 2. If independent-only records are used, omit `--cohort`. Review and freeze split boundaries based on year/label coverage before fitting, without inspecting test metrics.

## 2. Two predictive algorithms

Logistic regression is a compact discriminative linear text model; multinomial Naive Bayes is a fast generative baseline with different assumptions about feature independence. Both receive identical character 3–5 gram TF-IDF inputs, supporting spelling variation and potential multilingual patterns without English-only tokenization. Vocabulary (up to 30,000 features occurring in >=2 training documents) and IDF are fitted on train only. Scores are estimates of similarity to the historical Yes label, not a calibrated real-world breach probability. Brier score is reported; calibration and multilingual suitability require actual evaluation. No threshold is inferred from class proportions.

Example invocation ONLY (years must be chosen against real data, not assumed):

```bash
uv run scripts/train-disclosure.py train data/prepared/reviewed-intake.csv \
  --cohort data/prepared/disclosure-cohort.parquet \
  --train-end 2020 --validation-end 2022 \
  --output-dir data/disclosure/experiment-001
```

Records are divided by incident year, with campaigns crossing boundaries removed entirely. Training and validation exclude records whose intake or outcome only became available after their respective cutoffs. All partitions must contain both classes. `partitions.csv` contains the exact IDs; `report.json` contains counts, exclusions, split years, data digest, validation and test accuracy, macro-F1, confusion matrices (Potentially then Yes), Potentially precision/recall, Brier score, high-threshold coverage and precision, and available language breakdowns. Always-Yes baseline uses the same held-out test partition. Winner is selected by validation macro-F1, ties favor logistic regression; `t` maximizes validation macro-F1 on a fixed grid, `t_high` requires >t, at least 10 validation cases and >=90% observed Yes precision. Those criteria are proposed, not agreed clinical/statistical guarantees. Test is evaluated after freezing selection and thresholds; do not repeatedly tune on this test. If high-threshold support is absent, any partition contains zero-vocabulary rows, or validation macro-F1 does not beat always-Yes, candidate export is blocked. Independently review held-out metrics including high-threshold support and gate metrics before deployment. `candidate-model.json` is non-executable JSON (no pickle), containing TF-IDF and linear weights; it may contain sensitive character n-grams, so keep it private. There is no model download or dependency addition to the worker image. Script dependencies are directly pinned; a transitive uv lock was not generated in the offline environment.

## 3. Gate evaluation

Use separate, held-out human-labelled intake examples with plausible exposure, irrelevant but legitimate incidents, verified false positives, and unusable input. Format is in [synthetic examples](examples/disclosure-gates-demo.csv); do not claim those examples are verified real false positives. Evaluate English and Slovak separately. `expected` = `pass`, `attention`, `outside_scope`, `insufficient_information`. Each example has source, reviewer, language, review status and data kind. The runner reports routing, missed plausible exposures, ineligible passes, unavailable and confusion counts. Select gate/signal thresholds on independent validation examples and freeze them before testing; false negatives are particularly important. Provisional gate and signal thresholds are 0.5 and 0.7 respectively, not validated; the original Kev 0.50 category threshold is unchanged. Check signals against separately annotated reports before deployment (the gate runner measures routing, not signal accuracy).

```bash
uv run scripts/evaluate-disclosure-gates.py docs/examples/disclosure-gates-demo.csv \
  --kev-url http://127.0.0.1:8009 --threshold 0.5
```

This requires access to a running trusted Kev endpoint. Local Docker Kev is on an internal network; run from an approved reachable environment, not by exposing Kev publicly. The script sends only the intake description and does not change CyberGuard records. A synthetic demo is not real acceptance. Long messages/model context limits and language reliability need live verification.

## 4. Worker and Stage 1

Disabled by default, fake fixtures remain unchanged. The optional module asks Kev independent questions for usability, attention, plausible exposure, explicit encryption and unauthorized access; the last two are not inferred from `device_abnormal`. It resolves existing `clicked_link` and `credentials_entered` probabilities with a separate signal threshold. Skipped cases preserve normal triage and do not set false-positive status. Missing/corrupt model or failed gate produces `model_unavailable`. No vocabulary overlap produces `insufficient_information`. Model inference uses only immutable description text and weights. Stage 1 implements M06, M07 then M01, M05, M02, M04, M03, M08, M09 in rule order, priority and cost ceiling. Missing impact maps to 2; fractional impact is conservatively rounded up for Stage 1 (proposed domain decision; Go Stage 2 still uses original impact, no changes to Go). Optional Qwen explanation is token-bounded and rejects unselected measure IDs; the list is deterministic and authoritative. ID validation does not establish that all explanation prose is factually correct; analyst review remains required. Qwen errors leave explanation null. Existing worker persists the result through the existing assessment JSON schema. No change to Go, database, frontend or human decisions.

For local deployment only after approving the real candidate and gate thresholds:

```bash
mkdir -p .local/disclosure
cp data/disclosure/experiment-001/candidate-model.json .local/disclosure/model.json
# Ensure UID 10002 can read the file, with minimal permissions for your environment.
# Set both to the independently validated values before enabling.
# Replace VALIDATED_GATE and VALIDATED_SIGNAL with the measured thresholds.
export AI_DISCLOSURE_GATE_THRESHOLD=VALIDATED_GATE
export AI_DISCLOSURE_SIGNAL_THRESHOLD=VALIDATED_SIGNAL
export AI_DISCLOSURE_ENABLED=true
docker compose -f compose.yaml -f compose.ai.yaml -f compose.disclosure.yaml config --quiet
docker compose -f compose.yaml -f compose.ai.yaml -f compose.disclosure.yaml up -d --build ai-worker
```

Use the same existing local overlays/secret setup as the running project; do not recreate or delete volumes. Do not enable with illustrative thresholds. VM deployment needs separate reviewed read-only artifact mounting and validated limits; no VM changes here. Rollback: unset/false the feature flag and recreate worker using original overlays; already stored assessments remain immutable. Missing artifact will not yield fabricated predictions. Frontend rendering and full end-to-end staff flow are outside this patch and need team integration.

## 5. Verification

```bash
# Local Python environment with requirements-dev and sklearn==1.8.0 installed:
PYTHONPATH=backend/python python -m pytest -q \
  backend/python/tests/test_disclosure_pipeline.py \
  backend/python/tests/test_disclosure_training.py \
  backend/python/tests/test_disclosure.py \
  backend/python/tests/test_models.py \
  backend/python/tests/test_go_client.py
```

Tests exercise worked Stage 1 examples, signal escalation, cost ceilings, gate skips, disabled mode, missing models, invalid/synthetic artifacts, bounded explanation, campaign separation, data minimum and two-algorithm fixture training. They do not measure actual Kev/Qwen inference, genuine prediction quality, resource usage, database or Docker integration. A separate local integration run was completed on 14 December 2026 (section 8). The separate Stage 2 engine and staff UI were not changed or independently validated in this work.

## 6. Historical VCDB experiment (not a deployable model)

When verified intake/outcome pairs are unavailable, a separate report-only
experiment compares the same algorithms on historical summaries. Use the
prepared `historical-vcdb.csv` with columns `incident_id`, `incident_year`,
`campaign_id`, `historical_text`, `disclosure_status`, `partition`, `data_kind`
(`historical_vcdb`). Remove missing, too-short, too-long and duplicate normalized
texts before splitting by incident year; exclude campaigns spanning partitions.
For the December 14 audit the fixed boundaries were 2015 and 2018.

```bash
uv run scripts/train-disclosure.py train-historical \
  data/disclosure/historical-vcdb.csv --train-end 2015 --validation-end 2018 \
  --output-dir data/disclosure/experiments/historical-v1
```

This mode validates the declared partitions, rechecks campaign separation and
trains with the same feature extraction, algorithms and validation-only selection.
It writes `report.json` and `partitions.csv` only. It never writes a deployable
artifact, and the worker rejects non-genuine artifact metadata. The experiment
has no verified intake/outcome timestamps, may include outcome-revealing text,
and can suffer temporal, near-duplicate and campaign leakage. Metrics and
thresholds do not establish prospective intake performance. Language is unverified;
no language-level results are claimed. The 1,000 verified intake pair requirement
remains unmet. Do not copy historical thresholds into deployment configuration.

## 7. Measured historical and gate experiments (14 December 2026)

### Historical cohort and split

Of the 10,013 eligible VCDB cases, 9,497 have nonempty summary text (7,856 Yes, 1,641 Potentially). Removing 516 missing summaries, 230 short summaries, 2 overlong summaries and 1,023 duplicate-text records (all occurrences) leaves 8,242 rows. No cross-boundary campaigns were excluded in this prepared cohort; unknown campaign links remain a limitation.

| Partition | Years | Yes | Potentially | Total |
| --- | --- | ---: | ---: | ---: |
| Train | through 2015 | 3,906 | 1,099 | 5,005 |
| Validation | 2016–2018 | 1,154 | 320 | 1,474 |
| Test | 2019 onward | 1,635 | 128 | 1,763 |
| Total | | 6,695 | 1,547 | 8,242 |

Both models use character 3–5 gram TF-IDF and the same temporal partitions; scikit-learn 1.8.0. The test set has a much higher Yes prevalence (92.74%) than training (78.04%). Metrics below are rounded from the recorded run.

| Validation metric | Logistic regression | Multinomial NB |
| --- | ---: | ---: |
| Accuracy | 0.7619 | 0.7361 |
| Macro-F1 | 0.6437 | 0.6166 |
| Potentially precision | 0.4492 | 0.3958 |
| Potentially recall | 0.4281 | 0.4094 |
| Brier score | 0.1471 | 0.1755 |
| Decision threshold | 0.71 | 0.91 |
| High threshold | 0.86 | 0.99 |
| High-threshold count | 519 | 360 |
| High-threshold Yes precision | 0.9037 | 0.9028 |

| Held-out historical test metric | Always Yes | Logistic regression | Multinomial NB |
| --- | ---: | ---: | ---: |
| Accuracy | 0.9274 | 0.8123 | 0.8213 |
| Macro-F1 | 0.4812 | 0.5085 | 0.5387 |
| Potentially precision | 0 | 0.0924 | 0.1333 |
| Potentially recall | 0 | 0.1797 | 0.2656 |
| Brier score | — | 0.0879 | 0.0678 |
| High-threshold count | — | 507 | 521 |
| High-threshold Yes precision | — | 0.9448 | 0.9539 |

Confusion matrices (rows actual, columns predicted; order Potentially, Yes): always Yes `[[0,128],[0,1635]]`, logistic regression `[[23,105],[226,1409]]`, multinomial NB `[[34,94],[221,1414]]`. Logistic regression remains the validation-selected model; the better NB test result is not used to change selection. The majority baseline has higher accuracy than either model. Minority-class precision and recall are poor. The high-threshold precision must be interpreted in light of the high Yes prevalence and is not evidence of genuine intake calibration.

Local run outputs: `data/disclosure/experiments/historical-v1/report.json` and `partitions.csv`. Prepared CSV SHA-256: `2c0dc761728e868ee6ac1155224212229d38c907fe01c598f122afcd0cb05f73`. Report SHA-256: `3e3ef94edaa2db5575e3fb0f1a56e43a64d655b39a2e48ec05722d7bec49f680`. Export was blocked; `production_eligible=false`, `verified_intake_pairs=0`. The selected model's runtime-score comparison had maximum absolute error approximately 1.33e-15. No deployable model was written. Dataset files, partition IDs and generated model weights are not intended for this source commit.

### Kev attention and disclosure-scope gates

These runs used the real local `kev-latest` endpoint with invented English and Slovak reports. Labels were assigned manually for development, not independently reviewed real incidents. The baseline uses 0.50 for usable, attention and exposure. An experimental alternative uses 0.37, 0.30 and 0.42 respectively, replayed against the same raw scores. It was not installed in the worker.

| Set / configuration | Exact routing | Plausible exposure recall | Ineligible passes |
| --- | ---: | ---: | ---: |
| 12 initial fixtures, original prompts, baseline | 7/12 | 4/6 | 0/6 |
| 12 initial fixtures, original prompts, alternative | 12/12 | 6/6 | 0/6 |
| 16 additional fixtures, original prompts, baseline | 4/16 | 4/8 | 0/8 |
| 16 additional fixtures, original prompts, alternative | 12/16 | 8/8 | 4/8 |
| 12 selected previously seen cases, revised prompts, baseline | 3/12 | 0/5 | 0/7 |
| 12 selected previously seen cases, revised prompts, alternative | 6/12 | 1/5 | 0/7 |

Initial baseline EN: 4/6 correct, 3/3 exposure recall; SK: 3/6 correct, 1/3 recall. Additional-set baseline EN: 3/8 correct, 3/4 recall; SK: 1/8 correct, 1/4 recall. Additional-set alternative EN: 7/8 correct, 4/4 recall, 1 ineligible pass; SK: 5/8 correct, 4/4 recall, 3 ineligible passes. The alternative improves recall but admits nonsense and unrelated outages. The revised, longer prompts reduce recall on the selected development cases. These comparisons do not constitute independent acceptance: some examples were reused for tuning, and all are synthetic. The original prompts and provisional 0.50 gate / 0.70 signal thresholds remain in the implementation. The existing category recommendation threshold stays at 0.50. Further evaluation on genuine reviewed reports, including false positives, short reports, negation, long reports and both languages, is required. Do not equate any gate rejection with a false positive or absence of risk.

## 8. Local integration verification (14 December 2026)

A separate local checkout of base `01c19b5` with both implementation patches was used. All eight services were healthy. The 15 pinned model files were verified against SHA-256 checksums. Real Kev and Qwen inference ran with the local CPU-only setup (two inference threads per model). The targeted Python test run reported 80 passing tests before the final documentation update.

### Normal worker and fallback E2E

With Disclosure disabled, an employee submitted a synthetic phishing/credential report through the packaged web UI; an analyst could open the completed assessment. Kev ranked phishing and account compromise highest, but neither met the category threshold, so no category was recommended. The human-managed category, severity and incident status remained unconfirmed/unchanged in the observed scenario. Worker completion after fetching the context took 31.36 seconds. Qwen's draft lost some uncertainty in the original report; this is a known limitation.

The optional overlay was then enabled in the isolated stack with an empty read-only `/disclosure` mount. Only `ai-worker` was recreated; the other seven containers retained IDs and start times. Two further employee submissions completed using real models. Database read-only queries confirmed the following results:

| Scenario | Triage + brief | is_fake | Disclosure | Measures |
| --- | --- | --- | --- | --- |
| Baseline (disabled) | Present | false | Absent | — |
| Customer spreadsheet sent to unknown address | Present | false | not_scored / model_unavailable | [] |
| `asdf qwerty` | Present | false | not_scored / insufficient_information | [] |

The skipped cases stored schema 1.0, stage 1 and R0; R0 here means unscored, not zero risk. End-to-end processing after context retrieval took 29.20 and 22.60 seconds respectively; the additional Screening HTTP request took approximately 3 seconds each. These are single-case observations, not load or throughput benchmarks.

### Controlled Stage 1 and actual PostgreSQL contract

The separate local integration harness `cyberguard-disclosure-stage1-test.sh` exercised the real Python code with a controlled classifier in a separate process, without weakening the normal artifact loader. Its local path/project guards are environment-specific. The harness rejected synthetic and historical artifacts through the production loader, tested no-vocabulary and length fallbacks, and restored the loader after the process-local fixture. All scores in this test were invented; the artifact was never installed. Results were marked `is_fake=true`, `model_version=SYNTHETIC-STAGE1-TEST-ONLY`, and `production_eligible=false` in the test report.

| Rule scenario | Controlled score | Risk | Priority | Measures |
| --- | ---: | --- | --- | --- |
| Phishing | 0.93 | R3 | P1 | M06 M07 M01 M05 M08 |
| Wrong recipient | 0.71 | R2 | P2 | M06 M07 M02 M08 |
| Lost device | 0.42 | R1 | P3 | M06 M07 M04 |
| Ransomware | 0.88 | R3 | P1 | M06 M07 M03 M08 M09 |
| Cost limit | 0.42 | R1 | P4 | M06 M07 |
| Access escalation | 0.50 | R3 | P1 | M06 M07 M08 |
| Account compromise | 0.50 | R2 | P2 | M06 M07 M01 M08 |
| Link signal | 0.42 | R1 | P4 | M06 M07 M05 |
| High threshold equality | 0.90 | R3 | P2 | M06 M07 M08 |
| Below decision threshold | 0.4999 | R1 | P4 | M06 M07 |

All 10 scenarios and all 12 Risk × Impact matrix cells passed; the union covers M01–M09. Real Qwen returned explanations for four direct rule scenarios and one full controlled Pipeline. The full Pipeline used the actual Kev suggested category `data_exposure` (0.6742) and impact 1.3597; the controlled 0.93 score resulted in R3/P1 with M06, M07, M02 and M08. The actual PostgreSQL `ai_finish_job` function accepted the explicitly fake fixture and preserved the assessment in JSONB with human fields unchanged. The transaction was rolled back and a subsequent check found no fixture or related rows. The harness reported no installed classifier artifact or service restarts. This is a controlled DB contract test, not a real trained-model E2E through the staff UI.

### Explanation review and release limitations

Availability is not semantic correctness. In the ransomware scenario Qwen incorrectly described M03 as notification rather than device isolation; in the wrong-recipient scenario it described P2 as low urgency; in the full Pipeline it referred to unauthorized disclosure as established rather than suspected. The measure-ID guard did not detect these semantic mistakes. The rule-selected structured list remains authoritative; explanations are optional draft text. Improve or suppress unsafe/incorrect prose and validate it before enabling the module for users. Fractional impact is rounded upward in Stage 1 and should be agreed with the Domain Expert. The 0.70 signal threshold and signal escalation also require independent validation.

No production deployment, genuine classifier acceptance, comprehensive multilingual gate/signal validation, load test, full staff Disclosure UI flow or separate Stage 2 acceptance was completed here. The feature remains experimental and disabled by default. Commit code and documented results, not raw reports, credentials, local state, fixture outputs or model files. The genuine intake/outcome dataset and validated model are explicit outstanding requirements, not completed empirical deliverables.
