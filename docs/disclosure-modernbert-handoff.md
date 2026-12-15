# ModernBERT disclosure research and active demo handoff

## Scope and status

This work investigates historical disclosure status (`Potentially` versus `Yes`) using VCDB incident narratives. `Potentially` means possible but unconfirmed disclosure, not a negative incident or a false alarm. There are no verified genuine-intake/outcome pairs. All exported models are research-only and are not calibrated for incoming employee reports.

The opt-in ModernBERT demo now replaces the disclosure classification step for eligible new jobs, persists its experimental result in the existing assessment JSONB, and displays it in the analyst UI. Kev and Qwen are unchanged. The legacy genuine-intake path remains available; experimental scores do not assign risk, priority, severity, or scored prescriptive actions and never overwrite analyst decisions. See [the demo deployment guide](disclosure-modernbert-demo.md).

## Data and experiment design

- Source: team historical VCDB CSV, derived from VCDB revision `9fab77d0493d542b4544bc2526341389d9e19f74`; input file `data/disclosure/historical-vcdb.csv`, SHA-256 `2c0dc761728e868ee6ac1155224212229d38c907fe01c598f122afcd0cb05f73`.
- Conservative targeted masking was independently reconstructed from the team handoff to reduce outcome leakage. It removed 15 short records, leaving 8,227 of 8,242 rows. No duplicate rows were removed. The matched CSV SHA-256 is `2cfa2480e3c82f87b86e2f7a478a81d04f61a4c4c64f58a4640c78847373099e`. Masking does not establish that all outcome leakage was removed.
- Chronological partitions: training through 2015, validation 2016–2018, historical test from 2019. Counts:

| Partition | Potentially | Yes | Total |
|---|---:|---:|---:|
| Train | 1,099 | 3,896 | 4,995 |
| Validation | 320 | 1,152 | 1,472 |
| Historical test | 128 | 1,632 | 1,760 |

Campaign IDs are mostly missing; campaign-level independence is not established. The test set is heavily imbalanced and has been inspected in prior research, so it is not an independent final benchmark. No hyperparameters or thresholds are selected using these historical test scores.

The encoder is `answerdotai/ModernBERT-large`, revision `45bb4654a4d5aaff24dd11d4781fa46d39bf8c13`, 28 layers, hidden width 1024. FP16 SDPA, right padding to multiples of eight, maximum 512 tokens, FP32 masked-mean pooling. StandardScaler is fitted only on training embeddings. Heads use uniform cross-entropy, AdamW and validation ROC-AUC checkpoint selection. Thresholds maximize validation equal-class macro F1 on a grid from 0.01 to 0.99; ties prefer proximity to 0.50 then the smaller threshold. F1* refers to macro F1 with inverse-frequency evaluation weights (equal total weight per class), not ordinary unweighted macro F1. Reported deviations are sample standard deviations across seeds, not confidence intervals.

### Frozen heads

Five seeds (42–46), CPU heads, batch size 64, at most 50 epochs, patience 5. Base head: 256 hidden units, dropout 0.2, LR 0.001, weight decay 0.01. Deep+: 512/256/64 hidden units, same optimizer settings. Regularized Deep+: same deeper architecture, dropout 0.4, LR 0.0003, weight decay 0.1. GELU activation. Regularized Deep+ was selected among frozen heads using mean validation F1*.

### Paired tail adaptation

The first 24 encoder layers are frozen and cached as packed FP16 token states (1.63 GiB, local only). The last four layers and final normalization reproduce the full encoder. The paired rank-0 and rank-16 arms share the same frozen encoder, train-only scaler, head structure (1024/256/2), batching and random seeds. LoRA uses independent Q and V updates in layers 24–27, with K and base weights unchanged; rank 16, alpha 32, 262,144 trainable adapter parameters. Adapter LR 0.0002, head LR 0.001, weight decay 0.01, microbatch 8, effective batch 64 except the final group, up to 3 epochs, patience 2. Three seeds (42–44); rank 8 and further seeds were deferred to limit compute. The custom adapters are not PEFT checkpoints.

## Results

Means across seeds; all test results are descriptive historical estimates.

| Model | Seeds | Val F1* | Val AUC | Test F1* (mean ± SD) | Test macro F1 | Test AUC | Potentially P / R (test) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Frozen base MLP | 5 | 0.6790 | 0.7463 | 0.6474 ± 0.0253 | 0.4759 | 0.7169 | 0.1248 / 0.6922 |
| Frozen Deep+ | 5 | 0.6882 | 0.7534 | 0.6547 ± 0.0242 | 0.5133 | 0.7133 | 0.1387 / 0.6219 |
| Frozen Regularized Deep+ | 5 | 0.7042 | 0.7659 | 0.6728 ± 0.0101 | 0.5194 | 0.7406 | 0.1448 / 0.6578 |
| Matched rank-0 control | 3 | 0.6753 | 0.7388 | 0.6588 ± 0.0295 | 0.4710 | 0.7351 | 0.1228 / 0.7318 |
| Matched LoRA rank 16 | 3 | 0.6888 | 0.7490 | 0.6919 ± 0.0132 | 0.5173 | 0.7617 | 0.1465 / 0.7135 |

