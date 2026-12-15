#!/usr/bin/env python3
"""Research-only frozen ModernBERT embeddings; benchmark and resumable extraction."""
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
EXPECTED_SHA = '2cfa2480e3c82f87b86e2f7a478a81d04f61a4c4c64f58a4640c78847373099e'
MAX_LENGTH = 512
WIDTH = 1024
VERSION = 'frozen-sdpa-fp16-v1'
MIB = 1024 ** 2


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_rows(path, expected_sha):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    require(digest == expected_sha, f'Unexpected CSV SHA-256: {digest}')
    with path.open(encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 8227, 'Expected 8227 matched rows')
    require(len({r['incident_id'] for r in rows}) == len(rows), 'Duplicate IDs')
    require(all(r['data_kind'] == 'historical_vcdb' for r in rows), 'Unexpected data kind')
    require(all(r['masked_text'].strip() for r in rows), 'Empty masked text')
    require(all(r['disclosure_status'] in ('Yes', 'Potentially') for r in rows), 'Unknown label')
    require({p: sum(r['partition'] == p for r in rows) for p in ('train', 'validation', 'test')}
            == {'train': 4995, 'validation': 1472, 'test': 1760}, 'Unexpected split')
    return rows, digest


def ordered_indices(rows, column, partition=None):
    # Character count is only a padding-efficiency heuristic, not a feature.
    return sorted((i for i, r in enumerate(rows) if partition is None or r['partition'] == partition),
                  key=lambda i: (len(rows[i][column]), i))


def benchmark_indices(rows, column, count):
    ordered = ordered_indices(rows, column, 'train')
    require(2 <= count <= len(ordered), 'Invalid benchmark sample size')
    # Deterministic length quantiles, including longest training text.
    return [ordered[int(k)] for k in np.linspace(0, len(ordered)-1, count)]


def pool(hidden, attention_mask):
    mask = attention_mask.unsqueeze(-1).float()
    return (hidden.float() * mask).sum(1) / mask.sum(1).clamp(min=1)


class Encoder:
    def __init__(self):
        import transformers
        from transformers import AutoModel, AutoTokenizer
        require(torch.cuda.is_available(), 'CUDA is unavailable')
        self.transformers_version = transformers.__version__
        self.tokenizer = AutoTokenizer.from_pretrained(
            MODEL, revision=REVISION, trust_remote_code=False, local_files_only=True)
        self.model = AutoModel.from_pretrained(
            MODEL, revision=REVISION, dtype=torch.float16,
            attn_implementation='sdpa', reference_compile=False,
            low_cpu_mem_usage=True, trust_remote_code=False,
            use_safetensors=True, local_files_only=True)
        self.model.requires_grad_(False).to('cuda').eval()
        require(self.model.config.hidden_size == WIDTH, 'Unexpected hidden size')

    def __call__(self, texts):
        inputs = self.tokenizer(texts, return_tensors='pt', truncation=True,
                                max_length=MAX_LENGTH, padding=True,
                                pad_to_multiple_of=8).to('cuda')
        with torch.inference_mode():
            embedding = pool(self.model(**inputs).last_hidden_state, inputs['attention_mask'])
            array = embedding.cpu().numpy()
        require(array.shape == (len(texts), WIDTH), 'Unexpected embedding shape')
        require(np.isfinite(array).all(), 'Non-finite embeddings')
        return array, int(inputs['input_ids'].shape[1])


def benchmark(encoder, rows, column, sizes, count):
    ids = benchmark_indices(rows, column, count)
    texts = [rows[i][column] for i in ids]
    print(f'Benchmark: {len(texts)} identical Train-only texts, length quantiles, including longest', flush=True)
    # Warm up one short input outside measurement.
    encoder(texts[:1])
    for batch in sizes:
        torch.cuda.empty_cache()
        torch.cuda.synchronize()
        free, _ = torch.cuda.mem_get_info()
        torch.cuda.reset_peak_memory_stats()
        started = time.perf_counter()
        longest = 0
        try:
            for i in range(0, len(texts), batch):
                _, tokens = encoder(texts[i:i+batch])
                longest = max(longest, tokens)
            torch.cuda.synchronize()
        except torch.cuda.OutOfMemoryError:
            print(f'Batch {batch}: CUDA OOM; stopping benchmark', flush=True)
            return
        elapsed = time.perf_counter() - started
        print(f'Batch {batch}: {elapsed:.2f}s | {len(texts)/elapsed:.3f} docs/s | '
              f'peak allocated {torch.cuda.max_memory_allocated()/MIB:.0f} MiB | '
              f'peak reserved {torch.cuda.max_memory_reserved()/MIB:.0f} MiB | '
              f'free before {free/MIB:.0f} MiB | max padded tokens {longest} | PASS', flush=True)
    print('Benchmark complete. Select a batch size with memory headroom.', flush=True)


