#!/usr/bin/env python3
"""CPU-only research weight export from completed paired-quick-v1 runs.
No raw data, predictions, cached states, base weights or optimizer exported.
Run from the experiment worktree after training finishes.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import runpy
import tempfile

import numpy as np
import torch
from safetensors.torch import load_file, save_file
from sklearn.preprocessing import StandardScaler

ROOT = Path('data/disclosure/experiments/modernbert-v1')
DEFAULT_EXPORT = ROOT / 'exports' / 'paired-quick-v1'
MODEL = 'answerdotai/ModernBERT-large'
REV = '45bb4654a4d5aaff24dd11d4781fa46d39bf8c13'
CSV_SHA = '2cfa2480e3c82f87b86e2f7a478a81d04f61a4c4c64f58a4640c78847373099e'
HEAD = {'1.weight': (256, 1024), '1.bias': (256,), '4.weight': (2, 256), '4.bias': (2,)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def checked_tensor(t, shape):
    require(isinstance(t, torch.Tensor) and tuple(t.shape) == shape and t.dtype == torch.float32,
            f'Invalid tensor shape/dtype; expected FP32 {shape}')
    require(bool(torch.isfinite(t).all()), 'Nonfinite tensor')
    return t.detach().cpu().contiguous().clone()


def pack(best, rank, mean, scale):
    require(set(best['head']) == set(HEAD), 'Unexpected classifier keys')
    tensors = {'head.'+k: checked_tensor(best['head'][k], shape) for k, shape in HEAD.items()}
    params = best['adapters']
    require(rank in (0, 16) and len(params) == (16 if rank else 0), 'Unexpected adapter count')
    if rank:
        # Training installs QVLoRA in increasing layer order. Each wrapper registers
        # q_a, q_b, v_a, v_b in that order; the base weight is frozen.
        for i in range(24, 28):
            for j, name in enumerate(('q_a', 'q_b', 'v_a', 'v_b')):
                shape = (rank, 1024) if name.endswith('_a') else (1024, rank)
                tensors[f'layers.{i}.attn.Wqkv.{name}'] = checked_tensor(params[(i-24)*4+j], shape)
    tensors['scaler.mean'] = checked_tensor(mean, (1024,))
    tensors['scaler.scale'] = checked_tensor(scale, (1024,))
    require(bool((tensors['scaler.scale'] > 0).all()), 'Invalid scaler')
    return tensors


def write_weights(path, tensors):
    save_file(tensors, str(path), metadata={'format': 'cyberguard-research-qv-v1'})
    restored = load_file(str(path), device='cpu')
    require(set(restored) == set(tensors) and all(torch.equal(restored[k], t) for k,t in tensors.items()),
            'Safetensors roundtrip mismatch')


def self_test():
    smoke = runpy.run_path(str(Path(__file__).resolve().with_name('modernbert-disclosure-lora-smoke.py')))
    for rank in (0, 16):
        head = torch.nn.Sequential(torch.nn.Dropout(.2), torch.nn.Linear(1024, 256), torch.nn.GELU(),
                                   torch.nn.Dropout(.2), torch.nn.Linear(256, 2))
        wrappers = torch.nn.ModuleList([smoke['QVLoRA'](torch.nn.Linear(1024, 3072), rank, 2*rank)
                                       for _ in range(4)]) if rank else torch.nn.ModuleList()
        params = [p for p in wrappers.parameters() if p.requires_grad]
        expected_names = [f'{i}.{n}' for i in range(4) for n in ('q_a','q_b','v_a','v_b')] if rank else []
        require([n for n,p in wrappers.named_parameters() if p.requires_grad] == expected_names, 'Adapter order mismatch')
        with torch.no_grad():
            for i,p in enumerate(params): p.fill_(i + 1.)
        best = {'head': head.state_dict(), 'adapters': params}
        tensors = pack(best, rank, torch.zeros(1024), torch.ones(1024))
        with tempfile.TemporaryDirectory() as d:
            write_weights(Path(d)/'model.safetensors', tensors)
        for i in range(4 if rank else 0):
            for j,n in enumerate(('q_a','q_b','v_a','v_b')):
                require(torch.equal(tensors[f'layers.{i+24}.attn.Wqkv.{n}'], params[i*4+j]), 'Name mapping mismatch')
    print('Synthetic tensor mapping and safetensors roundtrip: PASS')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test-only', action='store_true')
    p.add_argument('--output-dir', type=Path, default=DEFAULT_EXPORT)
    args = p.parse_args()
    torch.set_num_threads(2)
    if args.self_test_only:
        self_test(); return
    out = args.output_dir
    require(not out.exists(), f'{out} already exists; inspect it rather than overwrite')
    scripts = Path(__file__).resolve().parent
    source = ROOT/'paired-quick-v1'
    runs = []
    for seed in (42,43,44):
        for rank in (0,16):
            name = f'rank-{rank}-seed-{seed}'
            path = source/name
            report = read_json(path/'report.json')
            require(report.get('status')=='complete', f'{name} not complete; finish training first')
            cfg = report['config']
            require(all(cfg.get(k)==v for k,v in dict(protocol='paired-cached-tail-fp16-v1',rank=rank,seed=seed,
                    alpha=2*rank,blocks=4,microbatch=8,max_epochs=3,transformers='4.57.6').items()), f'{name}: config mismatch')
            for key, script in [('training_script_sha256','modernbert-disclosure-lora-train.py'),
                                ('adapter_script_sha256','modernbert-disclosure-lora-smoke.py'),
                                ('mlp_script_sha256','modernbert-disclosure-mlp.py')]:
                require(cfg[key]==sha(scripts/script), f'{name}: source script mismatch: {script}')
            require(report.get('production_eligible') is False and report.get('verified_intake_pairs') == 0, 'Unexpected eligibility')
            runs.append((name,path,report))
    # Fit exactly the same scaler on the original verified frozen training embeddings.
    provenance = runs[0][2]['provenance']
    ep = provenance['frozen_embeddings']
    require(all(report['provenance']==provenance for _,_,report in runs), 'Paired provenance mismatch')
    meta = provenance['prefix_metadata']
    require(meta['model']==MODEL and meta['revision']==REV and meta['csv_sha256']==CSV_SHA, 'Model/data mismatch')
    csv_path = ROOT/'matched-vcdb.csv'
    emb_path = ROOT/'embeddings/modernbert-large-masked_text-fp16.npy'
    require(sha(csv_path)==CSV_SHA==ep['csv_sha256'], 'CSV checksum mismatch')
    require(sha(emb_path)==ep['embeddings_sha256'], 'Embedding checksum mismatch')
    with csv_path.open(encoding='utf-8', newline='') as f:
        train = np.array([r['partition']=='train' for r in csv.DictReader(f)], dtype=bool)
    x = np.load(emb_path, allow_pickle=False)
    require(x.shape==(8227,1024) and x.dtype==np.float32 and train.shape==(8227,) and train.sum()==4995,
            'Training shape mismatch')
    scaler = StandardScaler().fit(x[train])
    mean = torch.tensor(scaler.mean_, dtype=torch.float32)
    scale = torch.tensor(scaler.scale_, dtype=torch.float32)
    del x
    out.parent.mkdir(parents=True, exist_ok=True)
    # Build in a temporary directory, publish only after every export passes.
    with tempfile.TemporaryDirectory(prefix='.export-', dir=out.parent) as tmp:
        stage = Path(tmp)/out.name
        stage.mkdir()
        for name,path,report in runs:
            ck = torch.load(path/'resume-research.pt', map_location='cpu', weights_only=True)
            require(ck['config']==report['config'] and ck['provenance']==report['provenance'], f'{name}: checkpoint mismatch')
            require(ck['best_epoch']==report['best_epoch'] and len(ck['history'])==report['epochs_run'], f'{name}: epoch mismatch')
            tensors = pack(ck['best'], report['config']['rank'], mean, scale)
            dest=stage/name
            dest.mkdir()
            weights=dest/'model.safetensors'
            write_weights(weights,tensors)
            manifest = dict(format='cyberguard-research-qv-v1', production_eligible=False, verified_intake_pairs=0,
                model=MODEL, revision=REV, base_dtype='float16', max_length=512, padding='right_multiple_8',
                attention='sdpa', reference_compile=False, pool='masked_mean_fp32',
                input='historical masked_text; not validated on genuine intake', labels=['Potentially','Yes'],
                head='Dropout(0.2), Linear(1024,256), GELU, Dropout(0.2), Linear(256,2); eval mode for inference',
                scaler='(pooled_fp32 - scaler.mean) / scaler.scale; fitted on frozen Train only',
                adapter='custom independent FP32 Q and V updates; not a standard PEFT checkpoint',
                config=report['config'], best_epoch=report['best_epoch'], validation=report['validation'],
                historical_test_independent=False, test_evaluated=report['test_evaluated'],
                weights_sha256=sha(weights), bytes=weights.stat().st_size, provenance=report['provenance'])
            (dest/'manifest.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            print(f'{name}: {weights.stat().st_size/2**20:.3f} MiB | roundtrip PASS',flush=True)
            del ck,tensors
        (stage/'README.md').write_text('# ModernBERT-large research weights\n\n'
            'Completed paired quick experiments, ranks 0 and 16, seeds 42–44. '
            'Best epochs selected on validation ROC-AUC; thresholds on validation F1*.\n\n'
            'Research only; not a production worker artifact. No genuine intake/outcome validation. '
            'Base encoder and tokenizer must be obtained at the pinned Hugging Face revision in each manifest. '
            'Recreate the custom QVLoRA wrappers (layers 24–27 for rank 16), restore named adapter and head tensors, '
            'and apply the saved scaler. Standard PEFT loading is not supported. '
            'The export verifies tensor roundtrip, not end-to-end inference parity. '
            'No raw narratives, embedding caches, per-row scores or optimizer checkpoints included.\n',encoding='utf-8')
        stage.rename(out)
    print(f'Export complete: {out}')


if __name__=='__main__':
    main()
