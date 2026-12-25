#!/usr/bin/env bash
# Smoke-test a built service image, at $0 (LLM budget 0, no API key):
#   1. the image holds only the service: no invoice data, empty cache, feedback and monitoring dirs;
#   2. the container starts and /healthz answers with the versions;
#   3. one synthetic line resolves (rules-only, marked fallback) and shows up in /v1/metrics.
#
#   docker build -t invoice-resolver:ci . && bash scripts/docker_smoke.sh invoice-resolver:ci
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Git Bash on Windows: don't rewrite /app paths

IMAGE="${1:-invoice-resolver:ci}"
PORT="${PORT:-8765}"
fail() { echo "FAIL: $*" >&2; exit 1; }
in_image() { docker run --rm --entrypoint sh "$IMAGE" -c "$1"; }

echo "1. image contents"
expected=".cache .venv catalogue data pyproject.toml src"
actual=$(in_image 'cd /app && ls -A | sort | tr "\n" " "' | sed 's/ $//')
[ "$actual" = "$expected" ] || fail "/app holds '$actual', expected '$expected'"
catalogue=$(in_image 'ls -A /app/catalogue | sort | tr "\n" " "' | sed 's/ $//')
[ "$catalogue" = "catalogue_v1.csv manifest.json" ] || fail "catalogue/ holds '$catalogue'"
leftovers=$(in_image 'ls -A /app/.cache/llm /app/data/feedback /app/data/monitoring | grep -v ":$" | grep -v "^$" || true')
[ -z "$leftovers" ] || fail "cache, feedback or monitoring dir not empty: $leftovers"
in_image 'test "$(id -u)" != 0' || fail "runs as root"

echo "2. start and /healthz"
cid=$(docker run -d -p "127.0.0.1:$PORT:8000" -e RESOLVER_LLM_BUDGET_PER_RUN_USD=0 "$IMAGE")
trap 'docker rm -f "$cid" >/dev/null' EXIT
health=""
for _ in $(seq 1 60); do
  health=$(curl -fsS "http://127.0.0.1:$PORT/healthz" 2>/dev/null) && break
  sleep 2
done
[ -n "$health" ] || { docker logs "$cid" >&2; fail "/healthz never answered"; }
echo "$health" | grep -q '"status":"ok"' || fail "healthz: $health"
echo "$health" | grep -q '"catalogue_version":"v1"' || fail "no versions: $health"
echo "$health" | grep -q '"llm_run_cap_usd":0.0' || fail "budget not 0: $health"

echo "3. resolve one synthetic line"
body='{"lines":[{"id":"s1","text":"oak mexicano prefinished 610 x 1981"}]}'
result=$(curl -fsS -X POST -H 'Content-Type: application/json' -d "$body" \
  "http://127.0.0.1:$PORT/v1/resolve") || fail "/v1/resolve failed"
echo "$result" | grep -q '"id":"s1"' || fail "resolve: $result"
echo "$result" | grep -q '"fallback":true' || fail "expected a rules-only answer: $result"
echo "$result" | grep -q '"judge_prompt"' || fail "no versions in response: $result"
metrics=$(curl -fsS "http://127.0.0.1:$PORT/v1/metrics") || fail "/v1/metrics failed"
echo "$metrics" | grep -q '"lines":1,' || fail "the line isn't in the metrics: $metrics"

echo "OK: $IMAGE passed the smoke test"