def write_state(path, state):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def extract(encoder, rows, column, digest, batch, output):
    output.mkdir(parents=True, exist_ok=True)
    stem = f'modernbert-large-{column}-fp16'
    data_path = output / f'{stem}.npy'
    state_path = output / f'{stem}.json'
    order = ordered_indices(rows, column)
    metadata = {
        'version': VERSION, 'csv_sha256': digest, 'rows': len(rows), 'width': WIDTH,
        'model': MODEL, 'revision': REVISION, 'text_column': column,
        'max_length': MAX_LENGTH, 'batch_size': batch, 'padding': 'dynamic_multiple_8',
        'pooling': 'masked_mean_fp32', 'order': 'csv_row_order',
        'processing_order': 'length_then_csv_index',
        'torch': str(torch.__version__), 'transformers': encoder.transformers_version,
        'gpu': torch.cuda.get_device_name(0), 'production_eligible': False,
    }
    if state_path.exists() or data_path.exists():
        require(state_path.exists() and data_path.exists(), 'Incomplete cache pair; use a new --output-dir')
        state = json.loads(state_path.read_text(encoding='utf-8'))
        require(state.get('metadata') == metadata, 'Cache configuration differs; use same arguments or new --output-dir')
        done = state['processed']
        require(type(done) is int and 0 <= done <= len(rows), 'Invalid cache cursor')
        require(done == len(rows) or done % batch == 0, 'Invalid batch boundary')
        array = np.load(data_path, mmap_mode='r+', allow_pickle=False)
        require(array.shape == (len(rows), WIDTH) and array.dtype == np.float32, 'Invalid cache array')
        require(np.isfinite(array[order[:done]]).all(), 'Invalid completed embeddings')
    else:
        array = np.lib.format.open_memmap(data_path, mode='w+', dtype=np.float32,
                                          shape=(len(rows), WIDTH))
        array[:] = np.nan
        array.flush()
        done = 0
        write_state(state_path, {'metadata': metadata, 'processed': done, 'complete': False})
    print(f'Embedding cache: {data_path}; resuming at {done}/{len(rows)}', flush=True)
    started = time.perf_counter()
    initial = done
    last_report = done
    for start in range(done, len(rows), batch):
        indices = order[start:start+batch]
        vectors, _ = encoder([rows[i][column] for i in indices])
        array[indices] = vectors
        array.flush()
        done = start + len(indices)
        write_state(state_path, {'metadata': metadata, 'processed': done, 'complete': done == len(rows)})
        if done - last_report >= 64 or done == len(rows):
            elapsed = time.perf_counter() - started
            print(f'{done}/{len(rows)} | {(done-initial)/max(elapsed, 1e-9):.3f} docs/s', flush=True)
            last_report = done
    require(np.isfinite(array).all(), 'Incomplete/non-finite final array')
    print(f'Embedding extraction PASS: {array.shape}, {array.dtype}', flush=True)
    print(f'Metadata: {state_path}', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=['benchmark', 'encode'], default='benchmark')
    p.add_argument('--csv', type=Path, default=DATA)
    p.add_argument('--expected-sha256', default=EXPECTED_SHA)
    p.add_argument('--text-column', choices=['masked_text', 'historical_text'], default='masked_text')
    p.add_argument('--batch-size', type=int, default=1,
                   help='Use 1 (default) for the frozen and paired training pipelines')
    p.add_argument('--batch-sizes', type=int, nargs='+', default=[1, 2, 4, 8])
    p.add_argument('--sample-size', type=int, default=16)
    p.add_argument('--output-dir', type=Path, default=DATA.parent / 'embeddings')
    args = p.parse_args()
    require(1 <= args.batch_size <= 64 and all(1 <= b <= 64 for b in args.batch_sizes), 'Invalid batch size')
    rows, digest = read_rows(args.csv, args.expected_sha256)
    print(f'CSV verified: {len(rows)} rows; SHA-256 {digest}', flush=True)
    torch.manual_seed(42)
    free, total = torch.cuda.mem_get_info() if torch.cuda.is_available() else (0, 0)
    print(f'GPU free/total before loading: {free/MIB:.0f}/{total/MIB:.0f} MiB', flush=True)
    encoder = Encoder()
    if args.mode == 'benchmark':
        benchmark(encoder, rows, args.text_column, args.batch_sizes, args.sample_size)
    else:
        extract(encoder, rows, args.text_column, digest, args.batch_size, args.output_dir)


if __name__ == '__main__':
    main()
