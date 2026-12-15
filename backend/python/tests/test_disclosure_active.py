import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from cyberguard_ai.config import Settings
from cyberguard_ai.disclosure import pipeline
from cyberguard_ai.disclosure.research_service import create_app
from cyberguard_ai.schemas import Assessment, Brief, ExperimentalDisclosure, IncidentContext, Triage
from cyberguard_ai.worker import execute_claim
from cyberguard_ai.db import Claim
from cyberguard_ai import models, api

TOKEN = 'A' * 43
PREDICTION = dict(research_only=True, production_eligible=False, verified_intake_pairs=0,
    model='answerdotai/ModernBERT-large', revision='45bb4654a4d5aaff24dd11d4781fa46d39bf8c13',
    format='cyberguard-research-deep-plus-v1', rank=0, seed=42, yes_score=.85,
    historical_validation_threshold=.7, experimental_label='Yes', weights_sha256='a'*64)
CTX = IncidentContext(job_id=uuid4(), incident_id=uuid4(), incident_revision=1,
                      title='Synthetic fixture', description='A synthetic disclosure report')
CFG = Settings('db','http://go','secret',disclosure_enabled=True,
    disclosure_backend='modernbert', disclosure_research_url='http://172.18.0.1:18091',
    disclosure_research_token=TOKEN)


def test_authenticated_service():
    with TestClient(create_app(lambda: SimpleNamespace(predict=lambda text: PREDICTION), token=TOKEN)) as client:
        body = {'text': 'synthetic input'}
        assert client.post('/predict', json=body).status_code == 401
        assert client.post('/predict', json=body, headers={'Authorization':'Bearer wrong'}).status_code == 401
        assert client.post('/predict', json=body, headers={'Authorization':'Bearer '+TOKEN}).json() == PREDICTION


@pytest.mark.parametrize('variant,changes,status,reason,expected', [
    ('deep-plus',{},200,None,'experimental'),
    ('lora',dict(format='cyberguard-research-qv-v1',rank=16),200,None,'experimental'),
    ('lora',{},200,None,'not_scored'),
    ('deep-plus',dict(seed=43),200,None,'not_scored'),
    ('deep-plus',dict(weights_sha256='broken'),200,None,'not_scored'),
    ('deep-plus',dict(production_eligible=True),200,None,'not_scored'),
    ('deep-plus',dict(experimental_label='Potentially'),200,None,'not_scored'),
    ('deep-plus',{},503,None,'not_scored'),
    ('deep-plus',{},200,'outside_scope','not_scored'),
])
def test_active_replaces_legacy(monkeypatch,variant,changes,status,reason,expected):
    monkeypatch.setattr(pipeline,'screen',AsyncMock(return_value=SimpleNamespace(reason=lambda _:reason)))
    monkeypatch.setattr(pipeline.Classifier,'load',lambda _:pytest.fail('Legacy must not load'))
    calls=[]
    def handler(req):
        calls.append(req)
        assert req.headers['Authorization']=='Bearer '+TOKEN
        assert json.loads(req.content)=={'text':CTX.description}
        return httpx.Response(status,json={**PREDICTION,**changes})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await pipeline.assess(CTX,Triage(model='kev'),replace(CFG,disclosure_research_variant=variant),client)
    d=asyncio.run(run())
    assert d.label==expected and d.risk_level=='R0' and d.measures==[]
    assert len(calls)==(0 if reason else 1)
    if expected=='experimental':
        assert isinstance(d,ExperimentalDisclosure) and d.weights_sha256=='a'*64
        assert 'priority' not in d.model_dump() and not d.production_eligible
    else:
        assert d.reason==(reason or 'model_unavailable')


def test_config_fail_closed(monkeypatch):
    for key,value in {'AI_DATABASE_URL':'db','AI_INTERNAL_TOKEN':'secret','AI_DISCLOSURE_ENABLED':'true',
                      'AI_DISCLOSURE_BACKEND':'modernbert','AI_DISCLOSURE_RESEARCH_URL':CFG.disclosure_research_url,
                      'AI_DISCLOSURE_RESEARCH_TOKEN':TOKEN}.items():
        monkeypatch.setenv(key,value)
    assert Settings.from_env().disclosure_backend=='modernbert'
    for key,value in [('AI_DISCLOSURE_RESEARCH_TOKEN',''),('AI_MODE','fake'),('AI_REQUIRE_TLS','true'),
                      ('AI_DISCLOSURE_RESEARCH_URL','http://example.org:18091'),('AI_DISCLOSURE_ENABLED','false')]:
        with monkeypatch.context() as m:
            m.setenv(key,value)
            with pytest.raises(ValueError): Settings.from_env()


def test_worker_serializes_and_api_returns_experimental(monkeypatch):
    # Real worker, pipeline and API with mock storage and model HTTP. Not a real DB test.
    monkeypatch.setattr(models,'kev_triage',AsyncMock(return_value=Triage(model='kev')))
    monkeypatch.setattr(models,'llm_brief',AsyncMock(return_value=Brief(summary='Fixture',reported_facts=[],unknowns=[],follow_up_questions=[],suggested_steps=[])))
    monkeypatch.setattr(pipeline,'screen',AsyncMock(return_value=SimpleNamespace(reason=lambda _:None)))
    class Store:
        saved=None
        def finish(self,job,token,data,source):
            self.saved=data; assert source=='kev_llm'; return True
        def status(self,incident): return {'status':'completed'}
        def result(self,incident): return {'assessment':self.saved,'source_kind':'kev_llm','created_at':datetime.now(UTC)}
    store=Store()
    def handler(req):
        if req.url.host=='go': return httpx.Response(200,json=CTX.model_dump(mode='json'))
        return httpx.Response(200,json=PREDICTION)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await execute_claim(Claim(CTX.job_id,CTX.incident_id,1,uuid4()),CFG,store,client)
    assert asyncio.run(run())
    parsed=Assessment.model_validate(store.saved)
    assert parsed.disclosure.label=='experimental'
    monkeypatch.setattr(api,'authorize_analyst',AsyncMock(return_value=200))
    with TestClient(api.create_app(CFG,store)) as client:
        response=client.get(f'/incidents/{CTX.incident_id}/assessment')
        assert response.status_code==200
        assert response.json()['result']['assessment']['disclosure']==store.saved['disclosure']
    monkeypatch.setattr(api,'authorize_analyst',AsyncMock(return_value=403))
    with TestClient(api.create_app(CFG,store)) as client:
        assert client.get(f'/incidents/{CTX.incident_id}/assessment').status_code==403
