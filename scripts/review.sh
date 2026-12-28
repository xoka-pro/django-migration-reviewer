#!/usr/bin/env bash
# Judges the bundle, writes the job summary and keeps one comment on the pull request.
# Everything in the bundle is controlled by the author of the pull request.
set -euo pipefail

work="$RUNNER_TEMP/migrev"
bundle="$work/in/bundle.json"
report="$work/report.md"
marker="<!-- migrev -->"
fork=""
if [[ -n "$HEAD_REPO" && "$HEAD_REPO" != "$GITHUB_REPOSITORY" ]]; then
  fork=yes
fi

args=(--bundle "$bundle" --format github --postgres-version "$POSTGRES_VERSION" --fail-on "$FAIL_ON")
read -ra rules <<<"$DISABLE"
for rule in ${rules[@]+"${rules[@]}"}; do args+=(--disable "$rule"); done
read -ra tables <<<"$LARGE_TABLES"
for table in ${tables[@]+"${tables[@]}"}; do args+=(--large-table "$table"); done
if [[ -n "$ANTHROPIC_API_KEY" && -z "$fork" ]]; then
  args+=(--llm api --model "$MODEL")
fi

# The log may quote the bundle, so the runner must not read commands from it.
token="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
echo "::stop-commands::$token"
status=0
env -u GH_TOKEN "$work/venv/bin/migrev" review "${args[@]}" >"$report" || status=$?
echo "::$token::"

if [[ ! -s "$report" ]]; then
  status=2
  printf '%s\n## migrev: the migrations could not be analysed\n\nNothing was checked. The reason is in the log of the collect or review job.\n' \
    "$marker" >"$report"
fi
cat "$report" >>"$GITHUB_STEP_SUMMARY"

comment() {
  local comments="repos/$GITHUB_REPOSITORY/issues/$PR_NUMBER/comments" ids id
  # Only a bot's comment counts: anyone can write the marker.
  ids="$(gh api --paginate "$comments?per_page=100" \
    --jq '.[] | select(.user.type == "Bot" and (.body | startswith("<!-- migrev -->"))) | .id')" || return 1
  id="${ids%%$'\n'*}"
  if [[ -n "$id" ]]; then
    gh api --silent -X PATCH "repos/$GITHUB_REPOSITORY/issues/comments/$id" -F "body=@$report"
  elif [[ "$status" -eq 2 ]] || [[ "$(jq '.migrations | length' "$bundle")" != 0 ]]; then
    gh api --silent -X POST "$comments" -F "body=@$report"
  fi
}

if [[ -n "$PR_NUMBER" && -z "$fork" ]]; then
  # Dependabot and read-only tokens cannot comment; the verdict must not depend on it.
  comment || echo "::warning::could not write the comment; the report is in the job summary"
elif [[ -n "$fork" ]]; then
  echo "::notice::pull request from a fork: no explanations and no comment, the report is in the job summary"
fi
exit "$status"
