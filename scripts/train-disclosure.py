#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = ["scikit-learn==1.8.0", "pyarrow==21.0.0"]
# ///
"""Train reviewed intake models; historical VCDB experiments are report-only."""
import argparse
import csv
import hashlib
import json
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/python'))
from cyberguard_ai.disclosure.classifier import Classifier, MAX_FEATURES, MAX_TEXT, features, normalize

SHA = '3bfcd37008d3c0e6c9f5681c94f74c10ab7357df45c6296e40a9d67a13f12099'
FIELDS = {'incident_id', 'incident_year', 'campaign_id', 'intake_text', 'disclosure_status',
          'intake_at', 'outcome_at', 'intake_source', 'outcome_source', 'reviewer',
          'provenance', 'review_status', 'language'}


def audit_archive(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
        raise ValueError('Pinned VCDB archive checksum mismatch')
    with zipfile.ZipFile(path) as archive:
        records = json.loads(archive.read('vcdb_1-of-1.json'))
    fields = Counter()
    for row in records:
        for k, v in row.items():
            if isinstance(v, str) and v.strip():
                fields[k] += 1
    return {'source': 'pinned VCDB raw archive', 'raw_records': len(records),
            'nonempty_top_level_text_fields': dict(fields),
            'verified_intake_pairs': 0,
            'note': 'Field presence is not intake provenance; summaries and references are not accepted automatically.'}


def parse_date(text):
    dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('timezone required')
    return dt


def reviewed_rows(path, cohort_path=None, fixture=False):
    cohort = None
    if cohort_path is not None:
        import pyarrow.parquet as pq
        cohort = {r['incident_id']: r for r in pq.read_table(cohort_path).to_pylist()}
    accepted, exclusions = [], Counter()
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not FIELDS <= set(reader.fieldnames or []):
            raise ValueError('Missing required CSV columns: ' + ', '.join(sorted(FIELDS - set(reader.fieldnames or []))))
        rows = list(reader)
    ids = Counter((r['incident_id'] or '').strip() for r in rows)
    texts = Counter(normalize(r['intake_text'] or '') for r in rows)
    for row in rows:
        row = {k: (v or '').strip() for k, v in row.items() if isinstance(k, str)}
        try:
            if not row['incident_id'] or ids[row['incident_id']] != 1:
                raise ValueError('duplicate_or_missing_id')
            if texts[normalize(row['intake_text'])] != 1:
                raise ValueError('duplicate_text')
            if row['disclosure_status'] not in ('Yes', 'Potentially'):
                raise ValueError('invalid_label')
            if not 20 <= len(row['intake_text']) <= MAX_TEXT:
                raise ValueError('unusable_text_length')
            if row['review_status'] != 'approved' or not all(row[k] for k in ('reviewer','intake_source','outcome_source','language')):
                raise ValueError('unverified_provenance')
            if row['provenance'] not in (('synthetic_fixture',) if fixture else ('vcdb_linked_intake', 'independent_intake')):
                raise ValueError('invalid_provenance')
            intake, outcome = parse_date(row['intake_at']), parse_date(row['outcome_at'])
            if intake >= outcome:
                raise ValueError('intake_not_before_outcome')
            year = int(row['incident_year'])
            if not 1900 <= year <= intake.year:
                raise ValueError('invalid_year')
            if row['provenance'] == 'vcdb_linked_intake':
                if cohort is None:
                    raise ValueError('vcdb_cohort_required')
                match = cohort.get(row['incident_id'])
                if not match or (match['disclosure_status'], match['incident_year'], match['campaign_id'] or '') != (row['disclosure_status'], year, row['campaign_id']):
                    raise ValueError('vcdb_cohort_mismatch')
            # Outcome-related text cannot reliably be detected by regex. Approval is manual.
            row['year'] = year
            row['intake_year'] = intake.year
            row['outcome_year'] = outcome.year
            row['y'] = int(row['disclosure_status'] == 'Yes')
            accepted.append(row)
        except (ValueError, TypeError) as exc:
            reason = str(exc)
            exclusions[reason if reason.isidentifier() else 'invalid_metadata'] += 1
    return accepted, {'submitted': len(rows), 'accepted': len(accepted), 'excluded': dict(exclusions),
                      'labels': dict(Counter(r['disclosure_status'] for r in accepted)),
                      'languages': dict(Counter(r['language'] for r in accepted))}


def historical_rows(path, train_end, validation_end):
    """Read historical summaries without inventing intake or outcome provenance."""
    required = {'incident_id', 'incident_year', 'campaign_id', 'historical_text',
                'disclosure_status', 'partition', 'data_kind'}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if set(reader.fieldnames or []) != required:
            raise ValueError('Expected exact historical CSV columns')
        rows = list(reader)
    ids, texts = set(), set()
    accepted = []
    for r in rows:
        text = r['historical_text'] or ''
        ident = (r['incident_id'] or '').strip()
        norm = normalize(text)
        year = int(r['incident_year'])
        expected = 'train' if year <= train_end else 'validation' if year <= validation_end else 'test'
        if (r['data_kind'] != 'historical_vcdb' or r['partition'] != expected
                or r['disclosure_status'] not in ('Yes', 'Potentially')
                or not 1900 <= year <= datetime.now().year
                or not 20 <= len(text.strip()) <= MAX_TEXT
                or not ident or ident in ids or norm in texts):
            raise ValueError(f'Invalid historical record: {ident}')
        ids.add(ident)
        texts.add(norm)
        accepted.append(dict(incident_id=ident, year=year, campaign_id=(r['campaign_id'] or '').strip(),
                             historical_text=text.strip(), disclosure_status=r['disclosure_status'],
                             language='unverified', y=int(r['disclosure_status'] == 'Yes')))
    return accepted


def split(rows, train_end, validation_end, *, historical=False):
    # Strict incident-year holdout. Also exclude records whose intake happens after their split.
    if train_end >= validation_end:
        raise ValueError('train_end must precede validation_end')
    def partition(r):
        return 0 if r['year'] <= train_end else 1 if r['year'] <= validation_end else 2
    groups = defaultdict(set)
    for r in rows:
        if r['campaign_id']:
            groups[r['campaign_id']].add(partition(r))
    crossing = {k for k, v in groups.items() if len(v) > 1}
    partitions = [[], [], []]
    excluded = Counter()
    for r in rows:
        i = partition(r)
        if r['campaign_id'] in crossing:
            excluded['cross_boundary_campaign'] += 1
        elif not historical and ((i == 0 and max(r['intake_year'], r['outcome_year']) > train_end) or (i == 1 and max(r['intake_year'], r['outcome_year']) > validation_end)):
            excluded['late_intake_or_outcome'] += 1
        else:
            partitions[i].append(r)
    if any({r['y'] for r in p} != {0, 1} for p in partitions):
        raise ValueError('Each chronological partition must contain both labels; review boundaries before training')
    return partitions, dict(excluded)


def metrics(y, pred, scores=None):
    from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score, brier_score_loss
    result = {'accuracy': accuracy_score(y,pred), 'macro_f1': f1_score(y,pred,average='macro',zero_division=0),
              'confusion_matrix_order': ['Potentially','Yes'], 'confusion_matrix': confusion_matrix(y,pred,labels=[0,1]).tolist(),
              'potentially_precision': precision_score(y,pred,pos_label=0,zero_division=0),
              'potentially_recall': recall_score(y,pred,pos_label=0,zero_division=0)}
    if scores is not None:
        result['brier_score'] = brier_score_loss(y,scores)
    return result


def thresholds(y, scores):
    import numpy as np
    from sklearn.metrics import f1_score
    # Fixed validation grid, deterministic tie break near 0.5. No test tuning.
    candidates = np.arange(1,100)/100
    t = float(max(candidates, key=lambda x: (f1_score(y,scores>=x,average='macro',zero_division=0),-abs(x-.5),-x)))
    high = None
    for candidate in candidates:
        selected = scores >= candidate
        if candidate > t and selected.sum() >= 10 and y[selected].mean() >= .90:
            high = float(candidate)
            break
    return t, high


def train(rows, train_end, validation_end, fixture=False, *, historical=False):
    import numpy as np
    import sklearn
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.feature_extraction.text import TfidfTransformer
    from sklearn.linear_model import LogisticRegression
    from sklearn.naive_bayes import MultinomialNB
    if historical and fixture:
        raise ValueError('Historical and synthetic modes are mutually exclusive')
    text_key = 'historical_text' if historical else 'intake_text'
    partitions, excluded = split(rows, train_end, validation_end, historical=historical)
    if not fixture and sum(map(len, partitions)) < 1000:
        raise ValueError('Fewer than 1000 usable pairs after split exclusions')
    # Learn vocabulary/IDF exclusively on train. Bound vocabulary to keep worker lightweight.
    counts = Counter()
    for r in partitions[0]:
        counts.update(features(r[text_key]).keys())
    vocab = set(k for k,n in sorted(counts.items(), key=lambda p:(-p[1],p[0]))[:MAX_FEATURES] if n >= 2)
    def bags(p):
        return [{k:v for k,v in features(r[text_key]).items() if k in vocab} for r in p]
    vec = DictVectorizer()
    tfidf = TfidfTransformer()
    Xtrain = tfidf.fit_transform(vec.fit_transform(bags(partitions[0])))
    Xval, Xtest = [tfidf.transform(vec.transform(bags(p))) for p in partitions[1:]]
    ys = [np.array([r['y'] for r in p]) for p in partitions]
    models = {'logistic_regression': LogisticRegression(max_iter=1000, random_state=42),
              'multinomial_naive_bayes': MultinomialNB(alpha=1.0)}
    report = {'data_kind':'historical_vcdb' if historical else 'synthetic_fixture' if fixture else 'genuine_intake', 'sklearn_version':sklearn.__version__,
              'train_end':train_end,'validation_end':validation_end, 'split_exclusions':excluded,
              'partitions':{name:{'count':len(p),'labels':dict(Counter(r['disclosure_status'] for r in p)),
                                  'years':sorted({r['year'] for r in p})} for name,p in zip(('train','validation','test'),partitions)},
              'zero_vocabulary_rows':{name:int((matrix.getnnz(axis=1)==0).sum()) for name,matrix in zip(('train','validation','test'),(Xtrain,Xval,Xtest))},
              'models':{},'always_yes_test':metrics(ys[2],np.ones_like(ys[2]))}
    results = {}
    for name, model in models.items():
        model.fit(Xtrain,ys[0])
        val = model.predict_proba(Xval)[:,1]
        t, high = thresholds(ys[1],val)
        report['models'][name] = {'threshold':t,'high_threshold':high,'validation':metrics(ys[1],val>=t,val),
                                  'validation_high_count':int((val>=high).sum()) if high is not None else 0,
                                  'validation_high_precision':float(ys[1][val>=high].mean()) if high is not None else None}
        results[name] = (model,t,high)
    winner = max(models, key=lambda name: report['models'][name]['validation']['macro_f1'])
    report['selected_by_validation_macro_f1'] = winner
    # Freeze selection/thresholds before evaluating either candidate on the held-out test.
    for name,(model,t,high) in results.items():
        scores = model.predict_proba(Xtest)[:,1]
        report['models'][name]['test'] = metrics(ys[2],scores>=t,scores)
        report['models'][name]['test_high_count'] = int((scores>=high).sum()) if high is not None else 0
        report['models'][name]['test_high_precision'] = float(ys[2][scores>=high].mean()) if high is not None and (scores>=high).any() else None
        report['models'][name]['test_by_language'] = {lang:metrics(ys[2][mask],scores[mask]>=t,scores[mask])
            for lang in sorted({r['language'] for r in partitions[2]})
            if lang != 'unverified' and (mask := np.array([r['language']==lang for r in partitions[2]])).sum() >= 10 and len(set(ys[2][mask]))==2}
    model,t,high = results[winner]
    coef, intercept = ((model.coef_[0],model.intercept_[0]) if winner=='logistic_regression' else
                       (model.feature_log_prob_[1]-model.feature_log_prob_[0],model.class_log_prior_[1]-model.class_log_prior_[0]))
    artifact = {'format':'cg-char-tfidf-linear-v1','data_kind':report['data_kind'],'threshold':t,'high_threshold':high,
                'intercept':float(intercept),'weights':{k:[float(i),float(c)] for k,i,c in zip(vec.get_feature_names_out(),tfidf.idf_,coef)}}
    artifact['version'] = winner+'-'+hashlib.sha256(json.dumps(artifact,sort_keys=True).encode()).hexdigest()[:16]
    # Verify exported coefficients and independent stdlib runtime against sklearn.
    if high is not None:
        runtime = Classifier(artifact['version'],t,high,float(intercept),artifact['weights'])
        errors = [abs(runtime_score - float(expected)) for r,expected in zip(partitions[1],model.predict_proba(Xval)[:,1])
                  if (runtime_score := runtime.score(r[text_key])) is not None]
        report['runtime_validation_max_abs_error'] = max(errors,default=None)
        if errors and max(errors)>1e-8:
            raise ValueError('Export/runtime parity check failed')
    report['artifact_version'] = artifact['version']
    report['deployment_review_required'] = True
    # Report classifier metrics for every eligible record (including zero vectors).
    # Runtime abstains on zero vectors; report that coverage separately and block
    # candidate export until it matches the evaluated coverage.
    report['export_blocked'] = (historical or fixture or high is None or any(report['zero_vocabulary_rows'].values())
        or report['models'][winner]['validation']['macro_f1'] <= metrics(ys[1],np.ones_like(ys[1]))['macro_f1'])
    if historical:
        report['production_eligible'] = False
        report['verified_intake_pairs'] = 0
        report['limitations'] = [
            'Historical summaries can contain investigation outcomes and label-revealing language.',
            'Incident year is not the time when text or outcome became available; temporal leakage is possible.',
            'Missing campaign IDs and near-duplicate narratives may leave related cases across partitions.',
            'Language provenance is unverified; no language-specific intake performance is claimed.',
            'Scores and thresholds are experimental, not validated probabilities or deployment settings.',
        ]
    return report, artifact, partitions


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command',required=True)
    raw = sub.add_parser('audit-vcdb'); raw.add_argument('archive',type=Path)
    for command in ('audit','train'):
        cmd = sub.add_parser(command); cmd.add_argument('csv',type=Path); cmd.add_argument('--cohort',type=Path)
        if command=='train':
            cmd.add_argument('--train-end',type=int,required=True); cmd.add_argument('--validation-end',type=int,required=True)
            cmd.add_argument('--output-dir',type=Path,required=True)
    hist = sub.add_parser('train-historical', help='Report-only historical VCDB experiment')
    hist.add_argument('csv',type=Path)
    hist.add_argument('--train-end',type=int,required=True)
    hist.add_argument('--validation-end',type=int,required=True)
    hist.add_argument('--output-dir',type=Path,required=True)
    args = p.parse_args()
    if args.command=='audit-vcdb':
        print(json.dumps(audit_archive(args.archive),indent=2)); return 0
    historical = args.command == 'train-historical'
    if historical:
        rows = historical_rows(args.csv,args.train_end,args.validation_end)
        audit = {'submitted':len(rows),'accepted_historical':len(rows),'verified_intake_pairs':0}
    else:
        rows,audit = reviewed_rows(args.csv,args.cohort)
    print(json.dumps(audit,indent=2))
    if len(rows)<1000:
        print('BLOCKED: fewer than 1000 eligible rows for this experiment',file=sys.stderr); return 2
    if args.command=='audit': return 0
    if args.output_dir.exists():
        raise ValueError('Choose a new output directory; do not overwrite an existing experiment')
    report,artifact,parts = train(rows,args.train_end,args.validation_end,historical=historical)
    report['audit'] = audit
    report['input_sha256'] = hashlib.sha256(args.csv.read_bytes()).hexdigest()
    args.output_dir.mkdir(parents=True)
    (args.output_dir/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    # Manifest uses IDs only, no report narratives.
    with (args.output_dir/'partitions.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f); w.writerow(['incident_id','partition'])
        for name,part in zip(('train','validation','test'),parts):
            w.writerows((r['incident_id'],name) for r in part)
    if historical:
        print('Historical experiment completed. No model exported; production eligibility: NO.')
        print(json.dumps(report,indent=2))
        return 0
    if report['export_blocked']:
        print('BLOCKED: validation criteria not met; no model exported',file=sys.stderr); return 2
    (args.output_dir/'candidate-model.json').write_text(json.dumps(artifact,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    print('Candidate exported; review held-out metrics and gates before enabling worker.')
    return 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError,OSError) as exc:
        print(f'BLOCKED: {exc}',file=sys.stderr); sys.exit(2)
