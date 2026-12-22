#!/bin/bash
# land-commits.sh WTNAME JOB : land each commit of feat/WTNAME (ahead of origin/next) as its own PR, oldest first,
# titled by the commit subject. Uses land-pr.sh. Prints one line per PR.
set -uo pipefail
wt=$1 job=$2
[[ -n $job && $job != */* && $job != *..* && $job != -* && $job != . ]] || { echo "refused job name '$job'" >&2; exit 2; }
T=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ws=${FACTORY_PLAN_HOME:-}; [[ -n $ws || ! -d $T/../jobs ]] || ws=$T/..
[[ -n $ws ]] && ws=$(cd "$ws" 2>/dev/null && pwd) || { echo "no workspace: set FACTORY_PLAN_HOME" >&2; exit 2; }
export FACTORY_PLAN_HOME=$ws
G=$(git rev-parse --path-format=absolute --git-common-dir) || exit 2
cd $G/wt-$wt && git fetch -q origin && git rebase -q origin/next || { echo "rebase conflict"; exit 1; }
pat="MERGED|failed|conflict|record not written"  # the last is the writer's repair line: it reaches the user
land() { local s; "$@" 2>&1 | grep -E "$pat"; s=("${PIPESTATUS[@]}"); (( s[0] == 9 )) && return 9; (( s[0] == 0 && s[1] == 0 )); }
mapfile -t commits < <(git log --reverse --format=%H origin/next..HEAD)
i=0; for c in "${commits[@]}"; do
  i=$((i+1)); subj=$(git log -1 --format=%s $c); b=feat/$wt-c$i
  if [[ $i -lt ${#commits[@]} ]]; then
    git -C $G branch -f $b $c && git -C $G worktree add -q $G/wt-$wt-c$i $b
    land $T/land-pr.sh $G/wt-$wt-c$i $b "$subj" $job || exit $?
    git -C $G worktree remove $G/wt-$wt-c$i; git -C $G branch -D $b -q 2>/dev/null
  else
    land $T/land-pr.sh $G/wt-$wt feat/$wt "$subj" $job || exit $?
  fi
done
