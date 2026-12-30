#!/bin/bash
# attest.sh WORKTREE SLUG PR REVIEWER_SESSION IMPLEMENTER_SESSION FINDINGS SUMMARY ORACLE BODYFILE
# Run in a signer turn (pi-review.sh --turn --role sign): the signer, attest.py, refuses a running session (PI_SESSION_ID)
# that is not a persisted session launched as a review.signers agent, or is the reviewer's or the implementer's.
# Refuses unless check.md in the attempt folder passes this head or patch (check_record.py). Signs review + execution for HEAD, puts the review record's reference in the PR body, joins the merge queue
# (merge_queue.py enqueue: its entry's queue-entry.json lands in the attempt folder), then waits for its turn and merges.
# FACTORY_REATTEST=1 (wait-merge.sh sets it for the queue's own rebase of the head): sign and enqueue the new head,
# keeping the entry's place, then stop with exit 0 before any wait.
# The project is the worktree's profile (profile.sh, profile.py): its home (the signer's Python is its virtualenv),
# its evidence folder and references, the review records' file names and the PR body's trailer, its repository, and
# where the scripts and the delivery's state live. With `evidence.deliveries = "store"` the release gate's log is kept in
# the folder delivery_dir.sh names, by the digest rule (the verdict, exit, size and sha256 always; the log whole when it is
# at most evidence.log_max_bytes, else its first and last 50 lines); pr-N-attest.argv, a command line, stays in paths.work.
# After review_threads.sh and before the signer, pipeline/checks/review_weighs.py (beside this script's real folder)
# judges the pull request review: the newest message of the reviewer's session holding a WEAKENS/STRENGTHENS: section
# (a later rebase confirmation is read past) must weigh every path of the first parent's diff to HEAD, against the
# plan the packet record's plan_ref names in evidence.plans. Exit 1 and nothing is signed when it does not, or when
# the diff cannot be read, a changed path starts with `-` (the check's parser would read it as an option) or the
# record cannot be read; the check's own exit 2 (a plan file missing, a session outside the Pi store) stops the
# script too. A record missing or naming no plan (a repair, an amend) is not judged: the script says so and goes on.
set -euo pipefail
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "${1:-}"
[[ $# -eq 9 ]] || { echo "usage: attest.sh WORKTREE SLUG PR REVIEWER_SESSION IMPLEMENTER_SESSION FINDINGS SUMMARY ORACLE BODYFILE" >&2; exit 2; }
wt=$1; slug=$2; pr=$3; rs=$4; is=$5; findings=$6; summary=$7; oracle=$8; body=$9
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/stage_note.sh"; stage_begin attest "$wt" "$slug"; trap 'stage_end $? merge=${merged:-} head=${H:-} pr=${pr:-}' EXIT
AT=$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")/signers/attest.py  # the signer, beside the pipeline
PY=$FACTORY_HOME/venv/bin/python  # the home's virtualenv
L=$FACTORY_PATHS_LINKS; W=$FACTORY_PATHS_WORK  # the scripts; this delivery's state
store=0; SD=$W; [[ ${FACTORY_EVIDENCE_DELIVERIES:-work} != store ]] || store=1
if (( store )); then
  SD=$("$L/delivery_dir.sh" "$slug") || exit 1
  [[ -w $SD ]] || { echo "attest: $SD is not writable: nothing signed" >&2; exit 1; }
fi
A=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$slug  # this delivery's folder
D=$FACTORY_EVIDENCE_REF_PREFIX/$FACTORY_EVIDENCE_ATTEMPTS/$slug                     # its references
cd "$wt"; H=$(git rev-parse HEAD); B=$(git log -1 --format=%P HEAD)
review=$(factory_fill "$FACTORY_RECORDS_AGENT_REVIEW_FILE" head="$H")        # the record's file name, {head} filled in
execution=$(factory_fill "$FACTORY_RECORDS_REVIEW_EXECUTION_FILE" head="$H")
# The independent check's record must be a pass for this head or this patch (check_record.py); nothing skips it.
python3 -I "$L/check_record.py" "$A" "$H" "$B" || { echo "attest: not signing PR $pr: the check record does not pass this head" >&2; exit 1; }
# Every review conversation, including a bot reviewer's, is answered and resolved before anything is signed.
"$L/review_threads.sh" "$pr" "$FACTORY_REPOSITORY_SLUG" || { echo "attest: not signing PR $pr while review conversations are open (see above)" >&2; exit 1; }
# The review's weighing (the header): the record is read with builtins, the paths are the first parent's diff to HEAD
# (never globbed), and the check's one line is on stderr, its stdout dropped.
record=; if [[ -e $A/$FACTORY_RECORDS_PACKET_FILE ]]; then { record=$(<"$A/$FACTORY_RECORDS_PACKET_FILE"); } 2>/dev/null \
  || { echo "attest: not signing PR $pr: the packet record cannot be read" >&2; exit 1; }; fi
if [[ $record =~ \"plan_ref\"[[:space:]]*:[[:space:]]*\"([^\"]+)\" ]]; then
  diff=$(GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.quotePath GIT_CONFIG_VALUE_0=false git diff --name-only "${B%% *}" "$H") || { echo "attest: not signing PR $pr: the changed paths cannot be read" >&2; exit 1; }
  mapfile -t changed <<< "$diff"; [[ -n $diff ]] || changed=()  # one path a line, never split or globbed
  [[ $'\n'$diff != *$'\n'-* ]] || { echo "attest: not signing PR $pr: a changed path starts with -" >&2; exit 1; }
  rc=0; err=$(python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/checks/review_weighs.py" --plan \
      "$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_PLANS/${BASH_REMATCH[1]##*/}" --newest "$rs" \
      --path ${changed[@]+"${changed[@]}"} 2>&1 >/dev/null) || rc=$?; [[ -z $err ]] || printf '%s\n' "$err" >&2
  (( rc != 1 )) || { [[ $err == "review-weighs refused: "* ]] && echo "attest: not signing PR $pr: the review does not weigh every change" >&2 \
    || echo "attest: not signing PR $pr: the weighing check ended with no verdict" >&2; }
  (( rc == 0 )) || exit "$rc"
else
  echo "attest: the packet record names no plan: the review's weighing is not judged" >&2
fi
"$PY" "$AT" review --metadata-ref "$D/$review" --head-sha "$H" --base-sha "$B" --pr-number "$pr" \
    --reviewer-session "$rs" --implementer-session "$is" --findings "$findings" \
    --summary "$summary" --oracle-evidence "$oracle" \
    --execution-ref "$D/$execution" --out "$A/$review" | tail -1
"$PY" "$AT" execution --review-file "$A/$review" --out "$A/$execution" | tail -1
# Every line that starts with the trailer goes, and one is written at the end: a literal match on the profile's
# trailer (read from the environment, as awk -v would read escape sequences into it), and a body of nothing else
# is not an error, as a `grep -v` that selects no line would be under `set -e`.
awk 'index($0, ENVIRON["FACTORY_RECORDS_REVIEW_TRAILER"] ":") != 1' "$body" > "$body.tmp"
printf '\n%s: %s\n' "$FACTORY_RECORDS_REVIEW_TRAILER" "$D/$review" >> "$body.tmp"; mv "$body.tmp" "$body"
gh pr edit "$pr" --body-file "$body" >/dev/null
# The arguments are kept (after the queue takes the PR) for the queue's re-attest of a head it rebased (wait-merge.sh
# runs this script again). A second live entry without the qualification record is refused: the PR, signed by now,
# waits unqueued as before (no saved arguments, no queue-entry.json); any other refusal stops here.
if queued=$(python3 -B "$L/merge_queue.py" --worktree "$wt" enqueue --attempt "$slug" --pr "$pr" --head "$H" --base "$B" 2>&1); then
  printf '%s\0' "$@" > "$W/pr-$pr-attest.argv"
elif [[ $queued == *"no qualification record"* && -z ${FACTORY_REATTEST:-} ]]; then
  echo "attest: PR $pr waits unqueued, as before: $queued" >&2; rm -f "$W/pr-$pr-attest.argv"
else
  echo "attest: the merge queue did not take PR $pr: $queued" >&2; exit 1
fi
[[ -z ${FACTORY_REATTEST:-} ]] || exit 0
"$L/wait-merge.sh" "$wt" "$pr"; rc=$?
[[ $rc -eq 0 ]] || exit "$rc"
# A merged packet gets its delivery note, then the release gate checks whether a release set is complete.
merged=$(gh pr view "$pr" --json mergeCommit --jq .mergeCommit.oid)
python3 -B "$L/record_delivery.py" "$wt" "$A" "$merged" || exit 1
# Releases run in parallel with delivery (owner direction 2 December 2026): the gate is fire-and-forget so
# merges never wait on a release, and its log lands beside the attempt.
if (( ! store )); then nohup bash "$L/release_gate.sh" "$wt" > "$W/$slug-release.log" 2>&1 &
else
  # keep_log NAME FILE EXIT: the digest rule, as ship.sh has it: NAME.digest always, NAME.log whole, or .head and .tail.
  keep_log() {
    local n=$SD/$slug-$1 f=$2 rc=$3 size sum
    rm -f -- "$n.log" "$n.head" "$n.tail" "$n.digest"
    size=$(stat -c %s -- "$f"); sum=$(sha256sum < "$f" | cut -d' ' -f1)
    printf 'verdict: %s\nexit: %s\nsize: %s\nsha256: %s\n' "$( ((rc)) && echo fail || echo pass)" "$rc" "$size" "$sum" > "$n.digest"
    if (( size == 0 )); then return 0
    elif (( size <= FACTORY_EVIDENCE_LOG_MAX_BYTES )); then cp -- "$f" "$n.log"
    else head -n 50 -- "$f" > "$n.head"; tail -n 50 -- "$f" > "$n.tail"; fi
  }
  # The gate runs on after this script ends: its log is built in the scratch and kept whole or digested when it ends.
  log=$(mktemp "$FACTORY_PATHS_SCRATCH/release.XXXXXX")
  ( trap '' HUP; rc=0; nohup bash "$L/release_gate.sh" "$wt" > "$log" 2>&1 || rc=$?; keep_log release "$log" "$rc"; rm -f -- "$log" ) >/dev/null 2>&1 &
fi
