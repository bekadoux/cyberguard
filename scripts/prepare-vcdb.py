# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = [
#     "matplotlib==3.10.7",
#     "pyarrow==21.0.0",
# ]
# ///
"""Prepare the pinned VCDB snapshot, disclosure cohort, and exploratory charts."""

import argparse
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

import pyarrow as pa
import pyarrow.parquet as pq
from matplotlib import rc_context, rcParamsDefault
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

REVISION = '9fab77d0493d542b4544bc2526341389d9e19f74'
ARCHIVE_URL = (
    f'https://raw.githubusercontent.com/vz-risk/VCDB/{REVISION}/data/joined/vcdb.json.zip'
)
ARCHIVE_SHA256 = '3bfcd37008d3c0e6c9f5681c94f74c10ab7357df45c6296e40a9d67a13f12099'
ARCHIVE_NAME = f'vcdb-{REVISION[:8]}.json.zip'
DATA_DIR = Path(__file__).resolve().parents[1] / 'data'
INCIDENTS_FILE = 'incidents.parquet'
OUTCOMES_FILE = 'outcomes.parquet'
DISCLOSURE_LABELS = ('Yes', 'Potentially')
DURATIONS = ('compromise', 'discovery', 'containment', 'exfiltration')
EXPLICIT_UNKNOWN = frozenset({'unknown', 'na', 'n/a'})

INCIDENT_SCHEMA = pa.schema(
    [
        pa.field('incident_id', pa.string(), nullable=False),
        pa.field('incident_year', pa.int16(), nullable=False),
        pa.field('incident_month', pa.int8()),
        pa.field('incident_day', pa.int8()),
        pa.field('campaign_id', pa.string()),
        pa.field('industry_code', pa.string()),
        pa.field('employee_band', pa.string()),
        pa.field('countries', pa.list_(pa.string())),
        pa.field('actor_categories', pa.list_(pa.string())),
        pa.field('action_categories', pa.list_(pa.string())),
        pa.field('asset_varieties', pa.list_(pa.string())),
        pa.field('source_group', pa.string()),
    ]
)

OUTCOME_SCHEMA = pa.schema(
    [
        pa.field('incident_id', pa.string(), nullable=False),
        pa.field('incident_status', pa.string()),
        pa.field('targeting_status', pa.string()),
        pa.field('attribute_categories', pa.list_(pa.string())),
        pa.field('discovery_categories', pa.list_(pa.string())),
        pa.field('disclosure_status', pa.string()),
        pa.field('breached_record_count', pa.int64()),
        pa.field('impact_rating', pa.string()),
        pa.field('impact_currency', pa.string()),
        pa.field('impact_amount', pa.float64()),
        pa.field('impact_min_amount', pa.float64()),
        pa.field('impact_max_amount', pa.float64()),
        *(
            field
            for name in DURATIONS
            for field in (
                pa.field(f'{name}_unit', pa.string()),
                pa.field(f'{name}_value', pa.float64()),
            )
        ),
    ]
)

COVERAGE_FIELDS = {
    'employee_band': 'Employee size band',
    'targeting_status': 'Targeting status',
    'disclosure_status': 'Disclosure status',
    'breached_record_count': 'Breached record count',
    'impact_rating': 'Impact rating',
}

Record = dict[str, object]


