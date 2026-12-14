#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = ["httpx==0.28.1", "pydantic==2.13.5"]
# ///
"""Evaluate Kev gates independently on reviewed, held-out intake examples."""
import argparse
import asyncio
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from uuid import uuid4

import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend/python'))
from cyberguard_ai.config import Settings
from cyberguard_ai.disclosure.screening import screen
from cyberguard_ai.schemas import IncidentContext

EXPECTED = {'pass','attention','outside_scope','insufficient_information'}


async def evaluate(args):
    with args.csv.open(encoding='utf-8-sig',newline='') as stream:
        rows = list(csv.DictReader(stream))
    if not rows or any(r['expected'] not in EXPECTED or r['review_status']!='approved'
                       or not r['source'].strip() or not r['reviewer'].strip()
                       or r['data_kind'] not in ('genuine_intake','synthetic_fixture') for r in rows):
        raise ValueError('Require reviewed gate examples with source and data kind')
    if len({r['data_kind'] for r in rows})!=1:
        raise ValueError('Do not mix genuine and synthetic evaluation')
    cfg = Settings(database_url='',go_base_url='',internal_token='',kev_base_url=args.kev_url,kev_model=args.kev_model)
    results = []
    async with httpx.AsyncClient(trust_env=False) as http:
        for r in rows:
            ctx = IncidentContext(job_id=uuid4(),incident_id=uuid4(),incident_revision=1,
                                  title='Gate evaluation',description=r['intake_text'] or ' ')
            try:
                scores = await screen(ctx,cfg,http)
                actual = scores.reason(args.threshold) or 'pass'
            except (httpx.HTTPError,ValueError,KeyError,TypeError):
                actual = 'model_unavailable'
            results.append((r['language'],r['expected'],actual))
    def summarize(items):
        return {'total':len(items),'correct':sum(e==a for _,e,a in items),
                'reach_classifier':sum(a=='pass' for _,e,a in items),
                'plausible_exposures':sum(e=='pass' for _,e,a in items),
                'plausible_exposures_missed':sum(e=='pass' and a!='pass' for _,e,a in items),
                'ineligible_passed':sum(e!='pass' and a=='pass' for _,e,a in items),
                'unavailable':sum(a=='model_unavailable' for _,e,a in items),
                'expected_vs_actual':dict(Counter(f'{e} -> {a}' for _,e,a in items))}
    return {'data_kind':rows[0]['data_kind'],'threshold':args.threshold,'kev_model':args.kev_model,
            'overall':summarize(results),'by_language':{lang:summarize([r for r in results if r[0]==lang])
                for lang in sorted({r[0] for r in results})}}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv',type=Path);p.add_argument('--kev-url',default='http://127.0.0.1:8009')
    p.add_argument('--kev-model',default='kev-latest');p.add_argument('--threshold',type=float,required=True)
    a=p.parse_args()
    if not 0<a.threshold<=1: p.error('threshold must be in (0,1]')
    print(json.dumps(asyncio.run(evaluate(a)),indent=2))
