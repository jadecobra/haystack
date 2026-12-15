#!/usr/bin/env bash
# Production Next server plus the committed AAPL fixture, then both motion traces.
# Ports 3000 and 8000 stay untouched.
set -euo pipefail
set +m
export CLICK_ALLOW_FIXTURE=1

fp="${PERF_FRONTEND_PORT:-3480}"
bp="${PERF_BACKEND_PORT:-8037}"
if [ "$fp" = "3000" ] || [ "$bp" = "8000" ]; then
  printf '%s\n' "perf-trace FAIL path=setup problem=refusing port 3000 or 8000"
  exit 1
fi

root="$(cd "$(dirname "$0")/../.." && pwd)"
here="$(cd "$(dirname "$0")" && pwd)"
export FRONTEND_ORIGIN="http://127.0.0.1:${fp}"
export FEATURE="${FEATURE:-analyze-results}"

port_busy() {
  python3 - "$1" <<'PY'
import socket, sys
port = int(sys.argv[1])
sock = socket.socket()
try:
    sock.bind(("127.0.0.1", port))
except OSError:
    sys.exit(0)
finally:
    sock.close()
sys.exit(1)
PY
}

if port_busy "$fp" || port_busy "$bp"; then
  printf '%s\n' "perf-trace FAIL path=setup problem=port ${fp} or ${bp} is already in use"
  exit 1
fi

be_pid=""
fe_pid=""
log_dir="$(mktemp -d /tmp/perf-trace-logs.XXXXXX)"

spawn_group() {
  local dir="$1" log="$2"
  shift 2
  python3 -c 'import os, sys; os.chdir(sys.argv[1]); os.setsid(); os.execvp(sys.argv[2], sys.argv[2:])' "$dir" "$@" >"$log" 2>&1 &
}

kill_group() {
  local pgid="$1"
  [ -n "$pgid" ] || return 0
  kill -TERM -- "-$pgid" >/dev/null 2>&1 || kill -TERM "$pgid" >/dev/null 2>&1 || true
  for _ in $(seq 1 20); do
    if ! kill -0 -- "-$pgid" >/dev/null 2>&1 && ! kill -0 "$pgid" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.1
  done
  kill -KILL -- "-$pgid" >/dev/null 2>&1 || kill -KILL "$pgid" >/dev/null 2>&1 || true
}

cleanup() {
  kill_group "$fe_pid"
  kill_group "$be_pid"
  rm -rf "$log_dir"
}
trap cleanup EXIT

spawn_group "$root/backend" "$log_dir/backend.log" \
  env HAYSTACK_PREFER_FIXTURE=1 uv run uvicorn app.main:app --host 127.0.0.1 --port "$bp"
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
  printf '%s\n' "perf-trace FAIL path=setup problem=backend did not become ready"
  tail -n 40 "$log_dir/backend.log" || true
  exit 1
fi

source_name="$(curl -sf "http://127.0.0.1:${bp}/analyze/AAPL" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("source",""))')"
if [ "$source_name" != "fixture" ]; then
  printf '%s\n' "perf-trace FAIL path=setup problem=analyze source is ${source_name:-missing}, want fixture"
  exit 1
fi

if ! (
  cd "$root/frontend"
  BACKEND_ORIGIN="http://127.0.0.1:${bp}" pnpm exec next build
) >"$log_dir/frontend-build.log" 2>&1; then
  printf '%s\n' "perf-trace FAIL path=setup problem=frontend build failed"
  tail -n 80 "$log_dir/frontend-build.log" || true
  exit 1
fi

spawn_group "$root/frontend" "$log_dir/frontend.log" \
  env BACKEND_ORIGIN="http://127.0.0.1:${bp}" pnpm exec next start --hostname 127.0.0.1 --port "$fp"
fe_pid=$!

ready=0
for _ in $(seq 1 90); do
  if curl -sf "$FRONTEND_ORIGIN/" >/dev/null; then
    ready=1
    break
  fi
  if ! kill -0 "$fe_pid" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
if [ "$ready" -ne 1 ]; then
  printf '%s\n' "perf-trace FAIL path=setup problem=frontend did not become ready"
  tail -n 40 "$log_dir/frontend.log" || true
  exit 1
fi

cd "$here"
budget_ms=200
runs=3
artifacts="$root/.cursor/skills/verify-haystack/artifacts/analyze-results"

# Gate on the median longest_ms of $runs traces (#297). One trace is dominated by
# runner noise; the budget stays at ${budget_ms} ms (#221).
run_mode() {
  local label="$1" tag="$2"
  shift 2
  local values=() i log
  for i in $(seq 1 "$runs"); do
    log="$(mktemp)"
    set +e
    PERF_TRACE_NO_GATE=1 node "$here/browser.cjs" analyze AAPL "$@" | tee "$log"
    local code=${PIPESTATUS[0]}
    set -e
    if [ "$code" -ne 0 ]; then
      rm -f "$log"
      exit "$code"
    fi
    local line
    line="$(grep '^PERF_TRACE ' "$log" || true)"
    rm -f "$log"
    if [ -z "$line" ]; then
      printf '%s\n' "perf-trace FAIL path=trace problem=missing PERF_TRACE line"
      exit 1
    fi
    values+=("$(printf '%s' "$line" | sed -E 's/.* longest_ms=([0-9.]+) .*/\1/')")
    mv "$artifacts/${tag}.json" "$artifacts/${tag}-${i}.json"
    mv "$artifacts/${tag}-summary.json" "$artifacts/${tag}-${i}-summary.json"
  done
  local median
  median="$(node -e 'const {medianMs}=require(process.argv[1]);console.log(medianMs(process.argv.slice(2)))' "$here/perf-trace.cjs" "${values[@]}")"
  printf '%s\n' "PERF_TRACE_MEDIAN mode=${label} runs=${runs} longest_ms=${values[*]} median_ms=${median} budget_ms=${budget_ms}"
  if ! node -e 'process.exit(Number(process.argv[1]) <= Number(process.argv[2]) ? 0 : 1)' "$median" "$budget_ms"; then
    printf '%s\n' "PERF_TRACE_FAIL: median longest frame/task ${median} ms (> ${budget_ms} ms) mode=${label} longest_ms=${values[*]}"
    exit 1
  fi
}
run_mode normal trace
run_mode reduced_motion trace-reduced --reduced-motion