@contextmanager
def staged_output(destination: Path) -> Iterator[Path]:
    """Replace an output only after its new contents have been written."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory) / destination.name
        yield staged
        staged.replace(destination)


def read_archive(path: Path) -> list[Record]:
    """Download or reuse the verified archive and read only its known JSON member."""
    cached = path.exists()
    if cached:
        payload = path.read_bytes()
    else:
        with urllib.request.urlopen(ARCHIVE_URL, timeout=30) as response:
            payload = response.read()

    if hashlib.sha256(payload).hexdigest() != ARCHIVE_SHA256:
        raise ValueError(f'VCDB checksum mismatch: move {path} aside and run prepare.')

    with (
        zipfile.ZipFile(io.BytesIO(payload)) as archive,
        archive.open('vcdb_1-of-1.json') as source,
    ):
        records = cast(list[Record], json.load(source))
    if not cached:
        with staged_output(path) as staged:
            staged.write_bytes(payload)
    return records


def clean_records(records: list[Record]) -> tuple[dict[str, Record], int, dict[str, int]]:
    """Remove exact duplicates and exclude IDs that still have competing records."""
    seen: set[str] = set()
    groups: dict[str, list[Record]] = defaultdict(list)
    for record in records:
        signature = json.dumps(record, sort_keys=True, separators=(',', ':'))
        if signature in seen:
            continue
        seen.add(signature)
        incident_id = text(record.get('incident_id'))
        if incident_id is None:
            raise ValueError('VCDB record is missing its incident ID.')
        groups[incident_id].append(record)

    clean: dict[str, Record] = {}
    conflicts: dict[str, int] = {}
    for incident_id, group in sorted(groups.items()):
        if len(group) == 1:
            clean[incident_id] = group[0]
        else:
            conflicts[incident_id] = len(group)
    return clean, len(records) - len(seen), conflicts


def fields(value: object) -> Record:
    """Read a nested JSON object, treating an absent object as having no fields."""
    return cast(Record, value) if isinstance(value, dict) else {}


def text(value: object) -> str | None:
    """Normalize whitespace while retaining explicit source categories."""
    return (value.strip() or None) if isinstance(value, str) else None


def text_list(values: Iterable[object]) -> list[str]:
    """Return distinct, nonblank strings in stable order."""
    return sorted({value for item in values if (value := text(item)) is not None})


def categories(value: object) -> list[str] | None:
    """Read the keys used as categories in a VERIS object."""
    return sorted(fields(value)) if isinstance(value, dict) else None


def incident_fields(incident_id: str, record: Record) -> Record:
    """Project incident context and grouping fields into a row."""
    date = fields(fields(record.get('timeline')).get('incident'))
    if not isinstance(date.get('year'), int):
        raise ValueError(f'VCDB incident {incident_id} has no integer incident year.')
    victim = fields(record.get('victim'))
    countries = victim.get('country')
    assets = fields(record.get('asset')).get('assets')
    return {
        'incident_id': incident_id,
        'incident_year': date['year'],
        'incident_month': date.get('month'),
        'incident_day': date.get('day'),
        'campaign_id': text(record.get('campaign_id')),
        'industry_code': text(victim.get('industry')),
        'employee_band': text(victim.get('employee_count')),
        'countries': text_list(countries) if isinstance(countries, list) else None,
        'actor_categories': categories(record.get('actor')),
        'action_categories': categories(record.get('action')),
        'asset_varieties': (
            text_list(fields(asset).get('variety') for asset in assets)
            if isinstance(assets, list)
            else None
        ),
        'source_group': text(fields(record.get('plus')).get('sub_source')),
    }


def outcome_fields(incident_id: str, record: Record) -> Record:
    """Project recorded outcomes and preserve separate duration units and values."""
    attribute = fields(record.get('attribute'))
    confidentiality = fields(attribute.get('confidentiality'))
    impact = fields(record.get('impact'))
    timeline = fields(record.get('timeline'))
    result: Record = {
        'incident_id': incident_id,
        'incident_status': text(record.get('security_incident')),
        'targeting_status': text(record.get('targeted')),
        'attribute_categories': categories(record.get('attribute')),
        'discovery_categories': categories(record.get('discovery_method')),
        'disclosure_status': text(confidentiality.get('data_disclosure')),
        'breached_record_count': confidentiality.get('data_total'),
        'impact_rating': text(impact.get('overall_rating')),
        'impact_currency': text(impact.get('iso_currency_code')),
        'impact_amount': impact.get('overall_amount'),
        'impact_min_amount': impact.get('overall_min_amount'),
        'impact_max_amount': impact.get('overall_max_amount'),
    }
    for name in DURATIONS:
        duration = fields(timeline.get(name))
        result[f'{name}_unit'] = text(duration.get('unit'))
        result[f'{name}_value'] = duration.get('value')
    return result


def field_coverage(table: pa.Table, column: str) -> dict[str, int]:
    """Separate nulls and explicit unknowns from recorded field values."""
    values = table.column(column)
    missing = values.null_count
    explicit_unknown = sum(
        isinstance(value, str) and value.casefold() in EXPLICIT_UNKNOWN
        for value in values.to_pylist()
    )
    return {
        'recorded': len(values) - missing - explicit_unknown,
        'explicit_unknown_or_na': explicit_unknown,
        'missing': missing,
    }


def prepare(data_dir: Path) -> None:
    """Prepare the two Parquet tables and write their quality report."""
    records = read_archive(data_dir / 'raw' / ARCHIVE_NAME)
    clean, exact_duplicates, conflicts = clean_records(records)
    incidents = pa.Table.from_pylist(
        [incident_fields(incident_id, row) for incident_id, row in clean.items()],
        schema=INCIDENT_SCHEMA,
    )
    outcomes = pa.Table.from_pylist(
        [outcome_fields(incident_id, row) for incident_id, row in clean.items()],
        schema=OUTCOME_SCHEMA,
    )

    prepared = data_dir / 'prepared'
    coverage = {}
    for filename, table in ((INCIDENTS_FILE, incidents), (OUTCOMES_FILE, outcomes)):
        coverage[filename] = {
            name: field_coverage(table, name) for name in table.column_names
        }
        with staged_output(prepared / filename) as staged:
            pq.write_table(table, staged, compression='zstd')
    report = {
        'source': {
            'revision': REVISION,
            'archive_url': ARCHIVE_URL,
            'archive_sha256': ARCHIVE_SHA256,
        },
        'source_rows': len(records),
        'exact_duplicate_rows_removed': exact_duplicates,
        'conflicting_rows_excluded': sum(conflicts.values()),
        'conflicting_ids': conflicts,
        'prepared_incidents': len(clean),
        'field_coverage': coverage,
    }
    with staged_output(prepared / 'quality-report.json') as staged:
        staged.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'Prepared {len(clean):,} of {len(records):,} VCDB objects in {prepared}')


def read_prepared_tables(data_dir: Path) -> tuple[pa.Table, pa.Table]:
    """Read the prepared incident and outcome tables."""
    prepared = data_dir / 'prepared'
    incidents_path, outcomes_path = prepared / INCIDENTS_FILE, prepared / OUTCOMES_FILE
    if not incidents_path.is_file() or not outcomes_path.is_file():
        raise FileNotFoundError('Prepared tables are missing. Run `prepare` first.')
    return pq.read_table(incidents_path), pq.read_table(outcomes_path)


def build_disclosure_cohort(
    incidents: pa.Table, outcomes: pa.Table
) -> tuple[pa.Table, dict[str, object]]:
    """Align incidents and outcomes by unique ID and select explicit disclosure labels."""
    incidents = incidents.select(['incident_id', 'incident_year', 'campaign_id'])
    outcomes = outcomes.select(['incident_id', 'disclosure_status'])
    for filename, table in ((INCIDENTS_FILE, incidents), (OUTCOMES_FILE, outcomes)):
        ids = table['incident_id']
        if ids.null_count or len(ids.unique()) != table.num_rows:
            raise ValueError(f'{filename} must have unique, non-null incident IDs.')

    incidents = incidents.sort_by('incident_id')
    outcomes = outcomes.sort_by('incident_id')
    if not incidents['incident_id'].equals(outcomes['incident_id']):
        raise ValueError('Prepared incident IDs do not match. Run `prepare` again.')

    statuses = outcomes['disclosure_status']
    labels: list[str | None] = statuses.to_pylist()
    counts = Counter(labels)
    eligible = pa.array([label in DISCLOSURE_LABELS for label in labels], type=pa.bool_())
    cohort = incidents.add_column(1, 'disclosure_status', statuses).filter(eligible)
    by_year: defaultdict[int, Counter[str]] = defaultdict(Counter)
    for year, label in zip(
        cohort['incident_year'].to_pylist(),
        cohort['disclosure_status'].to_pylist(),
        strict=True,
    ):
        by_year[year][label] += 1

    unexpected = {
        label: count
        for label, count in counts.items()
        if label is not None and label not in {'No', 'Unknown', *DISCLOSURE_LABELS}
    }
    if unexpected:
        print(
            f'Warning: excluded unexpected disclosure labels: {unexpected}',
            file=sys.stderr,
        )

    report = {
        'source_revision': REVISION,
        'prepared_incidents': incidents.num_rows,
        'included_incidents': cohort.num_rows,
        'included_by_label': {label: counts[label] for label in DISCLOSURE_LABELS},
        'excluded_by_label': {
            'No': counts['No'],
            'Unknown': counts['Unknown'],
            'missing': counts[None],
        },
        'unexpected_labels': unexpected,
        'included_by_year': {
            year: {label: year_counts[label] for label in DISCLOSURE_LABELS}
            for year, year_counts in sorted(by_year.items())
        },
    }
    return cohort, report


def disclosure_cohort(data_dir: Path) -> None:
    """Write a training label manifest and its selection report."""
    cohort, report = build_disclosure_cohort(*read_prepared_tables(data_dir))
    prepared = data_dir / 'prepared'
    with (
        staged_output(prepared / 'disclosure-cohort-report.json') as staged_report,
        staged_output(prepared / 'disclosure-cohort.parquet') as staged_cohort,
    ):
        pq.write_table(cohort, staged_cohort, compression='zstd')
        staged_report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'Wrote {cohort.num_rows:,} VCDB disclosure cohort rows to {prepared}')


def plot_incident_years(incidents: pa.Table) -> Figure:
    """Chart the count of prepared incidents over the source's year range."""
    counts = Counter(incidents.column('incident_year').to_pylist())
    years = range(min(counts), max(counts) + 1)
    figure = Figure(figsize=(10, 4.5), layout='constrained')
    ax = figure.add_subplot()
    ax.bar(list(years), [counts[year] for year in years], color='#176581')
    ax.set(
        title='VCDB incidents by recorded year',
        xlabel='Incident year',
        ylabel='Cases recorded in VCDB',
    )
    ax.set_axisbelow(True)
    ax.grid(axis='y', alpha=0.25)
    return figure


