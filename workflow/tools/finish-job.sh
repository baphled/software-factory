#!/bin/bash
# finish-job.sh JOB WTNAME PR : the landed file (pipeline/record_merge.py of the worktree writes it; one that exists is
# left as it is), release the claim, remove the worktree and branch. Exit 9 when the record was not written: the claim
# and the worktree stay, for a second run after the repair.
set -uo pipefail
job=$1 wt=$2 pr=$3
[[ -n $job && $job != */* && $job != *..* && $job != -* && $job != . ]] || { echo "refused job name '$job'" >&2; exit 2; }
[[ $pr =~ ^[0-9]{1,10}$ ]] || { echo "refused pull request number '$pr'" >&2; exit 2; }
T=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ws=${FACTORY_PLAN_HOME:-}; [[ -n $ws || ! -d $T/../jobs ]] || ws=$T/..
[[ -n $ws ]] && ws=$(cd "$ws" 2>/dev/null && pwd) || { echo "no workspace: set FACTORY_PLAN_HOME" >&2; exit 2; }
G=$(git rev-parse --path-format=absolute --git-common-dir) || exit 2
if [[ ! -e $ws/jobs/$job/landed.md ]]; then  # the writer makes the file; this script never writes one itself
  for i in 1 2 3 4 5; do sha=$(gh pr view "$pr" -R baphled/software-factory --json mergeCommit -q .mergeCommit.oid); [[ $sha =~ ^[0-9a-f]{40}$ ]] && break; sha=; sleep 5; done
  [[ -n $sha ]] && python3 -I "$G/wt-$wt/pipeline/record_merge.py" --worktree "$G/wt-$wt" --pr "$pr" --commit "$sha" --job "$job" --jobs "$ws/jobs" ||
    { echo "$job #$pr: record not written; run: python3 -I pipeline/record_merge.py --worktree $G/wt-$wt --pr $pr --commit <merge commit> --job $job"; exit 9; }
fi
FACTORY_PLAN_HOME=$ws "$T/claim.sh" --release $job >/dev/null; git -C $G worktree remove $G/wt-$wt && git -C $G branch -D feat/$wt -q; echo "$job finished"
