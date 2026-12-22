#!/bin/bash
# start-job.sh JOB WTNAME : make the job folder, claim it, add a worktree on a new branch feat/WTNAME
# Run it in a worktree of the bare repository. Workspace: $FACTORY_PLAN_HOME, else the parent of this folder if it holds jobs/.
set -euo pipefail
sd=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)  # absolute, before any cd
job=${1:-} wt=${2:-} ws=${FACTORY_PLAN_HOME:-$sd/..}
[[ -n $job && -n $wt && $job != *[/]* && $job != *..* && $job != -* && $job != . ]] || { echo "refused: usage: start-job.sh JOB WTNAME" >&2; exit 2; }
[[ -d $ws/jobs || (-n ${FACTORY_PLAN_HOME:-} && -d $ws) ]] || { echo "no workspace: set FACTORY_PLAN_HOME" >&2; exit 2; }
G=$(cd "$(git rev-parse --git-common-dir)" && pwd)
(cd "$ws" && mkdir -p jobs/$job && "$sd/claim.sh" $job >/dev/null)
git -C $G fetch -q origin
git -C $G worktree add -q -b feat/$wt $G/wt-$wt origin/next
echo "$job ready in $G/wt-$wt"
