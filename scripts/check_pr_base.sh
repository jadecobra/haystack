#!/usr/bin/env bash
set -euo pipefail

warn_only=0
repo_dir="."
base_name="main"
head_val="HEAD"
arg_idx=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --warn-only)
      warn_only=1
      shift
      ;;
    -*)
      echo "gh wrapper: unknown flag: $1" >&2
      exit 2
      ;;
    *)
      case "$arg_idx" in
        0) repo_dir="${1:-.}" ;;
        1) base_name="${1:-main}" ;;
        2) head_val="${1:-HEAD}" ;;
      esac
      arg_idx=$((arg_idx + 1))
      shift
      ;;
  esac
done
base_ref="origin/$base_name"

if ! git -C "$repo_dir" rev-parse --verify --quiet "$base_ref^{commit}" >/dev/null; then
  echo "gh wrapper: $base_ref not found; skipping base branch check" >&2
  exit 0
fi

head_ref="${head_val#*:}"
if [ -z "$head_ref" ] || ! git -C "$repo_dir" rev-parse --verify --quiet "$head_ref^{commit}" >/dev/null; then
  head_ref="HEAD"
fi
if ! git -C "$repo_dir" rev-parse --verify --quiet "$head_ref^{commit}" >/dev/null; then
  echo "gh wrapper: head ref '$head_ref' not found; skipping base branch check" >&2
  exit 0
fi

commit_log="$(git -C "$repo_dir" log --oneline "$base_ref..$head_ref")"
commit_count="$(git -C "$repo_dir" rev-list --count "$base_ref..$head_ref")"

echo "gh wrapper: commits in $base_ref..$head_ref ($commit_count):" >&2
if [ -n "$commit_log" ]; then
  printf '%s\n' "$commit_log" >&2
else
  echo "(none)" >&2
fi

base_tip="$(git -C "$repo_dir" rev-parse "$base_ref^{commit}")"
merge_base="$(git -C "$repo_dir" merge-base "$base_ref" "$head_ref" 2>/dev/null || true)"

errors=()
if [ -z "$merge_base" ]; then
  errors+=("no merge-base between $base_ref and $head_ref")
elif [ "$merge_base" != "$base_tip" ]; then
  mb_short="$(git -C "$repo_dir" rev-parse --short "$merge_base")"
  tip_short="$(git -C "$repo_dir" rev-parse --short "$base_tip")"
  errors+=("merge-base ($mb_short) is not at $base_ref tip ($tip_short); rebase onto $base_ref")
fi

if [ "$commit_count" -gt 1 ]; then
  errors+=("$commit_count commits found between $base_ref and $head_ref (expected 1); squash commits or verify intent")
fi

if [ "${#errors[@]}" -eq 0 ]; then
  exit 0
fi

if [ "$warn_only" -eq 1 ]; then
  for err in "${errors[@]}"; do
    echo "gh wrapper: warning: $err" >&2
  done
  exit 0
fi

if [ "${GH_SKIP_BASE_CHECK:-0}" = "1" ]; then
  for err in "${errors[@]}"; do
    echo "gh wrapper: warning (GH_SKIP_BASE_CHECK=1): $err" >&2
  done
  exit 0
fi

for err in "${errors[@]}"; do
  echo "gh wrapper: $err" >&2
done
echo "gh wrapper: set GH_SKIP_BASE_CHECK=1 to override" >&2
exit 1
