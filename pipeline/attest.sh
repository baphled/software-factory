#!/bin/bash
# attest.sh WORKTREE SLUG PR REVIEWER_SESSION FINDINGS SUMMARY ORACLE BODYFILE
# Signs review + execution for HEAD, puts the Agent-Review ref in the PR body, then waits and merges.
set -euo pipefail
P=$HOME/.cache/flowstate-pipeline; AT=$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")/signers/attest.py
PY=$(python3 -I "$P/profile.py" home --worktree "$1")/venv/bin/python  # the home's virtualenv: FACTORY_HOME or <project>/.factory
wt=$1; slug=$2; pr=$3; rs=$4; findings=$5; summary=$6; oracle=$7; body=$8
A=$HOME/Dropbox/FlowState/Metadata/attempts/$slug; D=dropbox:/FlowState/Metadata/attempts/$slug
cd "$wt"; H=$(git rev-parse HEAD); B=$(git log -1 --format=%P HEAD)
# Every review conversation, including a bot reviewer's, is answered and resolved before anything is signed.
"$P/review_threads.sh" "$pr" || { echo "attest: not signing PR $pr while review conversations are open (see above)" >&2; exit 1; }
$PY $AT review --metadata-ref "$D/agent-review-$H.json" --head-sha "$H" --base-sha "$B" --pr-number "$pr" \
  --reviewer-session "$rs" --implementer-session "$PI_SESSION_ID" --findings "$findings" \
  --summary "$summary" --oracle-evidence "$oracle" \
  --execution-ref "$D/review-execution-$H.json" --out "$A/agent-review-$H.json" | tail -1
$PY $AT execution --review-file "$A/agent-review-$H.json" --out "$A/review-execution-$H.json" | tail -1
grep -v '^Agent-Review:' "$body" > "$body.tmp"; printf '\nAgent-Review: %s\n' "$D/agent-review-$H.json" >> "$body.tmp"; mv "$body.tmp" "$body"
gh pr edit "$pr" --body-file "$body" >/dev/null
"$P/wait-merge.sh" "$wt" "$pr"; rc=$?
[[ $rc -eq 0 ]] || exit "$rc"
# A merged packet gets its delivery note, then the release gate checks whether a release set is complete.
merged=$(gh pr view "$pr" --json mergeCommit --jq .mergeCommit.oid)
python3 -B "$P/record_delivery.py" "$A" "$merged" || exit 1
# Releases run in parallel with delivery (owner direction 2 December 2026): the gate is fire-and-forget so
# merges never wait on a release, and its log lands beside the attempt.
nohup bash "$P/release_gate.sh" > "$P/$slug-release.log" 2>&1 &
