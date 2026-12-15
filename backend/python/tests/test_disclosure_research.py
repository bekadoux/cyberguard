import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from cyberguard_ai.config import Settings
from cyberguard_ai.disclosure import pipeline
from cyberguard_ai.disclosure.research_client import valid_prediction
from cyberguard_ai.disclosure.research_service import create_app
from cyberguard_ai.schemas import IncidentContext, Triage


PREDICTION = dict(research_only=True, production_eligible=False, verified_intake_pairs=0,
    model='answerdotai/ModernBERT-large', revision='45bb4654a4d5aaff24dd11d4781fa46d39bf8c13',
    format='cyberguard-research-deep-plus-v1', rank=0, seed=42, yes_score=.85,
    historical_validation_threshold=.7, experimental_label='Yes')


def test_service():
    with TestClient(create_app(lambda: SimpleNamespace(predict=lambda text: PREDICTION))) as client:
        assert client.get('/readyz').json()['ready'] is True
        assert valid_prediction(client.post('/predict', json={'text':'synthetic report'}).json())
        bad = client.post('/predict', json={'text':'private sample', 'extra':True})
        assert bad.status_code == 422 and 'private sample' not in bad.text
        assert client.post('/predict', json={'text':'   '}).status_code == 422


@pytest.mark.parametrize('change', [dict(production_eligible=True), dict(yes_score=float('nan')),
                                    dict(experimental_label='Potentially'), dict(rank=True)])
def test_reject_invalid_prediction(change):
    assert not valid_prediction({**PREDICTION, **change})


@pytest.mark.parametrize('mode,enabled,url,reason,status,expected_calls', [
    ('models',True,'http://research',None,200,1),
    ('models',True,'http://research',None,503,1),
    ('models',True,'http://research','outside_scope',200,0),
    ('models',True,'',None,200,0),
    ('fake',True,'http://research',None,200,0),
    ('models',False,'http://research',None,200,0),
])
def test_pipeline_shadow_does_not_change_assessment(monkeypatch, mode, enabled, url, reason, status, expected_calls):
    cfg = Settings('db','http://go','secret',mode=mode,disclosure_enabled=enabled,disclosure_research_url=url)
    screen = AsyncMock(return_value=SimpleNamespace(reason=lambda threshold: reason,
                scores={'files_encrypted':0, 'unauthorized_access':0}))
    monkeypatch.setattr(pipeline,'screen',screen)
    calls=[]
    def handler(req):
        calls.append(req)
        assert req.url.path == '/predict'
        return httpx.Response(status,json=PREDICTION)
    monkeypatch.setattr(pipeline.Classifier,'load',lambda path: SimpleNamespace(score=lambda text: .42, threshold=.5, high_threshold=.9, version='genuine-fixture'))
    ctx=IncidentContext(job_id=uuid4(),incident_id=uuid4(),incident_revision=1,title='fixture',description='synthetic report')
    triage=Triage(model='fixture')
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            actual=await pipeline.assess(ctx,triage,cfg,http)
            expected=await pipeline.assess(ctx,triage,replace(cfg,disclosure_research_url=''),http)
            assert actual == expected
    asyncio.run(run())
    assert len(calls)==expected_calls


def test_missing_genuine_model_still_not_scored(monkeypatch):
    cfg=Settings('db','http://go','secret',disclosure_enabled=True,disclosure_research_url='http://research')
    monkeypatch.setattr(pipeline,'screen',AsyncMock(return_value=SimpleNamespace(reason=lambda threshold:None)))
    def missing(path): raise FileNotFoundError()
    monkeypatch.setattr(pipeline.Classifier,'load',missing)
    ctx=IncidentContext(job_id=uuid4(),incident_id=uuid4(),incident_revision=1,title='fixture',description='synthetic report')
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,json=PREDICTION))) as http:
            result=await pipeline.assess(ctx,Triage(model='fixture'),cfg,http)
            assert result.label=='not_scored' and result.reason=='model_unavailable' and not result.measures
    asyncio.run(run())
