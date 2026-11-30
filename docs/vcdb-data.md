# VCDB data preparation

The VERIS Community Database (VCDB) provides historical cybersecurity incident
records for Assignment No. 2. The preparation pipeline produces **11,032
incidents**, a data quality report, and two exploratory charts. A separate
disclosure cohort selects incidents labelled `Yes` or `Potentially` for modelling.
See the [disclosure triage plan](disclosure-triage-plan.md) for the planned
predictive models, recommendations, and CyberGuard integration.

## Source and reproducibility

The pipeline uses the [joined VCDB archive][archive] at revision
`9fab77d0493d542b4544bc2526341389d9e19f74`. The [VERIS schema][schema] describes
the source fields and categories. VCDB is licensed under [CC BY-SA 4.0][license];
retain attribution if sharing the source or adapted data.

From the repository root, run with [uv](https://docs.astral.sh/uv/) and Python 3.13
(uv can install the interpreter):

```bash
uv run --locked scripts/prepare-vcdb.py prepare
uv run --locked scripts/prepare-vcdb.py plot
uv run --locked scripts/prepare-vcdb.py disclosure-cohort
```

`prepare` downloads the archive if needed, verifies SHA-256 before reading it, and
reuses the verified file on subsequent runs. If verification fails, move the
invalid archive aside and rerun `prepare`. The [script lockfile][lockfile] pins the
Python dependencies.

`plot` and `disclosure-cohort` read only the prepared Parquet files. Once uv has
cached the dependencies, both commands can run offline:

```bash
uv run --offline --locked scripts/prepare-vcdb.py plot
uv run --offline --locked scripts/prepare-vcdb.py disclosure-cohort
```

All commands default to the repository's `data/` directory. Use `--data-dir PATH`
to use another local directory. The repository ignores `/data/`, including the
original archive, prepared tables, reports, and plots.

## Cleaning rules

| Step | Records |
| --- | ---: |
| Objects in the joined archive | 11,097 |
| Exact duplicates removed | 2 |
| Competing records excluded across 21 incident IDs | 63 |
| **Prepared incidents** | **11,032** |

An exact duplicate has the same parsed JSON content; JSON object key order does
not affect the comparison. If distinct records still share an `incident_id`, all
records for that ID are excluded. The archive retains them, and the quality report
lists the affected IDs and counts.

Both Parquet files have one row per incident ID, sorted by ID. Text is trimmed,
blank strings become null, and list-valued categories are sorted and deduplicated
within each incident. An incident involving two asset varieties still contributes
one row. Missing values remain null; explicit values such as `Unknown`, `NA`,
and `Never` remain as recorded. Partial incident dates stay partial, duration
units stay separate from numeric values, and monetary amounts stay in their
recorded currencies.

## Outputs and data dictionary

| Path | Contents |
| --- | --- |
| `data/raw/vcdb-9fab77d0.json.zip` | Unmodified source archive. Use `incident_id` to trace prepared rows back to the original JSON. |
| `data/prepared/incidents.parquet` | Incident context, calendar fields, and grouping metadata. |
| `data/prepared/outcomes.parquet` | Recorded findings, impact, and duration fields. Join to the incident table on `incident_id`. |
| `data/prepared/quality-report.json` | Source revision and checksum, cleaning counts, excluded IDs, and field coverage. |
| `data/prepared/disclosure-cohort.parquet` | One row per eligible incident, sorted by `incident_id`, with the disclosure label, incident year, and campaign ID. |
| `data/prepared/disclosure-cohort-report.json` | Pinned source revision, included and excluded label counts, and included counts by year and label. |
| `data/plots/incidents-by-year.png` | Case counts by recorded incident year. |
| `data/plots/field-coverage.png` | Recorded, explicitly unknown or not applicable, and missing values for five selected fields. |

### Incident context

| Column(s) | Meaning |
| --- | --- |
| `incident_id`, `campaign_id` | VCDB incident key and optional campaign grouping key. |
| `incident_year`, `incident_month`, `incident_day` | Recorded incident date components; month and day are optional. |
| `industry_code`, `employee_band`, `countries` | Victim's NAICS code as text, employee-size category, and list of country codes. |
| `actor_categories`, `action_categories`, `asset_varieties` | Multi-valued lists from the corresponding VERIS sections. Asset prefixes such as `S -` are retained. |
| `source_group` | Optional VCDB `plus.sub_source` sampling tag, for example `phidbr` or `priority`. |

### Recorded outcomes

| Column(s) | Meaning |
| --- | --- |
| `incident_status`, `targeting_status` | VCDB's incident confirmation and targeted/opportunistic coding. |
| `attribute_categories`, `discovery_categories` | Lists of recorded impact attributes and broad discovery categories. |
| `disclosure_status`, `breached_record_count` | Confidentiality disclosure status and the reported number of breached records. A missing count is not zero. |
| `impact_rating`, `impact_currency`, `impact_amount`, `impact_min_amount`, `impact_max_amount` | Reported impact rating and loss amounts. Some amounts lack a currency. |
| `compromise_*`, `discovery_*`, `containment_*`, `exfiltration_*` | Each has a `_unit` and `_value`. The underlying intervals are first action to compromise, compromise to discovery, discovery to containment, and initial compromise to first known exfiltration, respectively. A unit may be present without a value. |

## Exploratory analysis

The year chart covers **1971–2026**, with uneven coverage and a peak in **2013**.
It measures cases in the archive. VCDB collects publicly reported incidents and
specifically selects some healthcare and priority cases, so the chart cannot
establish real-world attack rates. The most recent year may also be incomplete.

The field-coverage chart uses all **11,032** prepared incidents as the denominator.
The counts behind it are:

| Field | Recorded | Explicit unknown / NA | Missing |
| --- | ---: | ---: | ---: |
| Employee size band | 7,998 | 3,034 | 0 |
| Targeting status | 1,751 | 968 | 8,313 |
| Disclosure status | 10,098 | 224 | 710 |
| Breached record count | 5,566 | 0 | 5,466 |
| Impact rating | 242 | 5,821 | 4,969 |

The quality report uses **recorded** to mean a non-null value other than a scalar
`Unknown`, `NA`, or `N/A`. It measures field presence, not whether a record has a
valid label for a particular task. For example, recorded disclosure includes
`Potentially`, and some breach counts occur alongside an unconfirmed status.

## Modelling handoff

`disclosure-cohort` requires both prepared tables to contain the same incident IDs
with one row per ID in each, then keeps only the exact `Yes` and `Potentially`
values of `disclosure_status`.

| Disclosure status | Incidents | Cohort decision |
| --- | ---: | --- |
| `Yes` | 7,922 | Include |
| `Potentially` | 2,091 | Include |
| `No` | 85 | Exclude |
| `Unknown` | 224 | Exclude |
| Missing | 710 | Exclude |
| **Total included** | **10,013** | |

Unexpected labels are excluded, reported separately, and flagged with a warning.
Exclusions only affect the disclosure cohort. The full prepared tables and charts
still cover all 11,032 cleaned incidents. `No` describes the disclosure outcome;
it is not a label for an irrelevant or false-positive report.

The cohort supplies labels and split metadata (`incident_year` and `campaign_id`),
not model inputs. For a time-based evaluation, keep cases with the same known
campaign together. Train on inputs that were available at the intended prediction
time. VCDB case coding is retrospective, so even context such as asset or action
categories may have been recorded after investigation. Raw summaries and references
can directly reveal the outcome; they are available for audit, not as a substitute
for original intake text.

[archive]: https://github.com/vz-risk/VCDB/blob/9fab77d0493d542b4544bc2526341389d9e19f74/data/joined/vcdb.json.zip
[schema]: https://github.com/vz-risk/VCDB/blob/9fab77d0493d542b4544bc2526341389d9e19f74/vcdb-merged.json
[license]: https://github.com/vz-risk/VCDB/blob/9fab77d0493d542b4544bc2526341389d9e19f74/LICENSE.txt
[lockfile]: ../scripts/prepare-vcdb.py.lock
