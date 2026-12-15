#!/usr/bin/env python3
"""Reproduce and export the validation-selected frozen Deep+ research heads.
No test-based selection, no worker integration, no raw data in exports.
"""
import argparse
import csv
import json
from pathlib import Path
import runpy
import tempfile
import numpy as np
import torch
from safetensors.torch import save_file, load_file
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
T = runpy.run_path(str(HERE/'modernbert-disclosure-mlp-tune.py'))
B = T['BASE']; require = B['require']; sha = B['sha256']
NAME = 'deep-plus-regularized'
DEFAULT_EXPORT = B['ROOT'] / 'exports' / 'mlp-deep-plus-v1'


def canonical(x):
    return json.loads(json.dumps(x, allow_nan=False))


def transform(x, mean, scale):
    # Match sklearn StandardScaler's sequential in-place FP32 operations.
    x = np.array(x, dtype=np.float32, copy=True)
    x -= mean.astype(x.dtype); x /= scale.astype(x.dtype)
    return torch.from_numpy(x)


def export_one(path, model, scaler, raw, expected, threshold):
    tensors = {'head.'+k:v.detach().cpu().contiguous().clone() for k,v in model.state_dict().items()}
    for key in ('mean','scale'):
        tensors['scaler.'+key] = torch.from_numpy(getattr(scaler,key+'_').copy())
    require(all(torch.isfinite(v).all().item() for v in tensors.values()), 'Nonfinite tensor')
    require(bool((tensors['scaler.scale']>0).all()), 'Invalid scaler')
    save_file(tensors,str(path),metadata={'format':'cyberguard-research-deep-plus-v1'})
    restored=load_file(str(path),device='cpu')
    require(set(restored)==set(tensors) and all(torch.equal(v,restored[k]) for k,v in tensors.items()), 'Tensor roundtrip mismatch')
    m=T['head'](T['CONFIGS'][NAME]['dropout'])
    m.load_state_dict({k[5:]:v for k,v in restored.items() if k.startswith('head.')},strict=True)
    scores=B['predict'](m,transform(raw,restored['scaler.mean'].numpy(),restored['scaler.scale'].numpy()))
    require(np.allclose(scores,expected,rtol=0,atol=1e-6),'Export score replay mismatch')
    require(np.array_equal(scores>=threshold,expected>=threshold),'Export decision replay mismatch')
    return float(np.max(np.abs(scores-expected)))