| Seed | Control Val F1* | LoRA Val F1* | Control Test F1* | LoRA Test F1* | Control Test AUC | LoRA Test AUC |
|---|---:|---:|---:|---:|---:|---:|
| 42 | 0.6661 | 0.6786 | 0.6599 | 0.6948 | 0.7301 | 0.7689 |
| 43 | 0.6856 | 0.6915 | 0.6877 | 0.7033 | 0.7676 | 0.7770 |
| 44 | 0.6744 | 0.6964 | 0.6287 | 0.6775 | 0.7077 | 0.7392 |

Paired LoRA improved F1* and ROC-AUC at all three seeds. Mean test F1* increased by 0.0331 and mean AUC by 0.0266; rare-class recall fell by 0.0183. This is encouraging but not a significance claim. Regularized Deep+ remains the preferred demonstration candidate by validation F1* (seed 42 fixed for the demo, not selected on test). LoRA remains an alternative. The team handoff reports BGE-M3 frozen test F1* 0.6962 and AUC 0.7402 on a different masked cohort (8,177 rows); this comparison is descriptive only, not a controlled head-to-head result. Rare-class precision around 15% remains inadequate for autonomous decisions. The training data are retrospective, predominantly English, and not representative of genuine employee intake.

## Reproduction

Run from the repository root in an isolated Linux/WSL Python environment. Observed environment: Python 3.13.18, PyTorch 2.8.0+cu128, Transformers 4.57.6, scikit-learn 1.8.0, NumPy 2.5.5, NVIDIA GTX 1650 (4 GiB). Use compatible CUDA drivers and install the backend development requirements separately. Preserve the exact scripts and report metadata: cache and resume checks include source checksums and runtime versions. The team-provided historical CSV is a prerequisite; it is not committed here. Reconstruct it with the original team dataset-preparation workflow and verify its SHA-256 before proceeding. Use fresh output directories for a new run; do not overwrite existing artifacts. The initial encoder download requires network access.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python scripts/prepare-modernbert-disclosure.py
python scripts/modernbert-disclosure-embeddings.py --mode encode
python scripts/modernbert-disclosure-mlp.py --threads 2
python scripts/modernbert-disclosure-lora-smoke.py --rank 16 --tokens 512
python scripts/modernbert-disclosure-prefix.py --sample-size 8
python scripts/modernbert-disclosure-cache.py
for seed in 42 43 44; do
  for rank in 0 16; do
    python scripts/modernbert-disclosure-lora-train.py \
      --rank "$rank" --seed "$seed" --microbatch 8 --max-epochs 3 --patience 2 \
      --output-dir "data/disclosure/experiments/modernbert-v1/paired-quick-v1/rank-$rank-seed-$seed" || exit 1
  done
