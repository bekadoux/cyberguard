"""Prepare paired historical VCDB texts for research, not production."""
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

SOURCE = Path('data/disclosure/historical-vcdb.csv')
OUTPUT = Path('data/disclosure/experiments/modernbert-v1')
EXPECTED_SHA256 = '2c0dc761728e868ee6ac1155224212229d38c907fe01c598f122afcd0cb05f73'
MASKING_VERSION = 'targeted-reimplementation-v1'
# Reconstructed from the handoff; not the original team's regexes.
RULES = {name: re.compile(pattern, re.I) for name, pattern in {
    'legal_outcome': r'\b(?:pleaded guilty|was convicted|were convicted|was sentenced|were sentenced|found guilty|was acquitted|were acquitted)\b',
    'investigation_finding': r'\b(?:investigation|investigators|forensic analysis|forensic investigation|subsequent inquiry)\s+(?:has |have |had )?(?:confirmed|concluded|determined|revealed|established|found|showed)\b',
    'negative_finding': r'\b(?:no evidence (?:was found|has been found)|found no evidence|determined that no data|confirmed that no data)\b',
    'confirmed_outcome': r'\b(?:confirmed (?:data breach|data exposure|disclosure of data)|was confirmed to have been accessed|were confirmed to have been accessed|was confirmed to have been stolen|were confirmed to have been stolen)\b',
    'post_review': r'\b(?:following an investigation|after a thorough investigation|following a forensic review|subsequent investigation revealed)\b',
    'recovery': r'\b(?:was subsequently recovered|were subsequently recovered|was later recovered|were later recovered)\b',
    'explicit_verdict': r'\b(?:it was determined that|it was confirmed that|it was concluded that)\b',
}.items()}
CONSEQUENCE_SUFFIX = re.compile(r'[,;]?\s+(?:as a result|consequently|following the investigation),?\s+(?:affected (?:customers|individuals|patients)|customers were notified|the company notified|the organization notified|the investigation confirmed)\b.*$', re.I)


def normalize(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def targeted_mask(text):
    retained, hits = [], set()
    for sentence in re.split(r'(?<=[.!?])\s+|\n+', text):
        sentence = sentence.strip()
        if not sentence:
            continue
        shortened = CONSEQUENCE_SUFFIX.sub('', sentence)
        if shortened != sentence:
            hits.add('consequence_suffix')
        matched = {name for name, pattern in RULES.items() if pattern.search(shortened)}
        if matched:
            hits.update(matched)
            continue
        if shortened.strip():
            retained.append(shortened.strip())
    return ' '.join(retained), hits


def self_test():
    masked, hits = targeted_mask('An employee reported a stolen laptop. The investigation confirmed that data was accessed.')
    assert masked == 'An employee reported a stolen laptop.'
    assert 'investigation_finding' in hits
    for text in ('An employee reported that a laptop was stolen.', 'The company notified affected customers.'):
        assert targeted_mask(text)[0] == text
    assert targeted_mask('The suspect pleaded guilty.')[0] == ''
    print('Masking self-tests: PASS')


def distribution(rows):
    counts = Counter((r['partition'], r['disclosure_status']) for r in rows)
    return {p: {label: counts[p, label] for label in ('Yes', 'Potentially')} for p in ('train', 'validation', 'test')}


def main():
    self_test()
    source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    assert source_hash == EXPECTED_SHA256, 'Unexpected dataset checksum'
    with SOURCE.open(encoding='utf-8', newline='') as file:
        reader = csv.DictReader(file)
        rows = list(reader)
        fieldnames = list(reader.fieldnames)
    assert len(rows) == 8242
    assert len({r['incident_id'] for r in rows}) == len(rows)
    assert all(r['data_kind'] == 'historical_vcdb' for r in rows)
    assert {r['disclosure_status'] for r in rows} == {'Yes', 'Potentially'}
    assert all(r['partition'] == ('train' if int(r['incident_year']) <= 2015 else 'validation' if int(r['incident_year']) <= 2018 else 'test') for r in rows)
    original_distribution = distribution(rows)
    changed, short, duplicates, train_rule_hits = Counter(), Counter(), Counter(), Counter()
    candidates = []
    for row in rows:
        original = row['historical_text']
        masked, hits = targeted_mask(original)
        partition = row['partition']
        if normalize(original) != normalize(masked):
            changed[partition] += 1
        if partition == 'train':
            train_rule_hits.update(hits)
        if len(masked.strip()) < 20:
            short[partition] += 1
            continue
        row['masked_text'] = masked
        candidates.append(row)
    text_counts = Counter(normalize(r['masked_text']) for r in candidates)
    matched_rows = []
    for row in candidates:
        if text_counts[normalize(row['masked_text'])] > 1:
            duplicates[row['partition']] += 1
            continue
        matched_rows.append(row)
    assert len({normalize(r['masked_text']) for r in matched_rows}) == len(matched_rows)
    campaigns = defaultdict(set)
    for row in matched_rows:
        campaign = (row['campaign_id'] or '').strip()
        if campaign:
            campaigns[campaign].add(row['partition'])
    assert all(len(partitions) == 1 for partitions in campaigns.values())
    OUTPUT.mkdir(parents=True, exist_ok=True)
    matched_path = OUTPUT / 'matched-vcdb.csv'
    with matched_path.open('w', encoding='utf-8', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames + ['masked_text'])
        writer.writeheader()
        writer.writerows(matched_rows)
    report = {
        'masking_version': MASKING_VERSION,
        'source_sha256': source_hash,
        'source_rows': len(rows),
        'matched_rows': len(matched_rows),
        'original_distribution': original_distribution,
        'matched_distribution': distribution(matched_rows),
        'changed_by_partition': dict(changed),
        'removed_short': dict(short),
        'removed_duplicates': dict(duplicates),
        'train_rule_hits': dict(train_rule_hits),
        'matched_sha256': hashlib.sha256(matched_path.read_bytes()).hexdigest(),
        'production_eligible': False,
        'verified_intake_pairs': 0,
    }
    report_path = OUTPUT / 'preparation-report.json'
    report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    print(f'\n{matched_path}\n{report_path}\nDataset preparation: PASS')


if __name__ == '__main__':
    main()
