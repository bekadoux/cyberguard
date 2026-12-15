#!/usr/bin/env python3
"""Verify exported research weights against validation scores, then evaluate historical test.
No training, threshold tuning, or deployment. Run in experiment worktree.
"""
import argparse
import json
from pathlib import Path
import runpy
import numpy as np
import torch
from safetensors.torch import load_file

SCRIPTS = Path(__file__).resolve().parent
T = runpy.run_path(str(SCRIPTS/'modernbert-disclosure-lora-train.py'))
E = runpy.run_path(str(SCRIPTS/'modernbert-disclosure-export.py'))
P, M, S = T['PILOT'], T['MLP'], T['SMOKE']
require = T['require']
ROOT = T['ROOT']
KEYS = ('f1_equal_class','f1_macro','roc_auc','potentially_precision','potentially_recall')


def restore_export(model, head, tensors, rank):
    expected = {'head.'+k for k in head.state_dict()} | {'scaler.mean','scaler.scale'}
    if rank:
        expected |= {f'layers.{i}.attn.Wqkv.{n}' for i in range(24,28) for n in ('q_a','q_b','v_a','v_b')}
    require(set(tensors)==expected, 'Unexpected export tensor keys')
    require(all(v.dtype==torch.float32 and bool(torch.isfinite(v).all()) for v in tensors.values()), 'Invalid export tensors')
    head.load_state_dict({k:tensors['head.'+k] for k in head.state_dict()},strict=True)
    if rank:
        with torch.no_grad():
            for i in range(24,28):
                w=model.layers[i].attn.Wqkv
                for n in ('q_a','q_b','v_a','v_b'):
                    p=getattr(w,n); v=tensors[f'layers.{i}.attn.Wqkv.{n}']
                    require(p.shape==v.shape,'Adapter shape mismatch'); p.copy_(v)
    mean,scale=tensors['scaler.mean'],tensors['scaler.scale']
    require(mean.shape==scale.shape==(1024,) and bool((scale>0).all()),'Invalid scaler')
    return mean,scale


