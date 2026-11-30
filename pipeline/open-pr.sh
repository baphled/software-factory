#!/bin/bash
# open-pr.sh KEY WORKTREE TITLE BUDGET_MINUTES [AGENT] : open the PR for a pushed branch and start a scoped,
# time-boxed review. Refuses to start a review unless the branch is pushed at the worktree's HEAD and the PR exists.
# Needs $P/KEY-body.md and $P/KEY-task.txt. Writes KEY.sid, KEY.num, KEY.patch, KEY-review.txt, KEY-review.out.
set -euo pipefail
K=$1; WT=$2; TITLE=$3; BUDGET=$4; AGENT=${5:-QA-Engineer}; P=~/.cache/flowstate-pipeline
cd "$WT"; BR=$(git branch --show-current); H=$(git rev-parse HEAD); B=$(git log -1 --format=%P HEAD)
[ "$(git ls-remote origin "refs/heads/$BR" | cut -f1)" = "$H" ] || { echo "branch $BR is not pushed at $H: no review started"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "worktree is dirty: no review started"; exit 1; }
gh pr view --json number >/dev/null 2>&1 || gh pr create --base next --head "$BR" --title "$TITLE" --body-file "$P/$K-body.md" | tail -1
N=$(gh pr view --json number --jq .number); [ -n "$N" ] || { echo "no PR: no review started"; exit 1; }
git diff "$B" "$H" > "$P/$K.patch"
RULES='Rules: READ-ONLY (do not modify, commit, push or stash anything in the worktree). Create your own scratch directory with `export TMPDIR=$(mktemp -d ~/.cache/flowstate-scratch/review.XXXXXX)` and use ONLY $TMPDIR; never pick a scratch directory by glob or listing, and remove only $TMPDIR. Run every command in the FOREGROUND under `timeout 600`; no background jobs, no sleep loops; if a probe starts a process stop it by its exact PID, never by pattern. Tests must not reach a real service: no real API keys, never read ~/.config/flowstate or ~/.claude, never run the real `claude` binary; do not touch the installed admission runner or its systemd unit. Scratch copies via git archive | tar under $TMPDIR, never /tmp. Stay on what this diff touches.'
REVIEW_BAR='Review bar (owner rule, 2026-11-29): do NOT assume a defect exists. P0-P2 block the merge: report P2 only for a false claim that would mislead a reader, a behaviour that breaks a gate or a stated contract, or (for a design doc) something that would make an implementer build the wrong thing. Wording, style, stale line cites in dated text and gaps the PR body already states are P3. Design docs and ADRs get at most two review rounds; a delta round checks only the delta and is time-boxed to 10 minutes. One PR at a time: touch nothing outside this PR. FAIL FAST AND SAVE TOKENS (owner rule 2026-11-30): do NOT run `make preflight`, `make test`, `go test ./...` or the full suite: ship.sh, the pre-push hook and CI already run them on this exact head and the PR cannot merge if they fail. Run only the narrow package/spec tests your finding needs and your mutants. The first failing command ends that line of inquiry: report it and stop; do not retry, re-run or widen.'
REPORT='Report: verdict APPROVE or REJECT first; findings with severity (P0 blocker / P1 major / P2 minor / P3 nit; P0-P2 block the merge, so grade carefully), file:line, evidence and a concrete fix. Separate what you ran from what you inferred. End by restating the PR number and the head SHA.'
{ echo "Exact-head review of FlowState PR #$N \"$TITLE\". TIME BUDGET: $BUDGET minutes; you will be stopped at 25."; echo; echo "$RULES"; echo; echo "$REVIEW_BAR"; echo
  echo "Scope: PR number $N; worktree $WT; head SHA $H; base SHA $B (origin/next); diff $P/$K.patch ($(git diff --name-only "$B" "$H" | wc -l) files)."; echo
  cat "$P/$K-task.txt"; echo; echo "$REPORT"; } > "$P/$K-review.txt"
SID=$(python3 -c "import uuid;print(uuid.uuid7())"); echo "$SID" > "$P/$K.sid"; echo "$N" > "$P/$K.num"
REVIEW_TIMEOUT=1500 nohup "$P/pi-review.sh" "$AGENT" "$WT" "$P/$K-review.txt" "$SID" > "$P/$K-review.out" 2>&1 &
echo "PR #$N $AGENT review started $(date +%H:%M:%S) at $H"
