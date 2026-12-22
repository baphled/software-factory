#!/bin/bash
# finish-job.sh JOB WTNAME PR : landed.md, release the claim, remove the worktree and branch.
set -uo pipefail
job=$1 wt=$2 pr=$3
[[ -n $job && $job != */* && $job != *..* && $job != -* && $job != . ]] || { echo "refused job name '$job'" >&2; exit 2; }
T=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ws=${FACTORY_PLAN_HOME:-}; [[ -n $ws || ! -d $T/../jobs ]] || ws=$T/..
[[ -n $ws ]] && ws=$(cd "$ws" 2>/dev/null && pwd) || { echo "no workspace: set FACTORY_PLAN_HOME" >&2; exit 2; }
G=$(git rev-parse --path-format=absolute --git-common-dir) || exit 2
cd "$ws" && printf '# landed %s\nPR #%s merged into next. Release with the row-14 factory jobs.\n' "$(date +%F)" "$pr" > jobs/$job/landed.md
FACTORY_PLAN_HOME=$ws "$T/claim.sh" --release $job >/dev/null; git -C $G worktree remove $G/wt-$wt && git -C $G branch -D feat/$wt -q; echo "$job finished"
