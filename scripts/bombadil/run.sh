#!/usr/bin/env bash
# Start the local backend in fixture mode with an outbound egress sink, build
# and start the frontend, and run Bombadil browser property tests.
set -euo pipefail

say() { printf '%s\n' "$1"; }

fp="${BOMBADIL_FRONTEND_PORT:-3467}"
bp="${BOMBADIL_BACKEND_PORT:-8023}"
pp="${BOMBADIL_PROXY_PORT:-8024}"
if [ "$fp" = "3000" ] || [ "$bp" = "8000" ] || [ "$pp" = "3000" ] || [ "$pp" = "8000" ]; then
  say "bombadil FAIL problem=refusing port 3000 or 8000"
  exit 1
fi

root="$(cd "$(dirname "$0")/../.." && pwd)"
here="$(cd "$(dirname "$0")" && pwd)"

if [ -z "${BOMBADIL_BIN:-}" ] && [ ! -x "$here/node_modules/.bin/bombadil" ] && [ -f "$here/package-lock.json" ]; then
  (cd "$here" && npm ci --ignore-scripts --no-audit --no-fund)
fi

bombadil_bin="${BOMBADIL_BIN:-$here/node_modules/.bin/bombadil}"
if [ ! -x "$bombadil_bin" ]; then
  bombadil_bin="$(command -v bombadil || true)"
fi
if [ -z "$bombadil_bin" ] || [ ! -x "$bombadil_bin" ]; then
  say "bombadil FAIL problem=bombadil binary not found (run npm ci in scripts/bombadil or set BOMBADIL_BIN)"
  exit 1
fi
origin="http://127.0.0.1:${fp}"
out_dir="${BOMBADIL_OUT_DIR:-$(mktemp -d /tmp/bombadil-artifacts.XXXXXX)}"
time_limit="${BOMBADIL_TIME_LIMIT:-60s}"
trace_path="${out_dir}/bombadil-run.bin"

# shellcheck disable=SC1091
source "$root/scripts/process-group.sh"

if process_group_port_listening "$fp" || process_group_port_listening "$bp" || process_group_port_listening "$pp"; then
  say "bombadil FAIL problem=port ${fp}, ${bp}, or ${pp} is already in use"
  exit 1
fi

mkdir -p "$out_dir"
rm -f "$trace_path"

cleanup() {
  process_group_reap
}
trap cleanup EXIT

if ! (cd "$root/backend" && uv sync --frozen) >"$out_dir/backend-sync.log" 2>&1; then
  say "bombadil FAIL problem=backend uv sync failed"
  tail -n 40 "$out_dir/backend-sync.log" || true
  exit 1
fi

process_group_spawn "$here" "$out_dir/egress-sink.log" python3 "$here/egress-sink.py" "$pp"

proxy_url="http://127.0.0.1:${pp}"
process_group_spawn \
  "$root/backend" \
  "$out_dir/backend.log" \
  env \
  HAYSTACK_PREFER_FIXTURE=1 \
  HAYSTACK_FIXTURE_UNKNOWN_TICKERS=ZZZZQ \
  HTTP_PROXY="$proxy_url" \
  HTTPS_PROXY="$proxy_url" \
  ALL_PROXY="$proxy_url" \
  NO_PROXY="127.0.0.1,localhost" \
  uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port "$bp"
be_pid=$!

ready=0
for _ in $(seq 1 180); do
  if curl -sf "http://127.0.0.1:${bp}/health" >/dev/null; then
    ready=1
    break
  fi
  if ! kill -0 "$be_pid" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  say "bombadil FAIL problem=backend did not become ready"
  tail -n 40 "$out_dir/backend.log" || true
  exit 1
fi

if ! (
  cd "$root/frontend"
  if [ ! -x node_modules/.bin/next ]; then
    pnpm install --frozen-lockfile
  fi
  BACKEND_ORIGIN="http://127.0.0.1:${bp}" pnpm exec next build
) >"$out_dir/frontend-build.log" 2>&1; then
  say "bombadil FAIL problem=frontend build failed"
  tail -n 40 "$out_dir/frontend-build.log" || true
  exit 1
fi

process_group_spawn \
  "$root/frontend" \
  "$out_dir/frontend.log" \
  env BACKEND_ORIGIN="http://127.0.0.1:${bp}" pnpm exec next start --hostname 127.0.0.1 --port "$fp"
fe_pid=$!

ready=0
for _ in $(seq 1 180); do
  if curl -sf "$origin/" >/dev/null; then
    ready=1
    break
  fi
  if ! kill -0 "$fe_pid" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
if [ "$ready" -ne 1 ]; then
  say "bombadil FAIL problem=frontend did not become ready"
  tail -n 40 "$out_dir/frontend.log" || true
  exit 1
fi

set +e
"$bombadil_bin" browser test \
  --headless \
  --no-sandbox \
  --exit-on-violation \
  --time-limit "$time_limit" \
  --output-path "$trace_path" \
  "$origin" \
  "$here/spec.ts"
code=$?
set -e

if [ -s "$out_dir/egress-sink.log" ]; then
  say "bombadil FAIL problem=backend attempted outbound network access"
  cat "$out_dir/egress-sink.log"
  exit 1
fi

if [ "$code" -ne 0 ]; then
  say "bombadil FAIL exit=${code} trace=${trace_path}"
  say "replay: $bombadil_bin browser test --headless --no-sandbox --reproduce $trace_path $origin $here/spec.ts"
  exit "$code"
fi

say "bombadil PASS trace=${trace_path}"