def self_test():
    rng=np.random.default_rng(42)
    x=rng.normal(size=(64,1024)).astype(np.float32); v=rng.normal(size=(16,1024)).astype(np.float32)
    scaler=StandardScaler().fit(x)
    data={'train':(torch.from_numpy(scaler.transform(x)),torch.arange(64)%2),'validation':(torch.from_numpy(scaler.transform(v)),torch.arange(16)%2)}
    m,r,s=T['fit'](data,42,T['CONFIGS'][NAME],2,1)
    with tempfile.TemporaryDirectory() as d:
        error=export_one(Path(d)/'model.safetensors',m,scaler,v,s,r['threshold_yes'])
    print(f'Synthetic export / validation replay PASS | max diff={error:.3g}')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test-only', action='store_true')
    p.add_argument('--output-dir', type=Path, default=DEFAULT_EXPORT)
    a = p.parse_args()
    torch.use_deterministic_algorithms(True)
    if a.self_test_only:
        torch.set_num_threads(4); self_test(); return
    out = a.output_dir
    require(not out.exists(), f'{out} already exists; refusing overwrite')
    root=B['ROOT']; src=root/'mlp-deep-plus-v1'; report_path=src/'report.json'; report=json.loads(report_path.read_text())
    require(report['status']=='complete' and report['validation_selected_head']==NAME,'Unexpected selected configuration')
    require(report['script_sha256']==sha(HERE/'modernbert-disclosure-mlp-tune.py') and report['baseline_script_sha256']==sha(HERE/'modernbert-disclosure-mlp.py'),'Training source mismatch')
    require(report['baseline_report_sha256']==sha(root/'mlp-base-v1/report.json'),'Baseline report mismatch')
    require(report['versions']==dict(torch=str(torch.__version__),numpy=np.__version__,sklearn=B['sklearn'].__version__),'Environment version mismatch')
    cfg=report['config']; require(cfg['variants']==T['CONFIGS'] and cfg['hidden']==[512,256,64] and cfg['batch_size']==64,'Architecture mismatch')
    torch.set_num_threads(cfg['threads'])
    data,ids,prov=B['load_data'](root); require(canonical(prov)==report['provenance'],'Dataset provenance mismatch')
    with (root/'matched-vcdb.csv').open(encoding='utf-8',newline='') as f:
        parts=np.array([r['partition'] for r in csv.DictReader(f)])
    x=np.load(root/'embeddings'/ (B['STEM']+'.npy'),allow_pickle=False)
    scaler=StandardScaler().fit(x[parts=='train']); raw=x[parts=='validation']
    require(torch.equal(transform(raw,scaler.mean_,scaler.scale_),data['validation'][0]),'Scaler replay mismatch')
    runs=report['variants'][NAME]['runs']; require([r['seed'] for r in runs]==list(B['SEEDS']),'Unexpected seeds')
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.deep-export-', dir=out.parent) as tmp:
        stage = Path(tmp) / out.name
        stage.mkdir()
        for original in runs:
            seed=original['seed']; m,r,s=T['fit'](data,seed,T['CONFIGS'][NAME],cfg['max_epochs'],cfg['patience'])
            with np.load(src/f'{NAME}-seed-{seed}-scores.npz',allow_pickle=False) as saved:
                expected=saved['validation_yes_score']; require(np.array_equal(saved['validation_ids'],ids['validation']) and np.array_equal(saved['validation_y'],data['validation'][1].numpy()),'Validation alignment mismatch')
            threshold=original['threshold_yes']
            require(r['best_epoch']==original['best_epoch'] and r['epochs_run']==original['epochs_run'] and r['threshold_yes']==threshold,'Retraining checkpoint mismatch')
            require(np.allclose(s,expected,rtol=0,atol=1e-6) and np.array_equal(s>=threshold,expected>=threshold),'Retraining validation replay mismatch')
            dest=stage/f'seed-{seed}'; dest.mkdir(); weights=dest/'model.safetensors'
            error=export_one(weights,m,scaler,raw,expected,threshold)
            manifest=dict(format='cyberguard-research-deep-plus-v1',production_eligible=False,verified_intake_pairs=0,historical_test_independent=False,
                model=prov['embedding_metadata']['model'],revision=prov['embedding_metadata']['revision'],embedding_metadata=prov['embedding_metadata'],
                labels=['Potentially','Yes'],head_config=T['CONFIGS'][NAME],hidden=[512,256,64],activation='GELU',seed=seed,best_epoch=r['best_epoch'],threshold_yes=threshold,
                scaler='FP64 stored mean and scale cast to FP32 before subtract and divide, fitted only on Train',validation=original['validation'],historical_test=original['test'],
                validation_replay_max_abs_diff=error,weights_sha256=sha(weights),source_report_sha256=sha(report_path),provenance=canonical(prov))
            B['atomic_json'](dest/'manifest.json',manifest)
            print(f'seed {seed}: {weights.stat().st_size/2**20:.3f} MiB | validation replay PASS | max diff={error:.3g}',flush=True)
        (stage/'README.md').write_text('# Frozen ModernBERT-large / Regularized Deep+ research heads\n\nFive validation-selected architecture reproductions, seeds 42–46. Pinned base encoder required; masked mean FP32 pooling, then saved scaler and Deep+ head in eval mode. Each seed reproduces its original validation scores and decisions before export. Historical test metrics are descriptive only. No genuine intake/outcome validation; not eligible for production. No raw records, per-row scores or base encoder weights included.\n',encoding='utf-8')
        stage.rename(out)
    print('Export complete:', out)

if __name__=='__main__': main()
