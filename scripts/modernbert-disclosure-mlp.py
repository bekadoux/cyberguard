#!/usr/bin/env python3
"""Research-only MLP over verified frozen ModernBERT-large embeddings.

Run from the experiment worktree. No worker integration or model export.
"""
import argparse
import csv
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np
import sklearn
import torch
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, brier_score_loss,
                             confusion_matrix, f1_score, precision_score, recall_score,
                             roc_auc_score, average_precision_score)
from sklearn.preprocessing import StandardScaler
from torch import nn

ROOT = Path('data/disclosure/experiments/modernbert-v1')
SHA = '2cfa2480e3c82f87b86e2f7a478a81d04f61a4c4c64f58a4640c78847373099e'
STEM = 'modernbert-large-masked_text-fp16'
SEEDS = (42, 43, 44, 45, 46)
COUNTS = {'train': (1099, 3896), 'validation': (320, 1152), 'test': (128, 1632)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def load_data(root):
    csv_path = root / 'matched-vcdb.csv'
    digest = sha256(csv_path)
    require(digest == SHA, f'Unexpected CSV SHA-256: {digest}')
    with csv_path.open(encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 8227 and len({r['incident_id'] for r in rows}) == 8227, 'Invalid rows or IDs')
    require(all(r['data_kind'] == 'historical_vcdb' for r in rows), 'Unexpected data kind')
    require(all(r['disclosure_status'] in ('Potentially', 'Yes') for r in rows), 'Unexpected label')
    counts = Counter((r['partition'], r['disclosure_status']) for r in rows)
    require(counts == Counter({(p, label): c for p, pair in COUNTS.items()
                              for label, c in zip(('Potentially', 'Yes'), pair)}), 'Unexpected partition/class counts')
    require(all(r['partition'] == ('train' if int(r['incident_year']) <= 2015 else
                                  'validation' if int(r['incident_year']) <= 2018 else 'test')
                for r in rows), 'Chronological split mismatch')
    cache = root / 'embeddings' / (STEM + '.npy')
    state_path = cache.with_suffix('.json')
    state = json.loads(state_path.read_text(encoding='utf-8'))
    expected = dict(version='frozen-sdpa-fp16-v1', csv_sha256=digest, rows=8227, width=1024,
                    model='answerdotai/ModernBERT-large', revision='45bb4654a4d5aaff24dd11d4781fa46d39bf8c13',
                    text_column='masked_text', max_length=512, order='csv_row_order',
                    pooling='masked_mean_fp32', padding='dynamic_multiple_8', batch_size=1,
                    production_eligible=False)
    require(state.get('complete') is True and state.get('processed') == len(rows), 'Embedding extraction incomplete')
    metadata = state['metadata']
    require(all(metadata.get(k) == v for k, v in expected.items()), 'Embedding metadata mismatch')
    x = np.load(cache, allow_pickle=False)
    require(x.shape == (8227, 1024) and x.dtype == np.float32 and np.isfinite(x).all(), 'Invalid embedding matrix')
    require(np.all(np.linalg.norm(x, axis=1) > 0), 'Zero embedding row')
    y = np.array([int(r['disclosure_status'] == 'Yes') for r in rows], dtype=np.int64)
    parts = np.array([r['partition'] for r in rows])
    ids = np.array([r['incident_id'] for r in rows])
    indices = {p: np.flatnonzero(parts == p) for p in COUNTS}
    scaler = StandardScaler().fit(x[indices['train']])
    datasets = {p: (torch.from_numpy(scaler.transform(x[ix]).astype(np.float32)),
                    torch.from_numpy(y[ix])) for p, ix in indices.items()}
    require(all(torch.isfinite(pair[0]).all().item() for pair in datasets.values()), 'Invalid scaled embeddings')
    provenance = {'csv_sha256': digest, 'embeddings_sha256': sha256(cache), 'embedding_metadata': metadata,
                  'split_counts_potentially_yes': COUNTS, 'label_order': ['Potentially', 'Yes']}
    return datasets, {p: ids[ix] for p, ix in indices.items()}, provenance


def equal_weights(y):
    y = np.asarray(y, dtype=np.int64)
    counts = np.bincount(y, minlength=2)
    require(len(counts) == 2 and np.all(counts > 0), 'Both labels required')
    return len(y) / (2 * counts[y])


def choose_threshold(y, scores):
    """Validation only. Ties: closest to 0.50, then smaller cutoff."""
    weights = equal_weights(y)
    best = None
    for k in range(1, 100):
        t = k / 100
        pred = (scores >= t).astype(np.int64)
        f = float(f1_score(y, pred, labels=[0, 1], average='macro', sample_weight=weights, zero_division=0))
        key = (round(f, 12), -abs(k - 50), -k)
        if best is None or key > best[0]:
            best = (key, t)
    return best[1]


def metrics(y, scores, threshold):
    y = np.asarray(y)
    scores = np.asarray(scores)
    require(np.isfinite(scores).all() and np.all((scores >= 0) & (scores <= 1)), 'Invalid scores')
    pred = (scores >= threshold).astype(np.int64)
    return {
        'threshold_yes': float(threshold),
        'f1_equal_class': float(f1_score(y, pred, labels=[0, 1], average='macro', sample_weight=equal_weights(y), zero_division=0)),
        'f1_macro': float(f1_score(y, pred, labels=[0, 1], average='macro', zero_division=0)),
        'accuracy': float(accuracy_score(y, pred)),
        'balanced_accuracy': float(balanced_accuracy_score(y, pred)),
        'roc_auc': float(roc_auc_score(y, scores)),
        'potentially_average_precision': float(average_precision_score(1-y, 1-scores)),
        'potentially_precision': float(precision_score(y, pred, pos_label=0, zero_division=0)),
        'potentially_recall': float(recall_score(y, pred, pos_label=0, zero_division=0)),
        'yes_precision': float(precision_score(y, pred, pos_label=1, zero_division=0)),
        'yes_recall': float(recall_score(y, pred, pos_label=1, zero_division=0)),
        'brier': float(brier_score_loss(y, scores)),
        'confusion_matrix': confusion_matrix(y, pred, labels=[0, 1]).tolist(),
    }


class Head(nn.Sequential):
    def __init__(self, width=1024):
        super().__init__(nn.Dropout(0.2), nn.Linear(width, 256), nn.GELU(),
                         nn.Dropout(0.2), nn.Linear(256, 2))


@torch.inference_mode()
def predict(model, x):
    model.eval()
    scores = torch.cat([model(b).softmax(dim=1)[:, 1] for b in x.split(256)]).numpy()
    require(np.isfinite(scores).all(), 'Non-finite model predictions')
    return scores


def fit_one(datasets, seed, max_epochs=50, patience=5):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    generator = torch.Generator().manual_seed(seed)
    x, y = datasets['train']
    vx, vy = datasets['validation']
    model = Head(x.shape[1])
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=0.01)
    criterion = nn.CrossEntropyLoss()
    best_auc, best_epoch, best_state = -1.0, 0, None
    history = []
    for epoch in range(1, max_epochs + 1):
        model.train()
        total = 0.0
        for ix in torch.randperm(len(x), generator=generator).split(64):
            optimizer.zero_grad(set_to_none=True)
            loss = criterion(model(x[ix]), y[ix])
            require(torch.isfinite(loss).item(), 'Non-finite loss')
            loss.backward()
            optimizer.step()
            total += loss.item() * len(ix)
        auc = float(roc_auc_score(vy.numpy(), predict(model, vx)))
        history.append({'epoch': epoch, 'train_loss': total/len(x), 'validation_auc': auc})
        if auc > best_auc + 1e-12:
            best_auc, best_epoch = auc, epoch
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        if epoch - best_epoch >= patience:
            break
    require(best_state is not None, 'No valid checkpoint')
    model.load_state_dict(best_state)
    val_scores = predict(model, vx)
    t = choose_threshold(vy.numpy(), val_scores)
    return model, {'seed': seed, 'best_epoch': best_epoch, 'epochs_run': len(history),
                   'threshold_yes': t, 'validation': metrics(vy.numpy(), val_scores, t),
                   'history': history}, val_scores


