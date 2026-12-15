#!/usr/bin/env python3
"""Validation-only paired ModernBERT tail experiment. Research, not deployment.
Uses the existing packed FP16 prefix cache, verified Q/V adapter and MLP metrics.
Run from the experiment worktree; restart the same command to resume an epoch boundary.
"""
import argparse
import json
import os
import random
import runpy
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.nn import functional as F

SCRIPTS = Path(__file__).resolve().parent
PILOT = runpy.run_path(str(SCRIPTS / 'modernbert-disclosure-prefix.py'))
MLP = runpy.run_path(str(SCRIPTS / 'modernbert-disclosure-mlp.py'))
SMOKE = runpy.run_path(str(SCRIPTS / 'modernbert-disclosure-lora-smoke.py'))
ROOT = MLP['ROOT']
require = MLP['require']
digest = MLP['sha256']


class Packed:
    def __init__(self, array, lengths, offsets):
        self.array = array
        self.lengths = np.asarray(lengths, dtype=np.int64)
        self.offsets = np.asarray(offsets, dtype=np.int64)
        require(self.lengths.ndim == 1 and np.all((self.lengths > 0) & (self.lengths <= 512)), 'Invalid lengths')
        require(np.array_equal(self.offsets, np.r_[0, np.cumsum((self.lengths + 7)//8*8)]), 'Invalid offsets')
        require(array.ndim == 2 and array.shape[0] == self.offsets[-1] and array.dtype == np.float16, 'Bad states array')

    def batch(self, indices, device):
        indices = np.asarray(indices, dtype=np.int64)
        n = int(max(self.offsets[i+1]-self.offsets[i] for i in indices))
        x = np.zeros((len(indices), n, self.array.shape[1]), dtype=np.float16)
        mask = np.zeros((len(indices), n), dtype=np.int64)
        for j, i in enumerate(indices):
            a = self.array[self.offsets[i]:self.offsets[i+1]]
            x[j, :len(a)] = a
            mask[j, :self.lengths[i]] = 1
        return torch.from_numpy(x).to(device), torch.from_numpy(mask).to(device)


def groups(indices, lengths, batch, seed=None):
    """Length buckets with deterministic shuffled microbatch order for training."""
    ix = np.array(indices, dtype=np.int64, copy=True)
    rng = np.random.default_rng(seed) if seed is not None else None
    if rng is not None:
        rng.shuffle(ix)
    ix = ix[np.argsort(lengths[ix], kind='stable')]
    result = [ix[i:i+batch] for i in range(0, len(ix), batch)]
    if rng is not None:
        rng.shuffle(result)
    return result


def load_cache():
    rows = PILOT['read_rows']()
    require(Counter((r['partition'], r['disclosure_status']) for r in rows) ==
            Counter({(p, l): c for p, pair in MLP['COUNTS'].items() for l, c in zip(('Potentially','Yes'), pair)}), 'Unexpected counts')
    d = ROOT / 'prefix-cache-v1'
    state = json.loads((d/'state.json').read_text())
    expected = dict(version='modernbert-prefix-cache-v1', csv_sha256=PILOT['SHA'], model=PILOT['MODEL'],
        revision=PILOT['REVISION'], cut=24, width=1024, rows=len(rows), max_length=512, text_column='masked_text',
        dtype='float16', padding='right_multiple_8', mask='reconstructed_from_true_token_lengths',
        layout='csv_row_order_packed_tokens', processing_order='token_length_then_csv_index', batch_size=1,
        attention='sdpa', torch=str(torch.__version__), transformers='4.57.6',
        pilot_sha256=digest(SCRIPTS/'modernbert-disclosure-prefix.py'), production_eligible=False)
    require(state.get('complete') is True and state.get('processed') == len(rows), 'Prefix cache incomplete')
    require(all(state['metadata'].get(k) == v for k,v in expected.items()), 'Prefix cache metadata mismatch')
    for key, name in [('states_sha256','states.npy'),('layout_sha256','layout.npz')]:
        require(digest(d/name) == state[key], f'Checksum mismatch: {name}')
    with np.load(d/'layout.npz', allow_pickle=False) as z:
        lengths, offsets, order = (z[k].copy() for k in ('lengths','offsets','order'))
    require(len(lengths) == len(rows) and np.array_equal(order, np.argsort(lengths, kind='stable')), 'Invalid layout order')
    cache = Packed(np.load(d/'states.npy', mmap_mode='r', allow_pickle=False), lengths, offsets)
    require(cache.array.shape[1] == 1024, 'Invalid width')
    # Existing verified single-document frozen embeddings define a fixed Train-only scaler.
    _, _, provenance = MLP['load_data'](ROOT)
    emb = np.load(ROOT/'embeddings'/ (MLP['STEM']+'.npy'), allow_pickle=False)
    y = np.array([int(r['disclosure_status']=='Yes') for r in rows], dtype=np.int64)
    parts = np.array([r['partition'] for r in rows])
    ix = {p: np.flatnonzero(parts == p) for p in ('train','validation')}
    scaler = StandardScaler().fit(emb[ix['train']])
    require(np.isfinite(scaler.mean_).all() and np.isfinite(scaler.scale_).all() and np.all(scaler.scale_ > 0), 'Bad scaling')
    return cache, y, ix, scaler, dict(prefix_metadata=state['metadata'], states_sha256=state['states_sha256'],
        layout_sha256=state['layout_sha256'], frozen_embeddings=provenance)


def atomic_checkpoint(path, obj):
    tmp = path.with_suffix('.tmp')
    with tmp.open('wb') as f:
        torch.save(obj, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def snapshot(head, adapters):
    return {'head': {k:v.detach().cpu().clone() for k,v in head.state_dict().items()},
            'adapters': [p.detach().cpu().clone() for p in adapters]}


def restore(s, head, adapters):
    head.load_state_dict(s['head'])
    require(len(s['adapters']) == len(adapters), 'Adapter checkpoint mismatch')
    with torch.no_grad():
        for p, v in zip(adapters, s['adapters']):
            require(p.shape == v.shape, 'Adapter checkpoint shape mismatch')
            p.copy_(v)


def train_epoch(batch_groups, accumulation, y, forward, parameters, optimizer, amp, device, log_every=100):
    total, seen, updates = 0., 0, 0
    start = time.perf_counter()
    for at in range(0, len(batch_groups), accumulation):
        chunk = batch_groups[at:at+accumulation]
        count = sum(len(b) for b in chunk)
        optimizer.zero_grad(set_to_none=True)
        for b in chunk:
            labels = torch.from_numpy(y[b]).to(device)
            loss_sum = F.cross_entropy(forward(b), labels, reduction='sum')
            require(torch.isfinite(loss_sum).item(), 'Non-finite training loss')
            amp.scale(loss_sum / count).backward()
            total += loss_sum.detach().item()
            seen += len(b)
        amp.unscale_(optimizer)
        norm = torch.nn.utils.clip_grad_norm_(parameters, 1.)
        require(torch.isfinite(norm).item() and all(p.grad is not None for p in parameters),
                'Non-finite/missing gradient; epoch not committed. Try a lower --initial-scale in a new run.')
        amp.step(optimizer)
        amp.update()
        updates += 1
        if updates % log_every == 0 or at+accumulation >= len(batch_groups):
            elapsed = time.perf_counter()-start
            print(f'  {seen} docs | {seen/max(elapsed,1e-9):.2f} docs/s | loss={total/seen:.5f} | updates={updates}', flush=True)
    return total/seen, updates


def self_test():
    torch.manual_seed(42)
    rng = np.random.default_rng(42)
    lengths = np.array([3,8,9,16,5,21,30])
    offsets = np.r_[0,np.cumsum((lengths+7)//8*8)]
    a = rng.normal(size=(offsets[-1], 8)).astype(np.float16)
    c = Packed(a,lengths,offsets)
    x, mask = c.batch([0,5], 'cpu')
    assert tuple(x.shape) == (2,24,8) and mask.sum(1).tolist() == [3,21]
    assert torch.equal(x[0,:8],torch.from_numpy(a[:8])) and not torch.any(x[0,8:])
    b = groups(np.arange(7),lengths,2,42)
    assert sorted(np.concatenate(b).tolist()) == list(range(7))
    assert all(np.array_equal(v,w) for v,w in zip(b,groups(np.arange(7),lengths,2,42)))
    h = nn.Linear(8,2)
    opt = torch.optim.AdamW(h.parameters(),lr=.001)
    def f(ix):
        x,m = c.batch(ix,'cpu')
        return h(PILOT['pool'](x,m))
    loss,steps = train_epoch(b,3,np.arange(7)%2,f,list(h.parameters()),opt,torch.amp.GradScaler('cpu',enabled=False),'cpu')
    assert np.isfinite(loss) and steps == 2
    s = snapshot(h,[])
    with torch.no_grad(): h.weight.zero_()
    restore(s,h,[])
    assert torch.equal(h.weight,s['head']['weight'])
    print('Packed batch, deterministic ordering, accumulation and checkpoint self-tests: PASS',flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rank',type=int,choices=(0,8,16),default=16)
    p.add_argument('--seed',type=int,default=42,choices=MLP['SEEDS'])
    p.add_argument('--microbatch',type=int,default=4,choices=(1,2,4,8))
    p.add_argument('--max-epochs',type=int,default=5)
    p.add_argument('--patience',type=int,default=2)
    p.add_argument('--initial-scale',type=float,default=128.)
    p.add_argument('--output-dir',type=Path)
    p.add_argument('--self-test-only',action='store_true')
    args = p.parse_args()
    torch.set_num_threads(2)
    self_test()
    if args.self_test_only: return
    import transformers
    from transformers import AutoModel
    require(transformers.__version__=='4.57.6' and torch.cuda.is_available(),'Pinned Transformers and CUDA required')
    require(1 <= args.max_epochs <= 20 and 1 <= args.patience <= args.max_epochs and args.initial_scale > 0,'Invalid training configuration')
    cache,y,ix,scaler,provenance = load_cache()
    print('Verified dataset, prefix cache SHA-256, layout and Train-only scaler.',flush=True)
    device='cuda'
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)
    model = AutoModel.from_pretrained(PILOT['MODEL'],revision=PILOT['REVISION'],local_files_only=True,
        dtype=torch.float16,attn_implementation='sdpa',reference_compile=False,low_cpu_mem_usage=True,
        trust_remote_code=False,use_safetensors=True).requires_grad_(False).to(device).eval()
    require(len(model.layers)==28 and model.config.hidden_size==1024,'Unexpected architecture')
    # Keep the full model so we can use its original mask builder and final normalization.
    frozen = list(model.parameters())
    versions = [v._version for v in frozen]
    sample = ix['train'][np.argsort(cache.lengths[ix['train']])[[0,-1]]]
    sx,sm = cache.batch(sample,device)
    with torch.no_grad(): ref = PILOT['tail'](model,sx,sm)
    if args.rank:
        for i in range(24,28):
            attn=model.layers[i].attn
            attn.Wqkv=SMOKE['QVLoRA'](attn.Wqkv,args.rank,2*args.rank)
    adapters=[v for v in model.parameters() if v.requires_grad]
    require(sum(v.numel() for v in adapters)==4*4*1024*args.rank,'Wrong adapter count')
    with torch.no_grad():
        torch.testing.assert_close(PILOT['tail'](model,sx,sm),ref,rtol=0,atol=0)
    del sx,sm,ref
    print('Cached tail / zero adapter parity: PASS',flush=True)
    # Initialize the head identically in all paired arms; reset dropout RNG separately.
    torch.manual_seed(args.seed)
    head=MLP['Head'](1024).to(device)
    torch.manual_seed(args.seed+10000)
    parameters=adapters+list(head.parameters())
    opt_groups=[{'params':list(head.parameters()),'lr':.001}]
    if adapters: opt_groups.append({'params':adapters,'lr':.0002})
    opt=torch.optim.AdamW(opt_groups,weight_decay=.01)
    amp=torch.amp.GradScaler('cuda',init_scale=args.initial_scale)
    mean=torch.tensor(scaler.mean_,dtype=torch.float32,device=device)
    scale=torch.tensor(scaler.scale_,dtype=torch.float32,device=device)
    def forward(b):
        x,m=cache.batch(b,device)
        # Encoder dropout is off; autograd only through the adapted tail during training.
        z=PILOT['pool'](PILOT['tail'](model,x,m),m)
        return head((z-mean)/scale)
    @torch.no_grad()
    def predict_val():
        head.eval()
        scores=np.empty(len(y),dtype=np.float32)
        for b in groups(ix['validation'],cache.lengths,args.microbatch):
            scores[b]=forward(b).softmax(dim=1)[:,1].cpu().numpy()
        s=scores[ix['validation']]
        require(np.isfinite(s).all(),'Invalid validation scores')
        return s
    accumulation=64//args.microbatch
    config=dict(protocol='paired-cached-tail-fp16-v1',rank=args.rank,alpha=2*args.rank,blocks=4,seed=args.seed,
        microbatch=args.microbatch,accumulation=accumulation,effective_batch=64,max_epochs=args.max_epochs,
        patience=args.patience,initial_scale=args.initial_scale,head_lr=.001,adapter_lr=.0002,weight_decay=.01,
        dropout=.2,train_weights='uniform',checkpoint='validation ROC-AUC',threshold='validation F1*',
        scaler='frozen embeddings, train only',torch=str(torch.__version__),transformers=transformers.__version__,
        training_script_sha256=digest(Path(__file__)),adapter_script_sha256=digest(SCRIPTS/'modernbert-disclosure-lora-smoke.py'),
        mlp_script_sha256=digest(SCRIPTS/'modernbert-disclosure-mlp.py'))
    # Roundtrip tuples to JSON lists so provenance/config comparisons work after restart.
    provenance=json.loads(json.dumps(provenance))
    output=args.output_dir or ROOT/'paired-tail-v1'/f'rank-{args.rank}-seed-{args.seed}'
    output.mkdir(parents=True,exist_ok=True)
    ck=output/'resume-research.pt'; rp=output/'report.json'
    history=[]; best_auc=-1.; best_epoch=0; best=None; first=1
    if ck.exists():
        saved=torch.load(ck,map_location='cpu',weights_only=True)
        require(saved['config']==config and saved['provenance']==provenance,'Resume mismatch; use new output dir')
        restore(saved['current'],head,adapters)
        opt.load_state_dict(saved['optimizer']); amp.load_state_dict(saved['amp'])
        torch.set_rng_state(saved['cpu_rng']); torch.cuda.set_rng_state(saved['cuda_rng'])
        history=saved['history']; best_auc=saved['best_auc']; best_epoch=saved['best_epoch']; best=saved['best']
        first=len(history)+1
        print(f'Resuming at epoch {first}',flush=True)
    elif rp.exists():
        raise ValueError('Report without checkpoint; use new output dir')
    report=dict(config=config,provenance=provenance,production_eligible=False,verified_intake_pairs=0,
        historical_test_independent=False,test_evaluated=False,status='running',history=history)
    torch.cuda.reset_peak_memory_stats()
    for epoch in range(first,args.max_epochs+1):
        if best_epoch and epoch-1-best_epoch>=args.patience: break
        model.eval(); head.train()
        print(f'Rank {args.rank} | seed {args.seed} | epoch {epoch}/{args.max_epochs}',flush=True)
        start=time.perf_counter()
        b=groups(ix['train'],cache.lengths,args.microbatch,args.seed*1000+epoch)
        loss,updates=train_epoch(b,accumulation,y,forward,parameters,opt,amp,device,log_every=10)
        v=predict_val(); vy=y[ix['validation']]
        auc=float(roc_auc_score(vy,v)); t=MLP['choose_threshold'](vy,v)
        m=MLP['metrics'](vy,v,t)
        require(all(not p.requires_grad and p.grad is None and p._version==version for p,version in zip(frozen,versions)), 'Frozen parameter changed')
        history.append(dict(epoch=epoch,train_loss=loss,updates=updates,validation=m,seconds=time.perf_counter()-start,
            peak_allocated_mib=torch.cuda.max_memory_allocated()/2**20,peak_reserved_mib=torch.cuda.max_memory_reserved()/2**20))
        if auc>best_auc+1e-12:
            best_auc,best_epoch,best=auc,epoch,snapshot(head,adapters)
        atomic_checkpoint(ck,dict(config=config,provenance=provenance,history=history,best_auc=best_auc,best_epoch=best_epoch,
            best=best,current=snapshot(head,adapters),optimizer=opt.state_dict(),amp=amp.state_dict(),
            cpu_rng=torch.get_rng_state(),cuda_rng=torch.cuda.get_rng_state()))
        report.update(history=history,best_epoch=best_epoch)
        MLP['atomic_json'](rp,report)
        print(f'  Val F1*={m["f1_equal_class"]:.4f} | AUC={auc:.4f} | P/R={m["potentially_precision"]:.4f}/{m["potentially_recall"]:.4f} | seconds={history[-1]["seconds"]:.1f} | peak={history[-1]["peak_allocated_mib"]:.0f} MiB',flush=True)
    require(best is not None,'No valid checkpoint')
    restore(best,head,adapters)
    v=predict_val(); vy=y[ix['validation']]; t=MLP['choose_threshold'](vy,v)
    report.update(status='complete',best_epoch=best_epoch,epochs_run=len(history),validation=MLP['metrics'](vy,v,t))
    np.savez_compressed(output/'validation-scores.npz',row_indices=ix['validation'],y=vy,yes_score=v)
    MLP['atomic_json'](rp,report)
    print(json.dumps(report['validation'],indent=2),flush=True)
    print(f'Best epoch: {best_epoch}/{len(history)} | report: {rp}',flush=True)
    print('Validation-only experiment: PASS. Local research resume checkpoint; no worker artifact exported.',flush=True)


if __name__=='__main__':
    main()
