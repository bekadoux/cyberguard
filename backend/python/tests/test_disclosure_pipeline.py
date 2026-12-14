import asyncio
import json
from uuid import uuid4

import httpx
import pytest

from cyberguard_ai.config import Settings
from cyberguard_ai.schemas import IncidentContext, Triage
from cyberguard_ai.disclosure.classifier import Classifier
from cyberguard_ai.disclosure.pipeline import assess
from cyberguard_ai.disclosure.prescriptive import stage_one
from cyberguard_ai.disclosure.screening import QUESTIONS


@pytest.mark.parametrize('score,category,impact,signals,risk,priority,ids',[
    (.93,'phishing',2,{'credentials_entered':True},'R3','P1',['M06','M07','M01','M05','M08']),
    (.71,'data_exposure',1,{},'R2','P2',['M06','M07','M02','M08']),
    (.42,'lost_device',None,{},'R1','P3',['M06','M07','M04']),
    (.88,'malware',3,{'files_encrypted':True},'R3','P1',['M06','M07','M03','M08','M09']),
    (.42,'malware',0,{},'R1','P4',['M06','M07']),
    (.5,None,1.1,{'unauthorized_access':True},'R3','P1',['M06','M07','M08']),
])
def test_rules(score,category,impact,signals,risk,priority,ids):
    d=stage_one(score,.5,.9,'test',Triage(model='test',suggested_category=category,potential_impact=impact),signals)
    assert (d.risk_level,d.priority,[m.id for m in d.measures])==(risk,priority,ids)
    assert d.credentials_entered == signals.get('credentials_entered',False)


def run(tmp_path, overrides=None, enabled=True, bad=False, missing=False):
    artifact={'format':'cg-char-tfidf-linear-v1','data_kind':'genuine_intake','threshold':.5,
              'high_threshold':.9,'version':'test-fixture','intercept':0,'weights':{'lap':[1,1]}}
    path=tmp_path/'model.json'
    if not missing: path.write_text(json.dumps(artifact))
    cfg=Settings(database_url='',go_base_url='',internal_token='',disclosure_enabled=enabled,disclosure_model_path=str(path))
    ctx=IncidentContext(job_id=uuid4(),incident_id=uuid4(),incident_revision=1,title='Lost laptop',description='My laptop is missing.')
    def handler(req):
        assert enabled
        if bad: return httpx.Response(503)
        body=json.loads(req.content)
        assert set(body['questions'])==set(QUESTIONS)
        assert body['state']=={'description':ctx.description}
        scores={k:.95 for k in QUESTIONS}; scores.update(overrides or {})
        return httpx.Response(200,json={'answers':{k:{'noul':v} for k,v in scores.items()}})
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await assess(ctx,Triage(model='kev',suggested_category='lost_device'),cfg,client)
    return asyncio.run(go())


@pytest.mark.parametrize('key,reason',[('usable','insufficient_information'),('attention','attention'),('exposure','outside_scope')])
def test_skips(tmp_path,key,reason):
    d=run(tmp_path,{key:.1}); assert d.reason==reason and d.measures==[]


def test_enabled_and_disabled(tmp_path):
    assert run(tmp_path,enabled=False) is None
    assert run(tmp_path).label=='likely'
    assert run(tmp_path,bad=True).reason=='model_unavailable'
    assert run(tmp_path,missing=True,bad=True).reason=='model_unavailable'


def test_reject_synthetic_artifact(tmp_path):
    p=tmp_path/'bad.json';p.write_text(json.dumps({'format':'cg-char-tfidf-linear-v1','data_kind':'synthetic_fixture'}))
    with pytest.raises(ValueError): Classifier.load(str(p))


def test_model_missing_after_pass(tmp_path):
    assert run(tmp_path,missing=True).reason=='model_unavailable'


@pytest.mark.parametrize('answer,expected',[("M06 preserves logs.","M06 preserves logs."),("M18 is necessary.",None)])
def test_explanation_does_not_change_measures(answer,expected):
    from cyberguard_ai.disclosure.explanation import explain
    cfg=Settings(database_url='',go_base_url='',internal_token='')
    ctx=IncidentContext(job_id=uuid4(),incident_id=uuid4(),incident_revision=1,title='Report',description='Suspicious activity')
    result=stage_one(.42,.5,.9,'test',Triage(model='test'),{})
    def handler(req):
        if req.url.path.endswith('input_tokens'): return httpx.Response(200,json={'input_tokens':500})
        return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps({'explanation':answer})}}]})
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await explain(ctx,result,cfg,client)
    assert asyncio.run(go())==expected
    assert [m.id for m in result.measures]==['M06','M07']
