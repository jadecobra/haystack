#!/usr/bin/env bash
# Ephemeral holder used by the leak check.
# Binds 127.0.0.1:$1 and records the process-group id in $2.
# The EXIT trap from process_group_arm reaps the child.
set -euo pipefail
port="${1:?port}"
pidfile="${2:?pidfile}"
here="$(cd "$(dirname "$0")" && pwd)"
lib="${PROCESS_GROUP_LIB:-$here/process-group.sh}"
# shellcheck disable=SC1091
source "$lib"
log="$(mktemp)"
process_group_arm
process_group_spawn "$(pwd)" "$log" python3 -m http.server "$port" --bind 127.0.0.1
printf '%s\n' "$!" >"$pidfile"
for _ in $(seq 1 50); do
  if bash "$lib" assert-clear "$port" >/dev/null 2>&1; then
    sleep 0.1
  else
    exit 0
  fi
done
echo "process-group-hold: port ${port} did not listen" >&2
exit 1
