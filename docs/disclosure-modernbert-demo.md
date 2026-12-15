# Active ModernBERT disclosure demo

This opt-in path replaces the legacy disclosure classifier for newly processed
incident jobs. It is not a production risk model. Kev screening and the existing
Kev/Qwen triage and brief remain unchanged. The model was trained on historical
VCDB descriptions, with zero verified genuine-intake/outcome pairs. `Yes` and
`Potentially` are historical dataset classes, not verified outcomes.

## Data flow and compatibility

1. A worker obtains the immutable incident snapshot and runs normal screening.
2. For an eligible report, `AI_DISCLOSURE_BACKEND=modernbert` selects the local
   inference service. The expected format, rank and seed are checked. If the
   selected model is unavailable, the result is `not_scored` (no silent fallback).
3. The worker stores an `experimental` disclosure object in its ordinary
   `assessment_results.assessment` JSONB via the existing fenced `ai_finish_job`
   transaction. No database migration or backfill is required.
4. The existing read-only AI API returns the object after current staff
   authorization. The Assessment tab displays the historical class, score,
   threshold, variant, seed, encoder revision and weights SHA-256.
5. The research object has `risk_level=R0` (not assigned) and no scored stage-one
   measures. Evidence preservation and scope review are displayed as general
   investigation guidance. The existing Go scored-stage-two endpoint rejects
   experimental objects; it does not invent a priority or confirmed outcome.
   Existing analyst decisions, incident severity and category are not rewritten.

Legacy mode and disabled mode remain the defaults. The old classifier still
requires genuine-intake provenance and a validated high threshold. Historical
results are immutable: test using a **new synthetic report**, not a previously
completed incident.

Leave `AI_DISCLOSURE_RESEARCH_URL` unset to disable research calls in legacy
mode. Setting it enables shadow requests with the original description. Both
shadow and active requests require enabled disclosure in models mode, a dedicated
token and a loopback or RFC1918 IPv4 HTTP origin with an explicit port. Both
are disabled for TLS-required deployments.

## Local synthetic-data deployment

Prerequisites: the 11 exported artifacts, pinned cached ModernBERT-large encoder,
research ML environment (CPU or CUDA, Transformers 4.57.6, PyTorch 2.8.0), the
normal local CyberGuard database/Go/Kev/Qwen stack, and a Docker bridge address
reachable from its worker. CUDA inside Docker is not required: the inference
service runs on the Linux/WSL host. Do not bind it to a LAN/public address or expose
it via Caddy. Do not send real employee reports over this demo HTTP link.

Use a disposable local stack, not production or a shared database. First start
its normal stack according to `docs/docker-setup.md`. For a full local setup,
`docker/local-setup.sh up` creates a project scoped to the checkout; use a free
web port and synthetic demo accounts. The ordinary setup script does not add
this optional overlay. Do not remove unrelated containers or volumes.

From the repo root, set `PROJECT` to the explicitly selected disposable project.
Inspect its `edge` bridge gateway (the worker joins that network):

```bash
PROJECT=your-disposable-project
BRIDGE_IP=$(docker network inspect "${PROJECT}_edge" \
  --format '{{(index .IPAM.Config 0).Gateway}}')
ip -4 addr show | grep -F " $BRIDGE_IP/"
mkdir -p .local/disclosure-modernbert
umask 077
TOKEN_FILE="$PWD/.local/disclosure-modernbert/token"
if [ ! -e "$TOKEN_FILE" ]; then
    python -c 'import secrets; print(secrets.token_urlsafe(32))' > "$TOKEN_FILE"
fi
chmod 640 "$TOKEN_FILE"
```

Ensure the token file's group is the same group as `DOCKER_SECRET_GID` (normally
`id -g`). The host service and worker must read this dedicated token. Never
commit it or reuse the Go worker token. Start the model in a separate terminal:

```bash
source "$HOME/.venvs/cyberguard-disclosure-modernbert/bin/activate"
export PYTHONPATH="$PWD/backend/python" HF_HUB_OFFLINE=1
export AI_DISCLOSURE_RESEARCH_DEVICE=auto
export AI_DISCLOSURE_RESEARCH_TOKEN_FILE="$TOKEN_FILE"
export AI_DISCLOSURE_RESEARCH_ARTIFACT="$PWD/research-artifacts/disclosure/modernbert-large/mlp-deep-plus-v1/seed-42"
python -m uvicorn cyberguard_ai.disclosure.research_service:app \
    --host "$BRIDGE_IP" --port 18091 --workers 1 --no-access-log
```

Set `BRIDGE_IP` and `TOKEN_FILE` in both terminals (they are shell-local).
In the Compose terminal, preserve the base project's existing environment,
project name, image tags, bind ports, secret directories and Compose file list.
Append `-f compose.disclosure-modernbert.yaml` **after** the ordinary overlays;
do not combine it with `compose.disclosure.yaml`.

