#!/usr/bin/env bash
# Proves the EXIT trap reaps a child and a bound port, and that the leak
# check fails when that trap is removed.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
port="${PROCESS_GROUP_TEST_PORT:-3491}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

echo "armed holder"
bash "$here/process-group-hold.sh" "$port" "$work/armed.pid"
if ! bash "$here/process-group.sh" assert-clear "$port"; then
  echo "FAIL armed holder left port ${port}" >&2
  exit 1
fi
armed_pid="$(cat "$work/armed.pid")"
if kill -0 "$armed_pid" >/dev/null 2>&1; then
  echo "FAIL armed holder left pid ${armed_pid}" >&2
  exit 1
fi
echo "armed holder left no listener"

echo "trap removed"
cp "$here/process-group-hold.sh" "$work/hold-no-trap.sh"
# Drop the arm call. The copy must leak.
perl -i -ne 'print unless /process_group_arm/' "$work/hold-no-trap.sh"
set +e
PROCESS_GROUP_LIB="$here/process-group.sh" bash "$work/hold-no-trap.sh" "$port" "$work/leaked.pid"
hold_code=$?
set -e
if [ "$hold_code" -ne 0 ]; then
  echo "FAIL unarmed holder exited ${hold_code}" >&2
  exit 1
fi
set +e
bash "$here/process-group.sh" assert-clear "$port"
leak_code=$?
set -e
leaked_pid="$(cat "$work/leaked.pid")"
kill -KILL -- "-$leaked_pid" >/dev/null 2>&1 || kill -KILL "$leaked_pid" >/dev/null 2>&1 || true
if [ "$leak_code" -eq 0 ]; then
  echo "FAIL leak check passed after the EXIT trap was removed" >&2
  exit 1
fi
echo "leak check failed after the EXIT trap was removed (exit ${leak_code})"
bash "$here/process-group.sh" assert-clear "$port"
echo "process-group leak check ok"
