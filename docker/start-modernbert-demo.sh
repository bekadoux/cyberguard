#!/usr/bin/env bash
# Activate the local synthetic-data ModernBERT demo in this checkout only.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
root=$(pwd -P)
variant=${1:-deep-plus}
seed=${2:-42}
export AI_DISCLOSURE_RESEARCH_DEVICE="${3:-${AI_DISCLOSURE_RESEARCH_DEVICE:-auto}}"
case "$AI_DISCLOSURE_RESEARCH_DEVICE" in
    auto|cpu|cuda) ;;
    *) echo "Device must be auto, cpu or cuda" >&2; exit 2 ;;
esac
case "$variant:$seed" in
    deep-plus:4[2-6]) artifact="mlp-deep-plus-v1/seed-$seed" ;;
    lora:4[2-4]) artifact="paired-quick-v1/rank-16-seed-$seed" ;;
    *) echo 'Usage: bash docker/start-modernbert-demo.sh [deep-plus|lora] [seed] [auto|cpu|cuda]' >&2; exit 2 ;;
esac
fail() { printf '%s\n' "$*" >&2; exit 1; }
state="$root/.local/full-stack"
[[ -f "$state/settings" && ! -L "$state/settings" ]] || fail 'Finish docker/local-setup.sh up first.'
mapfile -t settings < "$state/settings"
[[ ${settings[0]:-} == 127.0.0.1 && ${settings[3]:-} == true ]] || fail 'Only a loopback synthetic-demo stack is supported.'
export LOCAL_BIND_IP="${settings[0]}" LOCAL_WEB_PORT="${settings[1]}" DEMO_INCIDENTS_ENABLED="${settings[3]}"
DOCKER_SECRET_GID=$(id -g)
LOCAL_OPERATOR_UID=$(id -u)
export DOCKER_SECRET_GID LOCAL_OPERATOR_UID
export DOCKER_SECRETS_DIR="$state/secrets" LOCAL_MODEL_DIR="$root/.local/full-stack-models"
digest=$(printf '%s' "$root" | sha256sum)
project="cyberguard-full-${digest:0:16}"
export DOCKER_GO_IMAGE="cyberguard-go:$project" DOCKER_WEB_IMAGE="cyberguard-web:$project"
export LOCAL_AI_IMAGE="cyberguard-ai:$project" LOCAL_KEV_IMAGE="cyberguard-kev:$project" LOCAL_PREPARE_IMAGE="cyberguard-prepare-models:$project"
export AI_MODE=models
unset COMPOSE_FILE COMPOSE_PROFILES COMPOSE_PROJECT_NAME COMPOSE_ENV_FILES COMPOSE_REMOVE_ORPHANS COMPOSE_IGNORE_ORPHANS
context=$(docker context show)
endpoint=${DOCKER_HOST:-}
if [[ -n ${DOCKER_CONTEXT:-} || -z $endpoint ]]; then endpoint=$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}'); fi
[[ $endpoint == unix:///* ]] || fail 'Use the local Docker engine.'
source docker/ai/inference-cpus.sh
valid_inference_threads "${settings[4]:-all}" || fail 'Invalid saved inference threads.'
configure_inference_resources "${settings[4]:-all}" 256
base=(docker compose --env-file /dev/null --project-directory "$root" --project-name "$project" -f compose.yaml -f compose.ai.yaml -f compose.full.yaml --profile ai-models)
worker=$("${base[@]}" ps -q ai-worker)
[[ -n $worker ]] || fail 'Demo worker is not running. Finish local-setup first.'
[[ $(docker inspect "$worker" --format '{{.State.Health.Status}}') == healthy ]] || fail 'Demo worker is not healthy yet.'
bridge=$(docker network inspect "${project}_edge" --format '{{(index .IPAM.Config 0).Gateway}}')
if [[ -z $bridge ]] || ! ip -4 addr show | grep -F " $bridge/" >/dev/null; then
    fail 'Cannot find the demo bridge address on this host.'
fi
python="$HOME/.venvs/cyberguard-disclosure-modernbert/bin/python"
[[ -x $python ]] || fail 'Research Python environment is missing.'
export PYTHONPATH="$root/backend/python" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export AI_DISCLOSURE_RESEARCH_ARTIFACT="$root/research-artifacts/disclosure/modernbert-large/$artifact"
[[ -f "$AI_DISCLOSURE_RESEARCH_ARTIFACT/model.safetensors" ]] || fail 'Selected artifact is missing.'
localdir="$root/.local/disclosure-modernbert"
umask 077
mkdir -p "$localdir"
exec 9>"$localdir/activation.lock"
flock -n 9 || fail 'Another demo inference process is already running.'
token="$localdir/token"
[[ ! -L $token && ( ! -e $token || -f $token ) ]] || fail 'Invalid demo token file.'
if [[ ! -e $token ]]; then "$python" -c 'import secrets; print(secrets.token_urlsafe(32))' > "$token"; fi
chmod 640 "$token"
[[ $(stat -c %g "$token") == "$DOCKER_SECRET_GID" ]] || fail 'Demo token group must match DOCKER_SECRET_GID.'
unset AI_DISCLOSURE_RESEARCH_TOKEN
export AI_DISCLOSURE_RESEARCH_TOKEN_FILE="$token" AI_DISCLOSURE_RESEARCH_TOKEN_HOST_FILE="$token"
export AI_DISCLOSURE_RESEARCH_URL="http://$bridge:18091" AI_DISCLOSURE_RESEARCH_VARIANT="$variant" AI_DISCLOSURE_RESEARCH_SEED="$seed"
compose=("${base[@]}" -f compose.disclosure-modernbert.yaml)
"${compose[@]}" config --quiet
# local-setup.sh reuses image tags across branch changes. Refresh both images
# before activating the worker; Docker reuses unchanged build layers.
docker build --tag "$LOCAL_AI_IMAGE" --file backend/python/Dockerfile .
docker build --tag "$DOCKER_WEB_IMAGE" --file frontend/Dockerfile .
printf 'Starting %s seed %s for %s at %s (device=%s)\n' "$variant" "$seed" "$project" "$AI_DISCLOSURE_RESEARCH_URL" "$AI_DISCLOSURE_RESEARCH_DEVICE"
# Do not expose to LAN, Caddy, or the public interface.
"$python" -m uvicorn cyberguard_ai.disclosure.research_service:app --host "$bridge" --port 18091 --workers 1 --no-access-log &
pid=$!
cleanup() { kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
ready=false
for ((attempt = 0; attempt < 150; attempt++)); do
    kill -0 "$pid" || fail 'Inference process exited.'
    if curl --noproxy '*' -fsS --max-time 2 "$AI_DISCLOSURE_RESEARCH_URL/readyz" >/dev/null 2>&1; then ready=true; break; fi
    sleep 2
done
[[ $ready == true ]] || fail 'Inference service not ready.'
curl --noproxy '*' -fsS --max-time 5 "$AI_DISCLOSURE_RESEARCH_URL/readyz"; printf '\n'
# Test reachability before replacing the worker. No authorization token is sent here.
"${base[@]}" exec -T ai-worker python -c 'import sys,httpx; r=httpx.get(sys.argv[1]+"/readyz",timeout=5,trust_env=False); r.raise_for_status(); assert r.json()["ready"] is True; print("Worker bridge reachability: PASS")' "$AI_DISCLOSURE_RESEARCH_URL"
"${compose[@]}" up -d --no-deps --no-build --pull never --wait --wait-timeout 150 ai-api web
"${compose[@]}" up -d --no-deps --no-build --pull never --force-recreate --wait --wait-timeout 150 ai-worker
"${compose[@]}" exec -T ai-worker python - <<'PY'
import asyncio, httpx
from cyberguard_ai.config import Settings
from cyberguard_ai.disclosure.research_client import active_predict
async def main():
    cfg = Settings.from_env()
    assert cfg.disclosure_enabled and cfg.disclosure_backend == 'modernbert'
    async with httpx.AsyncClient(trust_env=False) as client:
        result = await active_predict('An employee reported unauthorized access to a corporate account.', cfg, client)
    assert result is not None, 'Active ModernBERT unavailable'
    print('Active worker inference: PASS')
    print(result.model_dump_json(indent=2))
asyncio.run(main())
PY
printf '\nDemo ready: http://%s:%s/login\n' "$LOCAL_BIND_IP" "$LOCAL_WEB_PORT"
printf 'Keep this terminal open during the demonstration. Ctrl+C stops only host inference; the worker remains in demo mode until recreated without overlay.\n'
wait "$pid"
