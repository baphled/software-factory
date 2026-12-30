#!/bin/bash
# rebase-confirm.sh WORKTREE ATTEMPT MSGFILE LABEL PR KEY TESTCMD
# After another PR merged: rebase an APPROVED PR onto the integration branch, prove the patch is unchanged
# (patch-id), and get the SAME reviewer session (KEY.sid) to confirm the new head. Exit 0 only if the patch-id is
# equal and the reviewer answers APPROVE. Prints the new head. Runs in the foreground; meant to be chained before
# attest.sh.
# The worktree's profile (profile.sh, profile.py) says where the scripts and the state live, which remote and
# integration branch the PR is rebased onto, which agent confirms and for how long (review.rebase_agent,
# review.rebase_timeout), and holds the confirmation text, with the values it names in braces
# filled in here.
set -uo pipefail
export GIT_NO_REPLACE_OBJECTS=1  # a replace ref must not change what a commit holds (ship.sh inherits it)
WT=$1; ATTEMPT=$2; MSG=$3; LABEL=$4; PR=$5; KEY=$6; TESTCMD=$7
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$WT"
L=$FACTORY_PATHS_LINKS; W=$FACTORY_PATHS_WORK  # the scripts; this PR's files
cd "$WT" || exit 1
remote=$FACTORY_REPOSITORY_REMOTE; integ=$FACTORY_REPOSITORY_INTEGRATION_BRANCH  # where the base comes from
git fetch -q "$remote" "$integ"
OLD=$(git rev-parse HEAD); OB=$(git log -1 --format=%P HEAD)
if [ "$OB" = "$(git rev-parse "$remote/$integ")" ]; then echo "already on $integ: $OLD"; exit 0; fi
OLDPID=$(git diff "$OB" "$OLD" | git patch-id --stable | cut -d' ' -f1)
"$L/ship.sh" "$WT" "$ATTEMPT" "$MSG" "$LABEL" amend > "$W/$KEY-ship.log" 2>&1 || { echo "ship failed (see $KEY-ship.log)"; exit 1; }
H=$(git rev-parse HEAD); B=$(git log -1 --format=%P HEAD)
NEWPID=$(git diff "$B" "$H" | git patch-id --stable | cut -d' ' -f1)
[ "$OLDPID" = "$NEWPID" ] || { echo "patch changed in the rebase: a full re-review is needed"; exit 2; }
# Every pair is quoted: a value may hold spaces (the test command does).
{ printf '%s\n' "$(factory_fill "$FACTORY_REVIEW_REBASE" pr="$PR" old_head="$OLD" old_base="$OB" base="$B" \
                           head="$H" worktree="$WT" old_patch_id="$OLDPID" new_patch_id="$NEWPID" \
                           test_command="$TESTCMD")"; echo
  printf '%s\n' "$FACTORY_NEVER_READ"; } > "$W/$KEY-rebase.txt"
REVIEW_TIMEOUT=$FACTORY_REVIEW_REBASE_TIMEOUT "$L/pi-review.sh" "${REVIEW_AGENT:-$FACTORY_REVIEW_REBASE_AGENT}" "$WT" "$W/$KEY-rebase.txt" "$(cat "$W/$KEY.sid")" > "$W/$KEY-rebase.out" 2>&1
grep -a -v "^Warning\|^[0-9a-f-]\{36\}$" "$W/$KEY-rebase.out" | grep -a -m1 -E "APPROVE|REJECT" | grep -q "APPROVE" || { echo "reviewer did not confirm (see $KEY-rebase.out)"; exit 3; }
echo "confirmed: $H"
