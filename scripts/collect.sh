#!/usr/bin/env bash
# Runs code from the pull request. Nothing here may need a secret.
set -euo pipefail

work="$RUNNER_TEMP/migrev"
mkdir -p "$work/out"
rm -f "$work/out/bundle.json"

# shellcheck disable=SC2153 # set in action.yml
target="$BASE"
if [[ -z "$target" ]]; then
  if [[ -z "${GITHUB_BASE_REF:-}" ]]; then
    echo "::error::outside of a pull request, set the 'base' input"
    exit 2
  fi
  target="origin/$GITHUB_BASE_REF"
fi

args=(--base "$target" --project-dir "$PROJECT_DIR" --python "$PROJECT_PYTHON")
if [[ -n "$SETTINGS" ]]; then
  args+=(--settings "$SETTINGS")
fi
"$work/venv/bin/migrev" collect "${args[@]}" --out "$work/out/bundle.json"
