#!/bin/bash
# new-delivery.sh SLUG [WORKTREE] : start a delivery's glue files from the blank templates of templates/.
# Copies body.md, task.txt, findings.json and msg.txt into the profile's paths.work as SLUG-body.md, SLUG-task.txt,
# SLUG-findings.json and SLUG-msg.txt, the names the step scripts read. Refuses (exit 1, nothing written) when any
# of the four exists: a delivery already started is never overwritten. Exit 2: bad arguments; 4: no profile.
# The project is the worktree's profile (profile.sh, profile.py); without WORKTREE it is FACTORY_HOME's.
set -euo pipefail
usage() { echo "usage: new-delivery.sh SLUG [WORKTREE]  (SLUG: letters, digits, . _ -, not starting with -)" >&2; exit 2; }
[[ $# -ge 1 && $# -le 2 && ${1:-} =~ ^[A-Za-z0-9._][A-Za-z0-9._-]*$ && $1 != . && $1 != .. ]] || usage
slug=$1; wt=${2:-}
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
. "$here/profile.sh"; factory_load "$wt"
W=$FACTORY_PATHS_WORK; templates=$here/../templates
names=(body.md task.txt findings.json msg.txt)
for name in "${names[@]}"; do
  [[ -f $templates/$name ]] || { echo "new-delivery: template $templates/$name is missing" >&2; exit 1; }
  [[ ! -e $W/$slug-$name ]] || { echo "new-delivery: $W/$slug-$name exists; nothing written" >&2; exit 1; }
done
mkdir -p "$W"
for name in "${names[@]}"; do
  # noclobber, not cp -n: cp -n warns on newer coreutils, and a file made since the check above is never replaced.
  ( set -o noclobber; cat -- "$templates/$name" > "$W/$slug-$name" ) 2>/dev/null \
    || { echo "new-delivery: $W/$slug-$name appeared meanwhile; not replaced" >&2; exit 1; }
  echo "made $W/$slug-$name"
done
echo "next: fill them in, then ship.sh; delivery_status.py says where $slug stands"
