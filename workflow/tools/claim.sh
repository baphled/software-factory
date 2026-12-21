#!/bin/bash
# claim.sh JOB [WORKTREE] : take a job, or refresh your hold on it. Refuses a job someone else holds.
#   claim.sh 2026-12-07-blank-profile-test ~/Projects/software-factory.git/wt-blank-profile-test
#   claim.sh --release JOB            give the job up (removes claim.md)
# JOB is the folder name under jobs/. A claim is claim.md in the job folder: claimed-by, since, worktree; its
# modification time is the heartbeat, so run this again (or touch the file) at each stage. A claim not refreshed for
# 120 minutes is stale and may be taken over. Who you are: $PI_SESSION_ID, else $USER.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
[[ -z ${FACTORY_PLAN_HOME:-} ]] || here=$FACTORY_PLAN_HOME
[[ -d $here/jobs || (-n ${FACTORY_PLAN_HOME:-} && -d $here) ]] || { echo "no workspace: set FACTORY_PLAN_HOME" >&2; exit 2; }
job=${1-}; [[ $job != --release ]] || job=${2:-}
[[ -n $job && $job != *[/]* && $job != *..* && $job != -* && $job != . ]] || { echo "refused job name '$job' (usage: claim.sh JOB [WORKTREE] | --release JOB)" >&2; exit 2; }
dir=$here/jobs/$job; me=${PI_SESSION_ID:-$USER}
[[ ! -L $dir && ! -L $dir/claim.md ]] || { echo "refused symlink: $job" >&2; exit 2; }
if [[ ${1:-} == --release ]]; then rm -f "$dir/claim.md"; echo "released $job"; exit 0; fi
[[ -d $dir ]] || { echo "no such job: $job" >&2; exit 2; }
if [[ -f $dir/claim.md ]]; then
  holder=$(sed -n 's/^claimed-by: //p' "$dir/claim.md" | head -1)
  age=$(( ( $(date +%s) - $(stat -c %Y "$dir/claim.md") ) / 60 ))
  if [[ $holder != "$me" && $age -lt 120 ]]; then echo "job $job is held by $holder ($age min ago): do not start it" >&2; exit 1; fi
fi
{ echo "claimed-by: $me"; echo "since: $(date -u +%FT%TZ)"; echo "worktree: ${2:-}"; } > "$dir/claim.md"
echo "claimed $job as $me"
