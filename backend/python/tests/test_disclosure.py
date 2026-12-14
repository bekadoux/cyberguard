import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from cyberguard_ai.schemas import Assessment, ScoredDisclosure

TEXT_CASES = Path(__file__).resolve().parents[3] / 'api/testdata/disclosure-text.json'


@pytest.fixture
def scored() -> dict:
    return {
        'label': 'possible',
        'model_version': 'fixture',
        'score': 0.42,
        'credentials_entered': False,
        'risk_level': 'R1',
        'priority': 'P3',
        'cost_ceiling': 'low',
        'response_target': 'today',
        'measures': [
            {
                'id': 'M06',
                'type': 'investigation',
                'title': 'Preserve evidence',
                'time': 'minutes',
                'cost': 'low',
                'reason': 'Evidence may be lost',
            }
        ],
    }


@pytest.mark.parametrize('case', json.loads(TEXT_CASES.read_text(encoding='utf-8')))
@pytest.mark.parametrize(
    'field', ['model_version', 'response_target', 'title', 'time', 'reason']
)
def test_disclosure_text_contract(scored: dict, case: dict, field: str) -> None:
    target = scored if field in scored else scored['measures'][0]
    target[field] = case['text']
    if case['valid']:
        saved = ScoredDisclosure.model_validate(scored).model_dump(mode='json')
        assert (saved if field in saved else saved['measures'][0])[field] == case['text']
    else:
        with pytest.raises(ValidationError):
            ScoredDisclosure.model_validate(scored)


def test_legacy_and_screened_assessments(scored: dict) -> None:
    base = {
        'triage': {'model': 'fixture'},
        'brief': {
            'summary': 'Fixture',
            'reported_facts': [],
            'unknowns': [],
            'follow_up_questions': [],
            'suggested_steps': [],
        },
    }
    assert 'disclosure' not in Assessment.model_validate(base).model_dump(mode='json')
    skipped = {'label': 'not_scored', 'reason': 'outside_scope'}
    saved = Assessment.model_validate({**base, 'disclosure': skipped}).model_dump(
        mode='json'
    )
    assert saved['disclosure']['measures'] == []
    with pytest.raises(ValidationError):
        Assessment.model_validate({**base, 'disclosure': {**skipped, 'score': 0.1}})
    saved = Assessment.model_validate({**base, 'disclosure': scored}).model_dump(
        mode='json'
    )
    assert saved['disclosure']['schema_version'] == '1.0'
    assert saved['disclosure']['score'] == 0.42
    with pytest.raises(ValidationError):
        Assessment.model_validate({**base, 'disclosure': {**scored, 'score': 1.01}})
