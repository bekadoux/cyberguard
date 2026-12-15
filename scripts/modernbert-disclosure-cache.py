#!/usr/bin/env python3
"""Resumable, disk-backed FP16 prefix cache for the historical ModernBERT study.
Run from the experiment worktree. Requires the verified prefix pilot script.
No production artifacts are exported. Only one writer is allowed per cache.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import time

import numpy as np
import torch

ROOT = Path('data/disclosure/experiments/modernbert-v1')
PILOT = Path(__file__).with_name('modernbert-disclosure-prefix.py')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, obj):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(obj, f, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Cache:
    def __init__(self, path, lengths, width, metadata):
        self.path = path
        self.lengths = np.asarray(lengths, dtype=np.int64)
        self.offsets = np.r_[0, np.cumsum((self.lengths + 7) // 8 * 8)]
        self.order = np.argsort(self.lengths, kind='stable')
        self.width = width
        self.metadata = metadata
        self.state_path = path / 'state.json'
        self.states_path = path / 'states.npy'
        self.layout_path = path / 'layout.npz'
        shape = (int(self.offsets[-1]), width)
        files = [self.state_path, self.states_path, self.layout_path]
        if any(f.exists() for f in files):
            require(all(f.exists() for f in files), 'Incomplete cache initialization; use a new --output-dir')
            self.state = json.loads(self.state_path.read_text())
            require(self.state['metadata'] == metadata, 'Cache metadata mismatch; use a new --output-dir')
            with np.load(self.layout_path, allow_pickle=False) as layout:
                for name in ('lengths', 'offsets', 'order'):
                    require(np.array_equal(layout[name], getattr(self, name)), f'Layout mismatch: {name}')
            self.array = np.load(self.states_path, mmap_mode='r+', allow_pickle=False)
            require(self.array.shape == shape and self.array.dtype == np.float16, 'Cache array mismatch')
            self.done = self.state['processed']
            require(type(self.done) is int and 0 <= self.done <= len(lengths), 'Invalid cursor')
            require(not self.state['complete'] or self.done == len(lengths), 'Invalid completion flag')
            for i in self.order[:self.done]:
                require(np.isfinite(self.get(int(i))[0]).all(), f'Invalid cached states at row {i}')
            if self.state['complete']:
                require(digest(self.states_path) == self.state['states_sha256'], 'Completed cache checksum mismatch')
                require(digest(self.layout_path) == self.state['layout_sha256'], 'Layout checksum mismatch')
        else:
            require(shutil.disk_usage(path).free > int(np.prod(shape)) * 2 + 256 * 2**20, 'Insufficient disk space')
            np.savez(self.layout_path, lengths=self.lengths, offsets=self.offsets, order=self.order)
            self.array = np.lib.format.open_memmap(self.states_path, mode='w+', dtype=np.float16, shape=shape)
            self.done = 0
            self.state = {}
            self.commit(0)

    def get(self, i):
        start, end = self.offsets[i:i+2]
        # Right padding was checked against the real tokenizer for every row.
        mask = (np.arange(end-start) < self.lengths[i]).astype(np.int64)
        return self.array[start:end], mask

    def put(self, i, states, mask):
        target, expected_mask = self.get(i)
        require(states.shape == target.shape and states.dtype == np.float16, 'Unexpected state shape/dtype')
        require(np.array_equal(mask, expected_mask), 'Unexpected attention mask')
        require(np.isfinite(states).all(), 'Non-finite prefix states')
        target[:] = states

    def commit(self, done, complete=False):
        self.array.flush()
        with self.states_path.open('rb') as f:
            os.fsync(f.fileno())
        state = {'metadata': self.metadata, 'processed': done, 'complete': complete}
        if complete:
            require(done == len(self.lengths), 'Cannot finalize partial cache')
            state.update(states_sha256=digest(self.states_path), layout_sha256=digest(self.layout_path))
        atomic_json(self.state_path, state)
        self.done, self.state = done, state


def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        c = Cache(path, [9, 3, 8], 4, {'test': True})
        assert c.order.tolist() == [1, 2, 0]
        assert c.offsets.tolist() == [0, 16, 24, 32]
        def write(c, i):
            x, m = c.get(i)
            c.put(i, np.full(x.shape, i+1, dtype=np.float16), m)
        write(c, 1)
        c.commit(1)
        del c
        c = Cache(path, [9, 3, 8], 4, {'test': True})
        assert c.done == 1 and np.all(c.get(1)[0] == 2)
        for i in (2, 0):
            write(c, i)
        c.commit(3, complete=True)
        del c
        c = Cache(path, [9, 3, 8], 4, {'test': True})
        assert c.state['complete'] and c.get(0)[1].sum() == 9
        try:
            c.put(0, np.zeros((16,4), np.float16), np.ones(16, np.int64))
        except RuntimeError:
            pass
        else:
            raise AssertionError('Invalid mask accepted')
    print('Disk cache self-test (layout, mask, resume, completion): PASS', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir', type=Path, default=ROOT / 'prefix-cache-v1')
    p.add_argument('--checkpoint-every', type=int, default=64)
    p.add_argument('--self-test-only', action='store_true')
    args = p.parse_args()
    self_test()
    if args.self_test_only:
        return
    require(1 <= args.checkpoint_every <= 1024, 'Invalid checkpoint interval')
    import transformers
    from transformers import AutoModel, AutoTokenizer
    require(transformers.__version__ == '4.57.6', 'Unexpected Transformers version')
    require(torch.cuda.is_available(), 'CUDA required')
    pilot = runpy.run_path(str(PILOT))
    rows = pilot['read_rows']()
    torch.set_num_threads(2)
    torch.manual_seed(42)
    tok = AutoTokenizer.from_pretrained(pilot['MODEL'], revision=pilot['REVISION'], local_files_only=True, trust_remote_code=False)
    require(tok.padding_side == 'right', 'Expected right padding')
    lengths = []
    for i in range(0, len(rows), 128):
        enc = tok([r['masked_text'] for r in rows[i:i+128]], truncation=True, max_length=512, padding=False, return_length=True)
        lengths.extend(int(n) for n in enc['length'])
    require(len(lengths) == len(rows) and all(0 < n <= 512 for n in lengths), 'Invalid token lengths')
    metadata = dict(version='modernbert-prefix-cache-v1', csv_sha256=pilot['SHA'], model=pilot['MODEL'], revision=pilot['REVISION'],
        cut=24, width=1024, rows=len(rows), max_length=512, text_column='masked_text', dtype='float16',
        padding='right_multiple_8', mask='reconstructed_from_true_token_lengths', layout='csv_row_order_packed_tokens',
        processing_order='token_length_then_csv_index', batch_size=1, attention='sdpa',
        torch=str(torch.__version__), transformers=transformers.__version__, gpu=torch.cuda.get_device_name(0),
        pilot_sha256=digest(PILOT), production_eligible=False)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with (args.output_dir / 'writer.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cache = Cache(args.output_dir, lengths, 1024, metadata)
        print(f'Prefix cache: {cache.done}/{len(rows)} | tokens={cache.offsets[-1]} | states={cache.array.nbytes/2**30:.3f} GiB', flush=True)
        if cache.state['complete']:
            print('Existing complete cache verified: PASS', flush=True)
            return
        model = AutoModel.from_pretrained(pilot['MODEL'], revision=pilot['REVISION'], local_files_only=True,
            dtype=torch.float16, attn_implementation='sdpa', reference_compile=False,
            low_cpu_mem_usage=True, trust_remote_code=False, use_safetensors=True).requires_grad_(False).to('cuda').eval()
        require(len(model.layers) == 28 and model.config.hidden_size == 1024, 'Unexpected architecture')
        def inputs(i):
            return tok(rows[i]['masked_text'], return_tensors='pt', truncation=True, max_length=512,
                       padding=True, pad_to_multiple_of=8).to('cuda')
        train = [int(i) for i in cache.order if rows[i]['partition'] == 'train']
        sample = [train[int(j)] for j in np.linspace(0, len(train)-1, 8)]
        started = time.perf_counter()
        initial = cache.done
        done = initial
        with torch.no_grad():
            try:
                for pos in range(initial, len(rows)):
                    i = int(cache.order[pos])
                    batch = inputs(i)
                    h = pilot['prefix'](model, batch)
                    cache.put(i, h[0].cpu().numpy(), batch['attention_mask'][0].cpu().numpy())
                    del h, batch
                    done = pos + 1
                    if done % args.checkpoint_every == 0 or done == len(rows):
                        cache.commit(done)
                        print(f'{done}/{len(rows)} | {(done-initial)/max(time.perf_counter()-started,1e-9):.3f} docs/s', flush=True)
            except KeyboardInterrupt:
                cache.commit(done)
                print(f'Interrupted; saved {done}/{len(rows)}. Repeat the same command to resume.', flush=True)
                return
            # Validate actual disk-backed states, not only an in-memory simulation.
            for i in sample:
                batch = inputs(i)
                ref = model(**batch).last_hidden_state
                a, m = cache.get(i)
                h = torch.from_numpy(np.array(a, copy=True)).unsqueeze(0).to('cuda')
                mask = torch.from_numpy(m).unsqueeze(0).to('cuda')
                torch.testing.assert_close(mask, batch['attention_mask'], rtol=0, atol=0)
                out = pilot['tail'](model, h, mask)
                torch.testing.assert_close(out[mask.bool()], ref[mask.bool()], rtol=0, atol=0)
                torch.testing.assert_close(pilot['pool'](out, mask), pilot['pool'](ref, mask), rtol=0, atol=0)
            print('Actual disk cache -> tail parity: 8/8 PASS', flush=True)
        cache.commit(len(rows), complete=True)
        print(f'Peak allocated/reserved: {torch.cuda.max_memory_allocated()/2**20:.0f}/{torch.cuda.max_memory_reserved()/2**20:.0f} MiB')
        print(f'States SHA-256: {cache.state["states_sha256"]}')
        print(f'Layout SHA-256: {cache.state["layout_sha256"]}')
        print(f'Metadata: {cache.state_path}')
        print('Prefix cache: PASS (research only)', flush=True)


if __name__ == '__main__':
    main()
