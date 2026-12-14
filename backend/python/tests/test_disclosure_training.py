"""Small synthetic fixtures test mechanics, not real predictive quality."""
import importlib.util
import json
from pathlib import Path

import pytest

from cyberguard_ai.disclosure.classifier import Classifier

spec=importlib.util.spec_from_file_location('train_disclosure',Path(__file__).resolve().parents[3]/'scripts/train-disclosure.py')
training=importlib.util.module_from_spec(spec);spec.loader.exec_module(training)


def fixture_rows():
    return [dict(incident_id=f'{year}-{i}',year=year,intake_year=year,outcome_year=year,campaign_id='',
                 y=i%2,disclosure_status='Yes' if i%2 else 'Potentially',language='en',
                 intake_text=('I sent a file to wrong recipient' if i%2 else 'I noticed a suspicious login attempt')+f' example {year}-{i}')
            for year in (2020,2021,2022) for i in range(40)]


def test_temporal_campaign_and_minimum():
    rows=fixture_rows(); rows[0]['campaign_id']=rows[-1]['campaign_id']='cross'
    partitions, excluded=training.split(rows,2020,2021)
    assert excluded=={'cross_boundary_campaign':2}
    assert [len(p) for p in partitions]==[39,40,39]
    pytest.importorskip('sklearn')
    with pytest.raises(ValueError,match='1000'):training.train(rows,2020,2021)


def test_two_algorithms_synthetic_only(tmp_path):
    pytest.importorskip('sklearn')
    report,artifact,parts=training.train(fixture_rows(),2020,2021,fixture=True)
    assert len(report['models'])==2 and report['export_blocked']
    assert report['always_yes_test']['accuracy']==.5
    assert artifact['data_kind']=='synthetic_fixture'
    p=tmp_path/'model.json';p.write_text(json.dumps(artifact))
    with pytest.raises(ValueError):Classifier.load(str(p))
    # Compare pure JSON runtime to validation-selected sklearn model on fixture inputs.
    if artifact['high_threshold'] is not None:
        model=Classifier(artifact['version'],artifact['threshold'],artifact['high_threshold'],artifact['intercept'],artifact['weights'])
        assert model.score(parts[2][1]['intake_text']) > model.score(parts[2][0]['intake_text'])


def test_reviewed_input_audit_rejects_bad_rows(tmp_path):
    import csv
    base = dict(incident_id='a',incident_year='2020',campaign_id='',intake_text='My work laptop was stolen today.',
                disclosure_status='Potentially',intake_at='2020-01-01T10:00:00+00:00',outcome_at='2020-01-02T10:00:00+00:00',
                intake_source='fixture-ticket',outcome_source='fixture-outcome',reviewer='test',provenance='independent_intake',
                review_status='approved',language='en')
    # Metadata is simulated to exercise the audit; no genuine source is claimed.
    rows=[base,dict(base,incident_id='b',intake_text='I noticed a very unusual login.',review_status='pending'),
          dict(base,incident_id='c',intake_text='I received a suspicious attachment.',outcome_at='2019-01-01T00:00:00+00:00'),
          dict(base,incident_id='d',intake_text='Someone took a work mobile phone.',provenance='synthetic_fixture'),
          dict(base,incident_id='e',intake_text='I sent my work file to a wrong address.',provenance='vcdb_linked_intake')]
    p=tmp_path/'audit.csv'
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=sorted(training.FIELDS));w.writeheader();w.writerows(rows)
    accepted,report=training.reviewed_rows(p)
    assert len(accepted)==1
    assert report['excluded']=={'unverified_provenance':1,'intake_not_before_outcome':1,'invalid_provenance':1,'vcdb_cohort_required':1}


def test_historical_mode_report_only(tmp_path, monkeypatch):
    import csv
    import sys
    pytest.importorskip('sklearn')
    source = tmp_path / 'historical.csv'
    fields = ['incident_id','incident_year','campaign_id','historical_text',
              'disclosure_status','partition','data_kind']
    with source.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for year, part in zip((2020,2021,2022), ('train','validation','test')):
            for i in range(340):
                w.writerow(dict(incident_id=f'{year}-{i}', incident_year=year, campaign_id='',
                    historical_text=('Confirmed exposure in report' if i%2 else 'Possible exposure reported')+f' {year}-{i}',
                    disclosure_status='Yes' if i%2 else 'Potentially', partition=part, data_kind='historical_vcdb'))
    rows = training.historical_rows(source,2020,2021)
    assert all('intake_year' not in r and 'outcome_year' not in r for r in rows)
    report, artifact, parts = training.train(rows,2020,2021,historical=True)
    assert [len(p) for p in parts] == [340,340,340]
    assert report['data_kind'] == artifact['data_kind'] == 'historical_vcdb'
    assert report['export_blocked'] and not report['production_eligible']
    assert report['verified_intake_pairs'] == 0
    assert all(not m['test_by_language'] for m in report['models'].values())
    path = tmp_path / 'rejected.json'
    path.write_text(json.dumps(artifact))
    with pytest.raises(ValueError,match='non-genuine'): Classifier.load(str(path))
    out = tmp_path / 'results'
    monkeypatch.setattr(sys,'argv',['train-disclosure.py','train-historical',str(source),
        '--train-end','2020','--validation-end','2021','--output-dir',str(out)])
    assert training.main() == 0
    assert {p.name for p in out.iterdir()} == {'report.json','partitions.csv'}
    with pytest.raises(ValueError,match='Invalid historical record'):
        training.historical_rows(source,2021,2022)
