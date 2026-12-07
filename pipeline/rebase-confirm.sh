#!/bin/bash
# rebase-confirm.sh WORKTREE ATTEMPT MSGFILE LABEL PR KEY TESTCMD
# After another PR merged: rebase an APPROVED PR onto next, prove the patch is unchanged (patch-id), and get
# the SAME reviewer session (KEY.sid) to confirm the new head. Exit 0 only if the patch-id is equal and the
# reviewer answers APPROVE. Prints the new head. Runs in the foreground; meant to be chained before attest.sh.
set -uo pipefail
WT=$1; ATTEMPT=$2; MSG=$3; LABEL=$4; PR=$5; KEY=$6; TESTCMD=$7
NEVER_READ='The runtime home of the project, the folder named .factory, next to the worktrees of the project, holds keys, config and state: it must never be read, listed, searched or opened, and you must not run any command that would print its contents.'
P=~/.cache/flowstate-pipeline; cd "$WT" || exit 1
git fetch -q origin next
OLD=$(git rev-parse HEAD); OB=$(git log -1 --format=%P HEAD)
if [ "$OB" = "$(git rev-parse origin/next)" ]; then echo "already on next: $OLD"; exit 0; fi
OLDPID=$(git diff "$OB" "$OLD" | git patch-id --stable | cut -d' ' -f1)
"$P/ship.sh" "$WT" "$ATTEMPT" "$MSG" "$LABEL" amend > "$P/$KEY-ship.log" 2>&1 || { echo "ship failed (see $KEY-ship.log)"; exit 1; }
H=$(git rev-parse HEAD); B=$(git log -1 --format=%P HEAD)
NEWPID=$(git diff "$B" "$H" | git patch-id --stable | cut -d' ' -f1)
[ "$OLDPID" = "$NEWPID" ] || { echo "patch changed in the rebase: a full re-review is needed"; exit 2; }
cat > "$P/$KEY-rebase.txt" << TXT
Rebase confirmation for FlowState PR #$PR. READ-ONLY. TIME BUDGET: 5 minutes. Foreground commands only, each under \`timeout 600\`; no background jobs or sleep loops. Create your own scratch directory with \`export TMPDIR=\$(mktemp -d ~/.cache/flowstate-scratch/review.XXXXXX)\` and use ONLY \$TMPDIR; never pick a scratch directory by glob or listing, and remove only \$TMPDIR. No real API keys; never read ~/.config/flowstate; never run \`claude\`.

You approved head $OLD on base $OB. origin/next has moved (see \`git log --oneline $OB..$B\`). The branch was rebased with no other change. New head SHA: $H on base $B. Worktree: $WT.

Confirm: (1) \`git diff $OB $OLD | git patch-id --stable\` equals \`git diff $B $H | git patch-id --stable\` (computed: $OLDPID and $NEWPID); (2) the new head's parent is $B and that is origin/next; (3) in a git archive copy of the new head under \$TMPDIR this passes: $TESTCMD ; (4) nothing merged in between touches the files this PR changes.

Report APPROVE or REJECT as the first word. End by restating PR number $PR and the head SHA $H.

$NEVER_READ
TXT
REVIEW_TIMEOUT=900 "$P/pi-review.sh" "${REVIEW_AGENT:-QA-Engineer}" "$WT" "$P/$KEY-rebase.txt" "$(cat "$P/$KEY.sid")" > "$P/$KEY-rebase.out" 2>&1
grep -a -v "^Warning\|^[0-9a-f-]\{36\}$" "$P/$KEY-rebase.out" | grep -a -m1 -E "APPROVE|REJECT" | grep -q "APPROVE" || { echo "reviewer did not confirm (see $KEY-rebase.out)"; exit 3; }
echo "confirmed: $H"