def self_test():
    from types import SimpleNamespace
    head=M['Head'](1024)
    model=SimpleNamespace(layers=[None]*24+[SimpleNamespace(attn=SimpleNamespace(Wqkv=S['QVLoRA'](torch.nn.Linear(1024,3072),16,32))) for _ in range(4)])
    for rank in (0,16):
        params=[getattr(model.layers[i].attn.Wqkv,n).detach().clone() for i in range(24,28) for n in ('q_a','q_b','v_a','v_b')] if rank else []
        best={'head':{k:v.clone() for k,v in head.state_dict().items()},'adapters':params}
        tensors=E['pack'](best,rank,torch.zeros(1024),torch.ones(1024))
        restored=M['Head'](1024)
        mean,scale=restore_export(model,restored,tensors,rank)
        x=torch.randn(5,1024); head.eval();restored.eval()
        torch.testing.assert_close(head(x),restored((x-mean)/scale),rtol=0,atol=0)
        if rank:
            for i in range(24,28):
                for j,n in enumerate(('q_a','q_b','v_a','v_b')):
                    torch.testing.assert_close(getattr(model.layers[i].attn.Wqkv,n),params[(i-24)*4+j],rtol=0,atol=0)
    print('Synthetic export loader: PASS',flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test-only', action='store_true')
    p.add_argument('--export-dir', type=Path, default=E['DEFAULT_EXPORT'])
    args = p.parse_args()
    torch.set_num_threads(2)
    if args.self_test_only: self_test();return
    import transformers
    from transformers import AutoModel, AutoTokenizer
    require(transformers.__version__=='4.57.6' and torch.cuda.is_available(),'Pinned Transformers and CUDA required')
    out=ROOT/'paired-quick-v1-evaluation';require(not out.exists(),'Evaluation output already exists; inspect it first')
    cache,y,ix,scaler,prov=T['load_cache'](); rows=P['read_rows']()
    prov = json.loads(json.dumps(prov))
    ix['test']=np.flatnonzero([r['partition']=='test' for r in rows])
    require(len(ix['test'])==1760,'Unexpected test size')
    source=ROOT/'paired-quick-v1'; exports=args.export_dir; prepared=[]
    # Preflight all six manifests before any historical test inference.
    for rank in (0,16):
        for seed in (42,43,44):
            name=f'rank-{rank}-seed-{seed}'; d=exports/name; run=source/name
            manifest=E['read_json'](d/'manifest.json'); report=E['read_json'](run/'report.json')
            require(report['status']=='complete' and report['provenance']==manifest['provenance']==prov,'Provenance mismatch')
            cfg=report['config']
            require(cfg==manifest['config'] and cfg['rank']==rank and cfg['seed']==seed and cfg['microbatch']==8,'Config mismatch')
            for key,script in [('training_script_sha256','modernbert-disclosure-lora-train.py'),('adapter_script_sha256','modernbert-disclosure-lora-smoke.py'),('mlp_script_sha256','modernbert-disclosure-mlp.py')]:
                require(cfg[key]==T['digest'](SCRIPTS/script),'Source checksum mismatch')
            require(manifest['format']=='cyberguard-research-qv-v1' and manifest['production_eligible'] is False and manifest['model']==P['MODEL'] and manifest['revision']==P['REVISION'] and manifest['validation']==report['validation'],'Manifest mismatch')
            require(T['digest'](d/'model.safetensors')==manifest['weights_sha256'],'Weights checksum mismatch')
            prepared.append((rank,seed,name,d,run,manifest))
    model=AutoModel.from_pretrained(P['MODEL'],revision=P['REVISION'],local_files_only=True,dtype=torch.float16,attn_implementation='sdpa',reference_compile=False,low_cpu_mem_usage=True,trust_remote_code=False,use_safetensors=True).requires_grad_(False).to('cuda').eval()
    tok=AutoTokenizer.from_pretrained(P['MODEL'],revision=P['REVISION'],local_files_only=True,trust_remote_code=False)
    require(len(model.layers)==28 and model.config.hidden_size==1024 and tok.padding_side=='right','Unexpected model/tokenizer')
    head=M['Head'](1024).to('cuda').eval(); original=[model.layers[i].attn.Wqkv for i in range(24,28)]
    expected_mean=torch.tensor(scaler.mean_,dtype=torch.float32);expected_scale=torch.tensor(scaler.scale_,dtype=torch.float32)
    results={}; ready=[]
    @torch.no_grad()
    def configure(rank,d):
        for i,base in enumerate(original,24):
            model.layers[i].attn.Wqkv=S['QVLoRA'](base,rank,2*rank) if rank else base
        model.eval()
        mean,scale=restore_export(model,head,load_file(str(d/'model.safetensors'),device='cpu'),rank)
        torch.testing.assert_close(mean,expected_mean,rtol=0,atol=0);torch.testing.assert_close(scale,expected_scale,rtol=0,atol=0)
        return mean.cuda(),scale.cuda()
    @torch.no_grad()
    def predict(indices,mean,scale):
        scores=np.empty(len(y),dtype=np.float32)
        for b in T['groups'](indices,cache.lengths,8):
            x,m=cache.batch(b,'cuda'); z=P['pool'](P['tail'](model,x,m),m)
            scores[b]=head((z-mean)/scale).softmax(1)[:,1].cpu().numpy()
        require(np.isfinite(scores[indices]).all(),'Invalid predictions')
        return scores[indices]
    # Check every export on validation before evaluating any test partition.
    for rank,seed,name,d,run,manifest in prepared:
        mean,scale=configure(rank,d); v=predict(ix['validation'],mean,scale)
        with np.load(run/'validation-scores.npz',allow_pickle=False) as z:
            require(np.array_equal(z['row_indices'],ix['validation']) and np.array_equal(z['y'],y[ix['validation']]),'Validation labels mismatch')
            ref=z['yes_score'].copy()
        np.testing.assert_allclose(v,ref,rtol=0,atol=1e-6)
        threshold=manifest['validation']['threshold_yes']
        require(np.array_equal(v>=threshold,ref>=threshold),'Validation class prediction mismatch')
        # Independently check full encoder from text against single-doc cached path.
        ordered=ix['validation'][np.argsort(cache.lengths[ix['validation']])]
        diffs=[]
        with torch.no_grad():
            for i in ordered[[0,len(ordered)//2,-1]]:
                b=tok(rows[i]['masked_text'],return_tensors='pt',truncation=True,max_length=512,padding=True,pad_to_multiple_of=8).to('cuda')
                x,m=cache.batch([i],'cuda');require(torch.equal(m,b['attention_mask']),'Token mask mismatch')
                z=P['pool'](model(**b).last_hidden_state,m); zz=P['pool'](P['tail'](model,x,m),m)
                a=head((z-mean)/scale).softmax(1)[:,1];c=head((zz-mean)/scale).softmax(1)[:,1]
                torch.testing.assert_close(a,c,rtol=0,atol=1e-5);diffs.append(float((a-c).abs().max()))
        results[name]=dict(seed=seed,rank=rank,best_epoch=manifest['best_epoch'],threshold_yes=threshold,validation=manifest['validation'],validation_max_abs_error=float(np.max(np.abs(v-ref))),full_encoder_sample_max_abs_error=max(diffs),full_encoder_sample_count=3,weights_sha256=manifest['weights_sha256'])
        ready.append((rank,name,d,threshold));print(f'{name}: validation replay PASS | full encoder sample PASS',flush=True)
    out.mkdir(parents=True,exist_ok=False)
    for rank,name,d,threshold in ready:
        mean,scale=configure(rank,d); s=predict(ix['test'],mean,scale)
        results[name]['test']=M['metrics'](y[ix['test']],s,threshold)
        r=results[name]['test'];print(name+' test | '+' | '.join(f'{k}={r[k]:.4f}' for k in KEYS),flush=True)
    summary={str(rank):{part:M['summarize']([r for r in results.values() if r['rank']==rank],part) for part in ('validation','test')} for rank in (0,16)}
    report=dict(status='complete',protocol='paired-quick-export-evaluation-v1',provenance=prov,production_eligible=False,verified_intake_pairs=0,historical_test_independent=False,test_evaluated=True,threshold_source='unchanged validation thresholds',script_sha256=T['digest'](Path(__file__)),runs=results,summary=summary)
    M['atomic_json'](out/'report.json',report)
    for rank,ss in summary.items():
        for part,stats in ss.items():
            print(f'rank {rank} {part} | '+' | '.join(f'{k}={stats[k]["mean"]:.4f} +/- {stats[k]["sample_sd"]:.4f}' for k in KEYS),flush=True)
    print('Report:',out/'report.json');print('Research only; no model selected using historical test.',flush=True)

if __name__=='__main__':main()