```bash
export AI_DISCLOSURE_RESEARCH_URL="http://$BRIDGE_IP:18091"
export AI_DISCLOSURE_RESEARCH_TOKEN_HOST_FILE="$TOKEN_FILE"
export AI_DISCLOSURE_RESEARCH_VARIANT=deep-plus
export AI_DISCLOSURE_RESEARCH_SEED=42
```

Validate the complete Compose configuration before recreating only the
selected demo project's `ai-worker`, `ai-api` and `web` with the updated
images. Example for the basic development overlay (use the actual selected
project's existing image tags and exported secret paths; full setup uses
`compose.full.yaml` rather than `compose.dev.yaml`):

```bash
docker compose -p "$PROJECT" -f compose.yaml -f compose.dev.yaml \
    -f compose.ai.yaml -f compose.disclosure-modernbert.yaml config --quiet
docker build -t cyberguard-ai:local -f backend/python/Dockerfile .
docker build -t "${DOCKER_WEB_IMAGE:-cyberguard-web:local}" -f frontend/Dockerfile .
docker compose -p "$PROJECT" -f compose.yaml -f compose.dev.yaml \
    -f compose.ai.yaml -f compose.disclosure-modernbert.yaml up -d --no-deps ai-worker ai-api web
```

The host bridge reachability from the ordinary worker network must be checked
on the target machine. A host-network client smoke does not prove that route.
If the bridge is not reachable, do not disable network isolation or publish the
service publicly just to pass the test. Diagnose the selected project's route.

For LoRA use `paired-quick-v1/rank-16-seed-42` as the service artifact and
`AI_DISCLOSURE_RESEARCH_VARIANT=lora` in Compose. Restart the service and recreate
only the demo worker to select it. Seed 42 is fixed for demonstration, not
chosen by historical test metrics. Other exported seeds are available. Rollback:
stop the host inference service and recreate the demo worker without the active
overlay; existing assessment rows remain intact. Remove the local demo token
only after the demo is stopped.

## Device selection (CPU-only hosts)

The host inference service selects CUDA FP16 when available, otherwise CPU
FP32. Explicit `cpu` or `cuda` overrides automatic selection; an explicit
CUDA request fails if CUDA is unavailable. Auto does not retry failed CUDA
loads on CPU (e.g. GPU OOM); restart explicitly with `cpu` if appropriate.
On a CPU-only host install PyTorch 2.8.0 using the CPU wheel index:

```bash
python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu
```

See the handoff guide for the remaining dependencies and pinned encoder download.
After normal local setup, use `bash docker/start-modernbert-demo.sh deep-plus 42 auto`
(or `lora 42 auto`); the third argument may also be `cpu` or `cuda`.
The CLI also accepts `--device cpu`. `/readyz` and the service prediction
include actual device and dtype; the worker's saved assessment schema is unchanged.
Active inference uses the worker's configured `AI_REQUEST_TIMEOUT` (180 seconds
by default); the shadow timeout remains unchanged. The startup script allows
up to 150 readiness attempts. Measure resource use and latency on the target host.
CPU FP32 can change scores or threshold decisions relative to CUDA FP16;
training artifacts and historical thresholds are unchanged, and the original
metrics have not been independently reproduced on CPU. This is still a local
synthetic-only demo, not a production or TLS-required deployment.

## Acceptance checks

- Run focused Python tests and frontend parser/render tests. Verify the Go scored
  rules reject the experimental branch.
- Check `/readyz` on the host bridge and authenticated `/predict` using a
  synthetic description. Confirm the selected worker can reach the same endpoint
  over its normal Compose network (no `--network host` shortcut).
- Submit a **new** synthetic disclosure-related incident as employee; wait for its
  initial job to complete. If Kev abstains, observe the reason; do not lower a
  screening threshold merely to manufacture a successful result.
- Open that incident as analyst in Assessment. Verify `experimental`, model
  identity, score and threshold match the stored API response. Reload the page;
  the result must persist. Verify employee cannot read the AI result.
- Verify no severity/category/outcome is changed by the prediction and no
  priority or scored prescriptive action is invented. Repeat for LoRA.
- Stop only the demo inference service; a new eligible job should still persist
  triage and brief with `not_scored/model_unavailable`, not a fabricated score.

Validation during patch development: 136 Python tests passed with one existing
TLS test deselected because psycopg is missing in the development sandbox;
strict TypeScript checking of the assessment parser and its imported local
modules passed. The synthetic loader self-test passed. The added full frontend
and Go regression tests must be run with the repository's pinned toolchains.
Real PostgreSQL, rebuilt images, worker bridge connectivity and browser E2E
were not exercised in the patch-development sandbox. Prior CLI, local HTTP and
host-network Docker-client smokes were for the previous shadow-mode code.
