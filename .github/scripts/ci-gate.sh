#!/bin/bash

# Judges the jobs of one CI run, read from stdin as the objects of GitHub's jobs API.

set -euo pipefail

: "${GATE_JOB:?the name of the gate job}"
: "${RUNNERLESS_TOLERATED:?the job whose runnerless cancellation is tolerated}"

VERDICTS='
def passed: .conclusion == "success" or .conclusion == "skipped";
def runnerless:
    .conclusion == "cancelled"
    and ((.runner_id // 0) == 0)
    and ((.runner_name // "") == "")
    and ((.steps // []) | length == 0);

[.[] | select(.name != $gate)] as $jobs
| if ($jobs | length) == 0 then "error\tno jobs\tthe run lists no jobs to judge"
  else
    ($jobs[] | select(passed | not)
    | if .name == $tolerated and runnerless
      then "warning\t\(.name)\tno runner was available, so it was not verified"
      else "error\t\(.name)\tended with \(.conclusion)"
      end)
  end
'

verdicts="$(jq -rs --arg gate "$GATE_JOB" --arg tolerated "$RUNNERLESS_TOLERATED" "$VERDICTS")"

failed=0
while IFS=$'\t' read -r level name detail; do
    [[ -n "$level" ]] || continue
    printf '::%s title=%s::%s\n' "$level" "$name" "$detail"
    if [[ "$level" == error ]]; then
        failed=1
    fi
done <<<"$verdicts"

exit "$failed"
