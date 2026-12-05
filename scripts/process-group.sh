#!/usr/bin/env bash
# Process-group runner for ephemeral verification scripts.
# Source it, call process_group_arm, then process_group_spawn.
# The EXIT trap sends TERM, then KILL, to each -$pgid.
# CLI: scripts/process-group.sh assert-clear PORT [PORT...]
# A listening port or a still-live recorded pid is a leak.

process_group_spawn() {
  local dir="$1" log="$2"
  shift 2
  python3 -c 'import os, sys; os.chdir(sys.argv[1]); os.setsid(); os.execvp(sys.argv[2], sys.argv[2:])' "$dir" "$@" >"$log" 2>&1 &
  local pid=$!
  PROCESS_GROUP_PIDS="${PROCESS_GROUP_PIDS:-} ${pid}"
}

process_group_kill() {
  local pgid="$1"
  [ -n "$pgid" ] || return 0
  kill -TERM -- "-$pgid" >/dev/null 2>&1 || kill -TERM "$pgid" >/dev/null 2>&1 || true
  local _
  for _ in $(seq 1 20); do
    if ! kill -0 -- "-$pgid" >/dev/null 2>&1 && ! kill -0 "$pgid" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.1
  done
  kill -KILL -- "-$pgid" >/dev/null 2>&1 || kill -KILL "$pgid" >/dev/null 2>&1 || true
}

process_group_reap() {
  local pid
  for pid in ${PROCESS_GROUP_PIDS:-}; do
    process_group_kill "$pid"
  done
  PROCESS_GROUP_PIDS=""
}

process_group_arm() {
  trap process_group_reap EXIT
}

process_group_port_listening() {
  python3 - "$1" <<'PY'
import socket, sys
port = int(sys.argv[1])
sock = socket.socket()
sock.settimeout(0.3)
try:
    sock.connect(("127.0.0.1", port))
except (ConnectionRefusedError, TimeoutError, OSError):
    sys.exit(1)
finally:
    sock.close()
sys.exit(0)
PY
}

process_group_assert_clear() {
  local port fail=0 pid
  for port in "$@"; do
    if process_group_port_listening "$port"; then
      echo "process-group leak: port ${port} still listening" >&2
      fail=1
    fi
  done
  for pid in ${PROCESS_GROUP_PIDS:-}; do
    if kill -0 -- "-$pid" >/dev/null 2>&1 || kill -0 "$pid" >/dev/null 2>&1; then
      echo "process-group leak: process group ${pid} still alive" >&2
      fail=1
    fi
  done
  return "$fail"
}

if [ "${BASH_SOURCE[0]}" != "$0" ]; then
  return 0 2>/dev/null || exit 0
fi

set -euo pipefail
case "${1:-}" in
  assert-clear)
    shift
    [ "$#" -ge 1 ] || { echo "usage: process-group.sh assert-clear PORT..." >&2; exit 2; }
    process_group_assert_clear "$@"
    ;;
  *)
    echo "usage: process-group.sh assert-clear PORT..." >&2
    exit 2
    ;;
esac