def plot_field_coverage(incidents: pa.Table, outcomes: pa.Table) -> Figure:
    """Chart coverage as percentages of all prepared incidents."""
    rows = [
        field_coverage(incidents if name in incidents.column_names else outcomes, name)
        for name in COVERAGE_FIELDS
    ]
    figure = Figure(figsize=(9, 4.5), layout='constrained')
    ax = figure.add_subplot()
    labels = list(COVERAGE_FIELDS.values())
    left = [0.0] * len(labels)
    for key, label, color, text_color in (
        ('recorded', 'Recorded value', '#176581', 'white'),
        ('explicit_unknown_or_na', 'Explicit unknown / NA', '#efbc6c', '#242424'),
        ('missing', 'Missing', '#e0e4e7', '#242424'),
    ):
        widths = [100 * row[key] / incidents.num_rows for row in rows]
        ax.barh(labels, widths, left=left, label=label, color=color)
        for index, (start, width) in enumerate(zip(left, widths, strict=True)):
            if width >= 9:
                ax.text(
                    start + width / 2,
                    index,
                    f'{width:.0f}%',
                    ha='center',
                    va='center',
                    color=text_color,
                )
        left = [start + width for start, width in zip(left, widths, strict=True)]
    ax.invert_yaxis()
    ax.set(
        title='VCDB field coverage',
        xlabel='Share of prepared incidents (%)',
        xlim=(0, 100),
    )
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.20), ncols=3, frameon=False)
    return figure


def plot(data_dir: Path) -> None:
    """Regenerate both PNGs from the prepared files without downloading anything."""
    incidents, outcomes = read_prepared_tables(data_dir)
    if not incidents.column('incident_id').equals(outcomes.column('incident_id')):
        raise ValueError('Prepared incident IDs do not match. Run `prepare` again.')
    plots = data_dir / 'plots'
    with rc_context(rc=rcParamsDefault):
        for filename, figure in (
            ('incidents-by-year.png', plot_incident_years(incidents)),
            ('field-coverage.png', plot_field_coverage(incidents, outcomes)),
        ):
            with staged_output(plots / filename) as staged:
                FigureCanvasAgg(figure).print_figure(staged, dpi=140)
    print(f'Wrote two VCDB charts to {plots}')


def main() -> None:
    """Run the selected preparation command."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = {'prepare': prepare, 'plot': plot, 'disclosure-cohort': disclosure_cohort}
    parser.add_argument('command', choices=commands)
    parser.add_argument('--data-dir', type=Path, default=DATA_DIR)
    args = parser.parse_args()
    try:
        commands[args.command](args.data_dir)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f'{parser.prog}: {exc}\n')


if __name__ == '__main__':
    main()
