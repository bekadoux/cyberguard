#!/usr/bin/env python3
"""Research-only split-encoder parity pilot for ModernBERT-large, HF 4.57.6.
No datasets, model weights, or production worker files are modified.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import torch

MODEL = 'answerdotai/ModernBERT-large'
REVISION = '45bb4654a4d5aaff24dd11d4781fa46d39bf8c13'
DATA = Path('data/disclosure/experiments/modernbert-v1/matched-vcdb.csv')
SHA = '2cfa2480e3c82f87b86e2f7a478a81d04f61a4c4c64f58a4640c78847373099e'
WIDTH = 1024
CUT = 24


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def padded_length(n):
    return ((n + 7) // 8) * 8


def pool(x, mask):
    w = mask.unsqueeze(-1).float()
    return (x.float() * w).sum(1) / w.sum(1).clamp_min(1)


def run_layers(model, hidden, mask, start, end):
    # Use the pinned model's own global/local masks, including padding.
    global_mask, local_mask = model._update_attention_mask(mask, output_attentions=False)
    pos = torch.arange(hidden.shape[1], device=hidden.device).unsqueeze(0)
    for layer in model.layers[start:end]:
        hidden = layer(hidden, attention_mask=global_mask,
                       sliding_window_mask=local_mask, position_ids=pos,
                       output_attentions=False)[0]
    return hidden


def prefix(model, inputs):
    hidden = model.embeddings(input_ids=inputs['input_ids'])
    return run_layers(model, hidden, inputs['attention_mask'], 0, CUT)


def tail(model, states, mask):
    return model.final_norm(run_layers(model, states, mask, CUT, len(model.layers)))


def read_rows():
    require(hashlib.sha256(DATA.read_bytes()).hexdigest() == SHA, 'Dataset SHA mismatch')
    with DATA.open(encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 8227 and len({r['incident_id'] for r in rows}) == len(rows), 'Unexpected rows/IDs')
    require(all(r['data_kind'] == 'historical_vcdb' and r['masked_text'].strip() for r in rows), 'Unexpected data kind/text')
    return rows


def roundtrip(states, mask):
    # Simulate the actual disk storage dtype without rounding again.
    array = states.detach().cpu().numpy().copy()
    require(array.dtype == np.float16 and np.isfinite(array).all(), 'Bad prefix states')
    # Store every padded token, not just non-padding tokens.
    mask_array = mask.detach().cpu().numpy().astype(np.uint8)
    return (torch.from_numpy(array).to(states.device),
            torch.from_numpy(mask_array).to(device=mask.device, dtype=mask.dtype))


def self_test():
    assert [padded_length(n) for n in (1, 8, 9, 511, 512)] == [8, 8, 16, 512, 512]
    x = torch.arange(24, dtype=torch.float16).reshape(1, 3, 8)
    mask = torch.tensor([[1, 1, 0]])
    x2, mask2 = roundtrip(x, mask)
    assert torch.equal(x, x2) and torch.equal(mask, mask2)
    assert torch.equal(pool(x2, mask2), x[0, :2].float().mean(0, keepdim=True))
    # Verify a tail with gradients doesn't require gradients on cached inputs.
    linear = torch.nn.Linear(8, 2)
    linear(pool(x2, mask2)).sum().backward()
    assert linear.weight.grad is not None and x2.grad is None
    print('CPU cache/pooling self-test: PASS', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sample-size', type=int, default=8)
    p.add_argument('--self-test-only', action='store_true')
    args = p.parse_args()
    self_test()
    if args.self_test_only:
        return
    import transformers
    from transformers import AutoModel, AutoTokenizer
    require(transformers.__version__ == '4.57.6', 'Unexpected Transformers version')
    require(torch.cuda.is_available(), 'CUDA required')
    require(2 <= args.sample_size <= 32, 'Sample size must be 2..32')
    torch.set_num_threads(2)
    torch.manual_seed(42)
    rows = read_rows()
    tok = AutoTokenizer.from_pretrained(MODEL, revision=REVISION, local_files_only=True, trust_remote_code=False)
    require(tok.padding_side == 'right', 'Expected right padding')
    lengths = []
    # Tokenize on CPU only, in chunks; keep lengths, not a second dataset in RAM.
    for i in range(0, len(rows), 128):
        enc = tok([r['masked_text'] for r in rows[i:i+128]], truncation=True, max_length=512, padding=False, return_length=True)
        lengths.extend(int(n) for n in enc['length'])
    require(len(lengths) == len(rows) and all(0 < n <= 512 for n in lengths), 'Invalid token lengths')
    total_tokens = sum(padded_length(n) for n in lengths)
    gib = total_tokens * WIDTH * 2 / 2**30
    print(f'Dataset verified: {len(rows)} rows; padded tokens: {total_tokens}; FP16 prefix cache estimate: {gib:.3f} GiB (states only)', flush=True)
    train = sorted((i for i, r in enumerate(rows) if r['partition'] == 'train'), key=lambda i: (lengths[i], i))
    indices = [train[int(j)] for j in np.linspace(0, len(train)-1, args.sample_size)]
    free, total = torch.cuda.mem_get_info()
    print(f'GPU free/total before loading: {free/2**20:.0f}/{total/2**20:.0f} MiB', flush=True)
    model = AutoModel.from_pretrained(MODEL, revision=REVISION, local_files_only=True,
        dtype=torch.float16, attn_implementation='sdpa', reference_compile=False,
        low_cpu_mem_usage=True, trust_remote_code=False, use_safetensors=True).requires_grad_(False).to('cuda').eval()
    require(len(model.layers) == 28 and model.config.hidden_size == WIDTH and model.config._attn_implementation == 'sdpa', 'Unexpected architecture')
    timings = {'full': [], 'prefix': [], 'tail': []}
    def timed(name, fn):
        torch.cuda.synchronize()
        t = time.perf_counter()
        out = fn()
        torch.cuda.synchronize()
        timings[name].append(time.perf_counter()-t)
        return out
    def compare(ref, out, mask):
        require(torch.isfinite(out).all().item(), 'Non-finite reconstructed states')
        valid = mask.bool()
        # Same shape and dtype, same operators: require exact parity.
        torch.testing.assert_close(out[valid], ref[valid], rtol=0, atol=0)
        torch.testing.assert_close(pool(out, mask), pool(ref, mask), rtol=0, atol=0)
        return float((out[valid].float()-ref[valid].float()).abs().max())
    with torch.no_grad():
        # Warm-up separate from timings.
        warm = tok(rows[indices[0]]['masked_text'], return_tensors='pt', truncation=True, max_length=512, padding=True, pad_to_multiple_of=8).to('cuda')
        model(**warm)
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        for k, i in enumerate(indices, 1):
            batch = tok(rows[i]['masked_text'], return_tensors='pt', truncation=True, max_length=512, padding=True, pad_to_multiple_of=8).to('cuda')
            mask = batch['attention_mask']
            require(int(mask.sum()) == lengths[i], 'Tokenizer length mismatch')
            ref = timed('full', lambda: model(**batch).last_hidden_state)
            h = timed('prefix', lambda: prefix(model, batch))
            require(h.shape == ref.shape, 'Unexpected prefix shape')
            h2, mask2 = roundtrip(h, mask)
            out = timed('tail', lambda: tail(model, h2, mask2))
            diff = compare(ref, out, mask)
            print(f'{k}/{len(indices)} | tokens={lengths[i]}/{mask.shape[1]} | full={timings["full"][-1]:.3f}s | prefix={timings["prefix"][-1]:.3f}s | tail={timings["tail"][-1]:.3f}s | max_abs_diff={diff:.6g} | PASS', flush=True)
            del ref, h, h2, out, batch, mask, mask2
        # Explicit mixed-length padded batch parity, with the original batch shape preserved.
        batch = tok([rows[indices[0]]['masked_text'], rows[indices[-1]]['masked_text']], return_tensors='pt', truncation=True, max_length=512, padding=True, pad_to_multiple_of=8).to('cuda')
        ref = model(**batch).last_hidden_state
        h, mask = roundtrip(prefix(model, batch), batch['attention_mask'])
        compare(ref, tail(model, h, mask), mask)
        print('Mixed-length padded batch parity: PASS', flush=True)
    print(f'Peak allocated/reserved: {torch.cuda.max_memory_allocated()/2**20:.0f}/{torch.cuda.max_memory_reserved()/2**20:.0f} MiB', flush=True)
    for key, values in timings.items():
        print(f'{key}: mean {np.mean(values):.3f}s/document (sample only)', flush=True)
    print(f'Full/tail forward speed ratio on pilot: {sum(timings["full"])/sum(timings["tail"]):.2f}x', flush=True)
    print('Split encoder + FP16 cache roundtrip: PASS (pilot only, no full cache written)', flush=True)


if __name__ == '__main__':
    main()