def summarize(runs, partition):
    keys = [k for k, v in runs[0][partition].items() if isinstance(v, (int, float))]
    return {k: {'mean': float(np.mean([r[partition][k] for r in runs])),
                'sample_sd': float(np.std([r[partition][k] for r in runs], ddof=1))} for k in keys}


def atomic_json(path, obj):
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(obj, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    tmp.replace(path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=ROOT)
    p.add_argument('--output-dir', type=Path, default=None)
    p.add_argument('--threads', type=int, default=2)
    p.add_argument('--validation-only', action='store_true', help='Do not evaluate or save test predictions')
    args = p.parse_args()
    require(1 <= args.threads <= 8, 'threads must be 1..8')
    torch.set_num_threads(args.threads)
    torch.use_deterministic_algorithms(True)
    datasets, ids, provenance = load_data(args.root)
    print('Dataset and completed embedding cache verified.', flush=True)
    print('Train-only StandardScaler: PASS', flush=True)
    output = args.output_dir or args.root / 'mlp-base-v1'
    output.mkdir(parents=True, exist_ok=False)
    report = {'protocol': 'frozen-modernbert-large-mlp256-cpu-v1', 'status': 'running',
              'provenance': provenance, 'versions': {'torch': str(torch.__version__), 'numpy': np.__version__, 'sklearn': sklearn.__version__},
              'config': {'device': 'cpu', 'threads': args.threads, 'seeds': SEEDS, 'hidden': 256,
                         'dropout': 0.2, 'optimizer': 'AdamW', 'lr': 0.001, 'weight_decay': 0.01,
                         'batch_size': 64, 'max_epochs': 50, 'patience': 5, 'training_weights': 'uniform',
                         'checkpoint': 'validation ROC-AUC', 'threshold': 'validation equal-class macro-F1, grid 0.01..0.99; ties nearest 0.50 then smaller',
                         'scaling': 'train only', 'validation_only': args.validation_only},
              'historical_test_independent': False, 'production_eligible': False, 'verified_intake_pairs': 0,
              'runs': []}
    report_path = output / 'report.json'
    atomic_json(report_path, report)
    # Fix all five checkpoints and cutoffs using validation before evaluating test.
    fitted = []
    for seed in SEEDS:
        model, run, val_scores = fit_one(datasets, seed)
        report['runs'].append(run)
        fitted.append((model, run, val_scores))
        atomic_json(report_path, report)
        v = run['validation']
        print(f"Seed {seed} | epoch {run['best_epoch']}/{run['epochs_run']} | t={run['threshold_yes']:.2f} | Val F1*={v['f1_equal_class']:.4f} | Val AUC={v['roc_auc']:.4f}", flush=True)
    for model, run, val_scores in fitted:
        arrays = {'validation_ids': ids['validation'], 'validation_y': datasets['validation'][1].numpy(),
                  'validation_yes_score': val_scores}
        if not args.validation_only:
            tx, ty = datasets['test']
            scores = predict(model, tx)
            run['test'] = metrics(ty.numpy(), scores, run['threshold_yes'])
            arrays.update(test_ids=ids['test'], test_y=ty.numpy(), test_yes_score=scores)
            t = run['test']
            print(f"Seed {run['seed']} | Test F1*={t['f1_equal_class']:.4f} | F1={t['f1_macro']:.4f} | AUC={t['roc_auc']:.4f} | Potentially P/R={t['potentially_precision']:.4f}/{t['potentially_recall']:.4f}", flush=True)
        np.savez_compressed(output / f"seed-{run['seed']}-scores.npz", **arrays)
        atomic_json(report_path, report)
    report['summary'] = {'validation': summarize(report['runs'], 'validation')}
    if not args.validation_only:
        report['summary']['test'] = summarize(report['runs'], 'test')
    report['status'] = 'complete'
    atomic_json(report_path, report)
    print('\n========== FIVE-SEED SUMMARY (mean +/- sample SD) ==========')
    for part, values in report['summary'].items():
        print(part.upper())
        for key, value in values.items():
            print(f"  {key}: {value['mean']:.4f} +/- {value['sample_sd']:.4f}")
    print(f'\nReport: {report_path}')
    print('Research-only scores; no deployable model exported. MLP baseline: PASS')


if __name__ == '__main__':
    main()