done
python scripts/modernbert-disclosure-export.py
OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 python scripts/modernbert-disclosure-mlp-tune.py --threads 4
python scripts/modernbert-disclosure-evaluate.py
OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 python scripts/modernbert-disclosure-mlp-export.py
```

Encoding defaults to batch size 1, as required by both training pipelines.
Both exporters write new bundles under `data/disclosure/experiments/modernbert-v1/exports/`
and refuse to overwrite existing directories. Evaluation reads the paired export
from there. To choose another location, pass `--output-dir PATH` to the exporter
and, for paired weights, `--export-dir PATH` to evaluation. The demo continues
to use the checked-in bundles under `research-artifacts/`.

The observed packed-cache build took about 39 minutes, full embedding extraction about 64 minutes, and each three-epoch paired run about 11 minutes (rank 0) or 21 minutes (rank 16), excluding startup. These are hardware-specific measurements. The two export directories contain 11 heads/adapter bundles (about 22 MiB in total), their manifests and SHA-256 hashes. The base encoder and tokenizer must be obtained at the pinned revision; no cache, raw narratives, per-row predictions or optimizer checkpoints should be committed. Check source/model licensing and team approval before distributing trained weights; this report is not a license determination.

## Quick start for the team

Prerequisites: Linux/WSL with CPU or CUDA accessible from the host, Docker Compose, a compatible Python 3.13 environment, and the exported heads/adapters at `research-artifacts/disclosure/modernbert-large/`. The pinned base encoder is downloaded separately, not stored in Git. The tested host environment was `~/.venvs/cyberguard-disclosure-modernbert`, with PyTorch 2.8.0+cu128, Transformers 4.57.6 and the normal backend requirements. For a new host, the following is a setup recipe; it was not independently replayed from a clean machine:

```bash
python3.13 -m venv "$HOME/.venvs/cyberguard-disclosure-modernbert"
source "$HOME/.venvs/cyberguard-disclosure-modernbert/bin/activate"
# Choose one wheel index: CPU for servers without CUDA, cu128 for compatible CUDA hosts.
python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu
# GPU alternative: python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r backend/python/requirements.txt transformers==4.57.6 safetensors accelerate
python -c 'import torch; print(torch.__version__, "CUDA" if torch.cuda.is_available() else "CPU")'
python -c 'from huggingface_hub import snapshot_download; snapshot_download("answerdotai/ModernBERT-large", revision="45bb4654a4d5aaff24dd11d4781fa46d39bf8c13")'
export PYTHONPATH="$PWD/backend/python" HF_HUB_OFFLINE=1
python -m cyberguard_ai.disclosure.modernbert --verify-artifacts research-artifacts/disclosure/modernbert-large
```

If weights have not been distributed, obtain the approved bundle from the model owner before running the verification command. The source dataset, training caches, optimizer states, local credentials, and base encoder cache are not included. Weight distribution requires confirmation of source/model license obligations and team approval.

From the repository root, start an isolated local stack:

```bash
bash docker/local-setup.sh up
```

Choose loopback, an unused web port (18090 was used in the test), development accounts, synthetic demo incidents, and a suitable inference thread limit (2 in the test). Review licenses and authorize preparation of the pinned Kev/Qwen artifacts. Once the normal worker is healthy, run:

```bash
bash docker/start-modernbert-demo.sh deep-plus 42 auto
```

Device selection defaults to `auto`: CUDA FP16 if available, otherwise CPU FP32. Use the third argument `cpu` or `cuda` to override. Explicit CUDA fails if unavailable; auto does not silently retry CUDA OOM. CPU inference needs no new weights or training, but its latency and prediction parity with the historical GPU evaluation still require measurement. See the demo guide for details.

The script locates the checkout's Compose project and rebuilds its AI and web
images using Docker's layer cache, including on an existing installation. It binds
the host service to the private bridge gateway, uses a dedicated token, checks
bridge reachability, updates the API and web containers if needed, recreates the
worker with the overlay, and runs an authenticated inference smoke.

Keep the terminal open. Sign in as a demo employee, submit a new synthetic disclosure incident, and open the completed AI Assessment as analyst. Initial demo passwords are local under `.local/full-stack/secrets/`; never commit them. For the alternate model, stop the host service with Ctrl+C and run `bash docker/start-modernbert-demo.sh lora 42`. Only one model service should be active on the demo port. The script does not reset the worker to legacy mode on exit; use the original Compose configuration to recreate the worker for rollback, as described in the demo guide. Use synthetic data only. Do not expose the HTTP model service publicly or to the LAN.

## Verification on the developer workstation, 15 December 2026

- All 11 artifacts passed metadata and tensor checks; six paired exports passed validation replay and full encoder sample checks, and five Deep+ exports reproduced saved validation predictions exactly.
- Full-encoder CLI inference passed for both Deep+ and LoRA. The local HTTP and Docker-to-host inference smokes passed for Deep+.
- Python backend: 137 tests passed, one dependency deprecation warning. Go HTTP API: `go test ./internal/httpapi/` passed. Frontend: Docker build, 14 targeted AssessmentFindings tests, and `tsc --noEmit` passed with Node 24.22.2 and npm 12.2.2.
- An isolated full Docker deployment on port 18090 reached healthy status for all eight containers. Real database migrations and demo-account seeding succeeded. The host bridge reachability and active worker inference checks passed after enabling the ModernBERT overlay. A synthetic account-access report returned Deep+ seed 42, Yes score 0.8874703645706177, validation threshold 0.70, and experimental class Yes; risk R0, no scored measures, `production_eligible=false`.
- A newly submitted synthetic incident, **Suspected customer data disclosure**, completed its initial AI Assessment in the analyst browser UI. The UI displayed ModernBERT-large + Regularized Deep+, seed 42, historical class Yes, threshold 0.70, and unassigned risk; the Kev category scores and Qwen draft brief were also visible. This confirms the job-to-UI path with a real model on the workstation. Independent direct SQL inspection, reload persistence, employee authorization regression on this live stack, and a full LoRA browser run have not yet been reported.
- Resource constraint: running multiple Kev/Qwen stacks exhausted WSL memory. Three AI containers from an older test stack were temporarily stopped (no volumes or data deleted), allowing the isolated demo to run. Docker CUDA passthrough was unavailable, so ModernBERT ran in WSL with the existing CUDA environment. New-machine bootstrap and production security/latency remain unverified.
- Before production adoption: obtain genuine intake/outcome pairs with an independent split, establish calibrated decision thresholds and human-review rules, evaluate multilingual and temporal generalization, validate the resource/latency budget and secure deployment, and complete independent regression and persistence checks. Do not bypass the genuine-intake artifact checks or interpret historical scores as confirmed breach probabilities.
