#!/bin/bash
# wait-merge.sh WORKTREE PR [SLUG] : wait for the required checks and merge admission on HEAD, then merge and record.
# Any failing check stops the wait at once (exit 2), except the admission status's mirroring check and the
# shadow context (the admission context plus `-shadow`, from profile.py), which is advisory.
# Exits: 0 merged, 2 real check failure, 3 admission publisher down, 4 not merged in time, 5 persistent admission
# failure, 6 unresolved review conversations, 7 the PR was merged at a head other than this worktree's, 8 the merge
# queue ejected the PR (its reason is printed; the entry's queue-entry.json names it too), 9 merged but the record
# was not written. A merge at this worktree's head is recorded, whoever made it: the queue is told, then the writer
# (record_merge.py) writes the delivery note and the landed file under the slug, the argument, else the second field
# of the saved attest arguments. No slug known: no writer, one stderr line, exit 0. A writer that fails: exit 9, its
# lines, then the repair (this script again with the slug) on stderr; `MERGED <commit>` stays the last stdout line.
# No link to the writer where the scripts are: exit 9, one stderr line naming pipeline/install.sh and the run again.
# The merge queue (merge_queue.py; attest.sh enqueued the PR and kept its arguments in paths.work/pr-PR-attest.argv):
# a PR with that file and an entry waits for its turn. Each poll sends the queue the tip, the PR's checks and its
# admission, and acts on what it answers for this PR: wait; rebase (rebase-confirm.sh, stage 04, then the new head is
# re-attested by attest.sh with FACTORY_REATTEST=1, stage 05, and the entry keeps its place); merge only when it is the
# head and the answer names this worktree's head; an eject is exit 8. A rebase confirmation that fails (any exit), or a
# failed re-attest, ejects. A failure a non-head PR meets (exits 2, 5, 6) is waited out behind the head. A PR with no
# such file or entry waits exactly as before. FACTORY_SHIP_SOURCE (default Pi) is the rebase's ship label.
# A PR that is already MERGED at this worktree's head (by hand, by another process) ends the wait at once, exit 0,
# or 9 when the record is not written, before the publisher is asked; the caller (attest.sh) then runs its
# post-merge steps once, as after any merge.
# The admission status can flap (2026-12-16: pending/success on a ~20 s cycle, success for ~4 s), so a poll can miss
# every success: while the checks are green and the status is pending, it is read each WAIT_MERGE_RETRY seconds (1)
# in place of the sleep, and the merge command runs on a success, or on a pending after a success was seen. A failed
# status never merges; the merge command's own --match-head-commit stays the head's guard.
# Every merge made here runs under one lock (paths.work/merge-trial.lock: taken at once if free, else waited for at most
# WAIT_MERGE_LOCK_WAIT seconds, 1800) and against the tip fetched inside it, admission being read again when the lock was
# waited for; no lock, a failed fetch or a failure read: no merge on that try. A head that holds the tip merges as before. A
# head behind the tip merges as it is, with no rebase, only when the forge calls it mergeable (CLEAN, UNSTABLE or
# HAS_HOOKS), merge_behind.py verdict finds no file shared with what the tip gained and merge_behind.py trial passes (the
# project's `merge-trial` gate on the tip plus the head). The result is kept for the head and tip; the merge command then
# runs on each success (or pending after one) for at most WAIT_MERGE_BEHIND_WINDOW seconds (60). Otherwise a queued head
# is rebased as before, an unqueued one is not merged (one stderr line says why) and the wait goes on.
# The publisher unit decides how the service is asked. services.publisher naming the factory's own unit
# (software-factory-publisher.service): the unit's state is read (masked, or not active: exit 3) and then
# `python -B -m runner.admission.health <repository slug>`; every health failure (down, a failing project, an unknown
# project, `policy_unacknowledged: pinned <a> tip <b>`) is exit 3 at once with its reason printed, never exit 4,
# which stays "not merged in time". That unit is never started here (its own Restart= does that). Any other
# unit is the old status service: one restart attempt, as before. A unit the profile does not name is never started.
# A required job left pending after every other job of its run finished (2026-12-16, PR 163: 39.6 minutes) is not
# waited on: once WAIT_MERGE_STUCK_MINUTES (10, the workflows' timeout-minutes) have passed since the last other job
# finished, its run is cancelled and re-run (`gh run rerun --failed`), once per head. The second stall is timed from
# that re-run and stops the wait (exit 4) naming the job. A pending check never merges.
# The worktree's profile (profile.sh, profile.py) names the repository, the checks that gate the merge
# (checks.required), the admission status's context and its mirroring check, the log patterns that tell a real
# failure from an infrastructure one (checks.real_failure, checks.infrastructure: Perl-compatible regular
# expressions, as grep -P reads them, where a leading (?i) means any case), the merge command (commands.merge, the
# built-in `gh pr merge PR --merge` when empty: gates.py runs it), the user unit of the admission publisher (none:
# it is never asked about) and where the scripts are linked.
set -uo pipefail
wt=$1; pr=$2; slug_arg=${3:-}
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$wt"
L=$FACTORY_PATHS_LINKS; publisher=$FACTORY_SERVICES_PUBLISHER
# The status's context, as the jq program's string literal needs it: a backslash and a quote escaped.
context=${FACTORY_CHECKS_ADMISSION_CONTEXT//\\/\\\\}; context=${context//\"/\\\"}
# The names that gate the merge, one per line, for awk to read from the environment (no awk -v: it would read escape
# sequences into them).
FACTORY_REQUIRED_LIST=$(printf '%s\n' ${FACTORY_CHECKS_REQUIRED[@]+"${FACTORY_CHECKS_REQUIRED[@]}"}); export FACTORY_REQUIRED_LIST
cd "$wt"; H=$(git rev-parse HEAD)
S=unknown
W=$FACTORY_PATHS_WORK; ARGV=$W/pr-$pr-attest.argv; queued=0; may=1; head=0; moved=0
mq() { python3 -B "$L/merge_queue.py" --worktree "$wt" "$@"; }
# The queue's step on one event (JSON on stdin); prints its action lines. json_text quotes free text for an event.
queue_step() { printf '%s' "$1" | mq step; }
json_text() { local v; v=$(printf '%s' "$1" | tr -d '\000-\037'); v=${v//\\/\\\\}; printf '%s' "${v//\"/\\\"}"; }
if [[ -f $ARGV ]]; then
  slug=$(tr '\0' '\n' < "$ARGV" | sed -n 2p)
  QE=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$slug/queue-entry.json
  [[ -f $QE ]] && queued=1
fi
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/stage_note.sh"; stage_begin wait-merge "$wt" "${slug_arg:-${slug:-}}"; trap 'stage_end $? merge=${merged_sha:-} head=${H:-} pr=${pr:-}' EXIT
# An event the queue refuses (it takes its lock without waiting) is sent again, five tries in all, POLL seconds apart.
# Every event but observe is sent through it (failed, merged and rebased); a refused observe waits for the next poll,
# which sends a new one.
queue_send() {
  local k out why; for k in 1 2 3 4 5; do
    out=$(queue_step "$2" 2>&1) && { printf '%s' "$out"; return 0; }
    # One line per refusal: event, pr, attempt, reason (the last line of the refusal, squeezed to safe characters).
    why=$(printf '%s' "${out##*$'\n'}" | tr -c 'A-Za-z0-9._-' _ | cut -c1-60)
    printf '%s %s %s %s\n' "$1" "$pr" "$k" "${why:-refused}" >> "$(dirname "$QE")/retries.log" 2>/dev/null ||
      echo "retries.log cannot be written for PR $pr" >&2
    [[ $k == 5 ]] || sleep "${POLL:-1}"
  done
  echo "the queue refused the $1 event for PR $pr five times (see retries.log)" >&2; return 1
}
# Returns 0 when the queue no longer holds this PR after a failure of this exit code (the caller exits), 1 when the PR
# waits behind the head (only the head is ejected) or the queue cannot answer now.
queue_failed() {
  local out; [[ $queued == 1 ]] || return 0
  out=$(queue_send failed "{\"kind\":\"failed\",\"pr\":$pr,\"exit\":$1,\"line\":\"$(json_text "$2")\"}") || return 1
  [[ $out == *"eject $pr "* ]]
}
queue_merged() { [[ $queued != 1 ]] || queue_send merged "{\"kind\":\"merged\",\"pr\":$pr,\"commit\":\"$(json_text "$1")\"}" >/dev/null || true; }
# Both merged paths end here, COMMIT the merge commit: the queue first (a record fault never holds it), then the writer
# under the slug, the argument, else the second field of the saved attest arguments; none: no writer, one stderr line.
merged() {
  local out rc s; merged_sha=$1; queue_merged "$1"
  s=${slug_arg:-${slug:-}}
  if [[ -z $s ]]; then echo "wait-merge: PR $pr merged, no slug known, no record written" >&2; return 0; fi
  if [[ ! -e $L/record_merge.py ]]; then
    echo "wait-merge: $L/record_merge.py is not linked: run pipeline/install.sh from the live checkout, then run wait-merge.sh $wt $pr $s again to write the record" >&2
    return 9
  fi
  out=$(python3 -B "$L/record_merge.py" --worktree "$wt" --pr "$pr" --commit "$1" --slug "$s" 2>&1); rc=$?
  [[ $rc == 0 ]] && return 0
  [[ -z $out ]] || printf '%s\n' "$out" >&2
  echo "wait-merge: PR $pr merged as $1 but record_merge.py exited $rc; run wait-merge.sh $wt $pr $s again to write the record" >&2
  return 9
}
# Already merged: at this head, the wait is over (exit 0, 9 when the record is not written; same last lines as a
# merge made here); at another head, it is not this delivery's merge (exit 7), so no delivery note is made for it.
exit_if_merged() {
  local view final; view=$(gh pr view "$pr" --json state,headRefOid --jq '"\(.state) \(.headRefOid)"' 2>/dev/null) || return 0
  [[ $view == MERGED* ]] || return 0
  if [[ ${view#MERGED } != "$H" ]]; then
    echo "PR $pr is MERGED at head ${view#MERGED }, not at $H: not this delivery's merge" >&2
    # The failed event first; an entry it does not remove (behind the head, held, or refused) is removed by a merged event.
    queue_failed 7 "merged at head ${view#MERGED }" || {
      final=$(gh pr view "$pr" --json state,mergeCommit --jq '"\(.state) \(.mergeCommit.oid)"' 2>/dev/null) &&
        [[ $final =~ ^MERGED\ [0-9a-f]{40}$ ]] && queue_merged "${final#MERGED }"; }
    exit 7
  fi
  echo "PR $pr is already MERGED at $H" >&2
  echo "admission=$S"
  final=$(gh pr view "$pr" --json state,mergeCommit --jq '"\(.state) \(.mergeCommit.oid)"') || final=
  [[ $final == MERGED\ * ]] || { echo "PR $pr is MERGED but its merge commit cannot be read" >&2; exit 4; }
  echo "$final"; merged "${final#MERGED }"; exit $?
}
exit_if_merged
# The merge-admission status is published by a local service. If it is down
# nothing will ever arrive, so check it first and try one restart rather than
# polling into a timeout (2026-11-21: it had been dead for five hours). A project
# whose profile names no publisher has no service to ask.
NEW_UNIT=software-factory-publisher.service
FACTORY_BASE=$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")
publisher_home=${FACTORY_PUBLISHER_HOME:-$HOME/.local/share/software-factory/publisher}
# The new unit: its reason on stdout and a non-zero status when masked, not active, or health says anything but up.
new_publisher_check() {
  local state; state=$(systemctl --user is-enabled "$publisher" 2>/dev/null)
  if [[ $state == masked* ]]; then echo "unit $publisher is masked"; return 1; fi
  if [[ $(systemctl --user is-active "$publisher" 2>/dev/null) != active ]]; then
    echo "unit $publisher is not active: $(journalctl --user -u "$publisher" --no-pager -n 3 2>/dev/null | tail -1)"; return 1
  fi
  # Captured whole, then trimmed: `| head -n 3` would SIGPIPE health under pipefail when it prints more.
  local out status
  out=$(cd "$FACTORY_BASE" && python3 -B -m runner.admission.health "$FACTORY_REPOSITORY_SLUG" --home "$publisher_home" 2>&1)
  status=$?
  head -n 3 <<<"$out"
  return "$status"
}
if [[ $publisher == "$NEW_UNIT" ]]; then
  publisher_ok() { reason=$(new_publisher_check); }
  if ! publisher_ok; then echo "ADMISSION PUBLISHER DOWN: $reason" >&2; exit 3; fi
else
  publisher_ok() { [[ -z $publisher ]] || [[ $(systemctl --user is-active "$publisher" 2>/dev/null) == active ]]; }
fi
if ! publisher_ok; then
  echo "admission publisher is not running; attempting one restart" >&2
  systemctl --user reset-failed "$publisher" 2>/dev/null
  systemctl --user start "$publisher" 2>/dev/null; sleep 8
  if ! publisher_ok; then
    echo "ADMISSION PUBLISHER DOWN: $(journalctl --user -u "$publisher" --no-pager -n 3 2>/dev/null | tail -1)" >&2
    exit 3
  fi
fi
# Poll interval and iteration count are overridable so the test runs in seconds; the defaults are the
# long-standing values (90 polls x 15 s).
POLL=${WAIT_MERGE_POLL:-15}; ITERS=${WAIT_MERGE_ITERS:-90}
RETRY=${WAIT_MERGE_RETRY:-1}; [[ $RETRY =~ ^[1-9][0-9]*$ ]] || RETRY=1
admission_failures=0; seen_success=0; kept=; said=
LOCK_WAIT=${WAIT_MERGE_LOCK_WAIT:-1800}; [[ $LOCK_WAIT =~ ^[0-9]+$ ]] || LOCK_WAIT=1800
WINDOW=${WAIT_MERGE_BEHIND_WINDOW:-60}; [[ $WINDOW =~ ^[0-9]+$ ]] || WINDOW=60
# The admission status's state for HEAD, `unknown` when there is none or the forge does not answer.
admission_state() {
  gh api "repos/$FACTORY_REPOSITORY_SLUG/commits/$H/status" --jq "[.statuses[]|select(.context==\"$context\")][0].state // \"unknown\"" 2>/dev/null || echo unknown
}
# What the queue asks of this PR, from its answer's lines: the rebase and the re-attest change the head (moved=1),
# a merge for this worktree's head sets may, an eject ends the wait (exit 8).
queue_acts() {
  local line
  while read -r line; do
    case $line in
      "eject $pr "*) echo "EJECTED from the merge queue: ${line#eject $pr }" >&2; exit 8;;
      "rebase $pr") if behind_ready && try_merge; then exit_if_merged; else queue_rebase; fi;;  # merged: never rebased
      "re-attest $pr "*) queue_reattest;;
      "merge $pr $H "*) may=1;;
    esac
  done <<<"$1"
}
queue_rebase() {
  local out rc key hits=() msg=$W/$slug-queue-msg.txt
  # KEY is the delivery's key (stage 03): $slug.num when it holds this PR's number, else the one other .num file that
  # does (paths.work keeps the files of older deliveries), else the slug; two or more and none the slug's: none chosen.
  if grep -qx -- "$pr" "$W/$slug.num" 2>/dev/null; then key=$slug
  else
    mapfile -t hits < <(grep -lx -- "$pr" "$W"/*.num 2>/dev/null)
    case ${#hits[@]} in 0) key=$slug;; 1) key=$(basename -- "${hits[0]}" .num);; esac
  fi
  git log -1 --format=%B > "$msg"
  if [[ -n ${key:-} ]]; then out=$("$L/rebase-confirm.sh" "$wt" "$slug" "$msg" "${FACTORY_SHIP_SOURCE:-Pi}" "$pr" "$key" none 2>&1); rc=$?
  else out="no reviewer chosen: more than one .num file holds PR $pr and none is $slug.num"; rc=3; fi
  out=$(queue_send rebased "{\"kind\":\"rebased\",\"pr\":$pr,\"exit\":$rc,\"head\":\"$(git rev-parse HEAD)\",\"line\":\"$(json_text "$(tail -n 1 <<<"$out")")\"}") && queue_acts "$out"
}
queue_reattest() {
  local args=() out
  mapfile -d '' args < "$ARGV"
  if ! out=$(FACTORY_REATTEST=1 "$L/attest.sh" "${args[@]}" 2>&1); then
    queue_failed 7 "re-attest failed: $(tail -n 1 <<<"$out")" || true
    echo "EJECTED from the merge queue: the re-attest of the rebased head failed: $(tail -n 1 <<<"$out")" >&2; exit 8
  fi
  moved=1
}
# The PR that acts as the head: the first entry of the queue's status that its hold file does not hold (the queue's own
# `acting`). Only that PR's script sends the queue an observe, as the answer's one `rebase` order is for it alone.
queue_head() {
  local holds p; holds=$(cat "$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/merge-queue/$FACTORY_REPOSITORY_INTEGRATION_BRANCH/holds.json" 2>/dev/null)
  mq status 2>/dev/null | sed 1d | while read -r p _; do [[ $holds =~ (^|[^0-9])$p([^0-9]|$) ]] || { echo "$p"; break; }; done
}
# One poll of the queue: an ejected entry ends the wait (8); otherwise, if this PR is the head, the queue is told the tip,
# its checks and admission (read above) and answers for it; may says whether it may merge now (a PR that is not the head
# only waits).
queue_turn() {
  local entry tip pushed ci=fail admission='[]' branch='{}' out reason
  [[ $SS == success ]] && seen_success=1
  entry=$(sed -n 's/^ "state": "\(.*\)",\{0,1\}$/\1/p' "$QE") && [[ -n $entry ]] || { echo "the queue entry $QE cannot be read" >&2; exit 8; }
  if [[ $entry == ejected ]]; then  # the record is json.dumps(indent=1): one key a line
    reason=$(sed -n 's/^ "reason": "\(.*\)",\{0,1\}$/\1/p' "$QE"); echo "EJECTED from the merge queue: $reason" >&2; exit 8
  fi
  may=0; head=0
  [[ $(queue_head) == "$pr" ]] || return 0
  head=1
  git fetch -q "$FACTORY_REPOSITORY_REMOTE" "$FACTORY_REPOSITORY_INTEGRATION_BRANCH" 2>/dev/null
  tip=$(git rev-parse "$FACTORY_REPOSITORY_REMOTE/$FACTORY_REPOSITORY_INTEGRATION_BRANCH") || return 0
  pushed=$(gh pr view "$pr" --json headRefOid --jq .headRefOid 2>/dev/null || true)
  [[ -z $pushed ]] || branch="{\"$pr\":\"$pushed\"}"
  [[ $P == 0 && -z $F ]] && ci=pass
  if [[ $ci == pass ]] && { [[ $SS == success ]] || [[ $seen_success == 1 && $SS == pending ]]; }; then admission="[[$pr,\"$H\",\"$tip\"]]"; fi
  out=$(queue_step "{\"kind\":\"observe\",\"tip\":\"$tip\",\"branch\":$branch,\"ci\":{\"$pr\":\"$ci\"},\"admission\":$admission}" 2>&1) \
    || { printf '%s\n' "$out" >&2; return 0; }  # refused (the lock is held) or cannot run: wait for the next poll
  queue_acts "$out"
  return 0
}
STUCK=${WAIT_MERGE_STUCK_MINUTES:-10}; [[ $STUCK =~ ^[0-9]+$ ]] || STUCK=10
stuck_reruns=0; stuck_since=0
# The names (comma-joined) of the required jobs stuck in one run of HEAD, and that run's id in stuck_run; status 1 when
# none. Stuck: no job of the run is running, every one still open (never started) is a required one, at least one job finished, and STUCK minutes have
# passed since the last finish or since the re-run. Each job is read as `name, status, epoch of completion`.
find_stuck() {
  local r rows hit now; now=$(date +%s)
  for r in $(gh run list --commit "$H" --json databaseId --jq '.[]|.databaseId' 2>/dev/null); do
    rows=$(gh run view "$r" --json jobs --jq '.jobs[]|[.name,.status,(if .status=="completed" then (.completedAt|fromdate) else 0 end)]|@tsv' 2>/dev/null) || continue
    hit=$(printf '%s\n' "$rows" | awk -F'\t' -v now="$now" -v mins="$STUCK" -v since="$stuck_since" '
      BEGIN { n = split(ENVIRON["FACTORY_REQUIRED_LIST"], r, "\n"); for (i = 1; i <= n; i++) if (r[i] != "") need[r[i]] = 1; last = since }
      $2 == "completed" { done++; if ($3 > last) last = $3; next }
      $2 == "in_progress" { running = 1; next }
      NF { if (!($1 in need)) bad = 1; names = names (names == "" ? "" : ",") $1 }
      END { if (names != "" && !bad && !running && done > 0 && now - last >= mins * 60) print names }')
    [[ -n $hit ]] && { stuck_run=$r; stuck_names=$hit; return 0; }
  done
  return 1
}
# The profile's merge command, then whether the PR is merged.
merge_cmd() {
  factory_command merge --worktree . --var "PR=$pr" --var "HEAD_SHA=$H" || true  # whether it merged is read below
  [[ $(gh pr view "$pr" --json state --jq .state) == MERGED ]]
}
# Checks green and admission success, or pending after a success: the state in which a merge may be tried.
behind_ready() { [[ $P == 0 && -z $F ]] && { [[ $SS == success ]] || [[ $seen_success == 1 && $SS == pending ]]; }; }
# Every merge, under the lock, after a fetch made inside it. Returns 0 merged.
try_merge() {
  local fd waited=0 rc=1
  exec {fd}>"$W/merge-trial.lock" || return 1
  if flock -n "$fd" || { waited=1; flock -w "$LOCK_WAIT" "$fd"; }; then locked_merge "$waited"; rc=$?; fi
  exec {fd}>&-; return "$rc"
}
locked_merge() {
  local tip
  git fetch -q "$FACTORY_REPOSITORY_REMOTE" "$FACTORY_REPOSITORY_INTEGRATION_BRANCH" {fd}>&- 2>/dev/null || return 1  # no lock for a child
  tip=$(git rev-parse "$FACTORY_REPOSITORY_REMOTE/$FACTORY_REPOSITORY_INTEGRATION_BRANCH" 2>/dev/null)  # none: git says 128 below
  [[ $1 == 0 || $(admission_state) != failure ]] || return 1  # the lock was waited for: admission is read again
  git merge-base --is-ancestor "$tip" "$H" 2>/dev/null
  case $? in 0) merge_cmd;; 1) behind_merge "$tip";; *) return 1;; esac
}
run_behind() { local out rc; out=$(python3 -B "$L/merge_behind.py" "$1" --worktree "$wt" "${@:2}" 2>&1); rc=$?; echo "wait-merge: $out" >&2; return "$rc"; }
# A head behind the tip $1: no rebase when the forge calls it mergeable and the verdict and the trial pass, kept for this
# head and tip (a moved tip voids it); then the merge command on each success for at most WINDOW seconds.
behind_merge() {
  local key="$H $1" view state base k s
  [[ $kept == "fail $key" ]] && return 1
  if [[ $kept != "pass $key" ]]; then
    view=$(gh pr view "$pr" --json baseRefOid,mergeStateStatus --jq '"\(.baseRefOid) \(.mergeStateStatus)"' 2>/dev/null)  # a read that fails is no state: below
    state=${view##* }; base=${view% *}
    [[ $state == CLEAN || $state == UNSTABLE || $state == HAS_HOOKS ]] || {
      [[ $said == "$key $state" ]] || { said="$key $state"; echo "wait-merge: not merging: the forge's merge state is '$state'" >&2; }
      return 1; }
    kept="fail $key"
    run_behind verdict --base "$base" --head "$H" --tip "$1" && run_behind trial --head "$H" --tip "$1" || return 1
    kept="pass $key"
    git fetch -q "$FACTORY_REPOSITORY_REMOTE" "$FACTORY_REPOSITORY_INTEGRATION_BRANCH" {fd}>&- 2>/dev/null &&
      [[ $(git rev-parse "$FACTORY_REPOSITORY_REMOTE/$FACTORY_REPOSITORY_INTEGRATION_BRANCH") == "$1" ]] || return 1
    exit_if_merged
  fi
  merge_cmd && return 0
  for ((k = 0; k < WINDOW / RETRY; k++)); do
    sleep "$RETRY"; s=$(admission_state)
    [[ $s == failure ]] && return 1
    [[ $s == success || $s == pending ]] && merge_cmd && return 0  # a success was seen: this try needs one
  done
  return 1
}
# Sleep POLL seconds. With the checks green and the status pending, sleep RETRY at a time and read the status each
# time (only its state), merging on a success: the poll interval alone can miss a short success. A PR with no queue
# entry, or the queue's head (head), uses the window. A queued head sends each success it reads to the queue before the
# merge and merges only when the queue answers merge (may); a rebase the queue orders there ends the window.
# Returns 0 merged.
# A new head (the queue rebased and re-attested): nothing read of the old one counts.
new_head() { moved=0; H=$(git rev-parse HEAD); seen_success=0; admission_failures=0; rerun=0; stuck_reruns=0; stuck_since=0; }
sleep_or_merge() {
  local steps=0 k state
  [[ $POLL =~ ^[0-9]+$ ]] && steps=$((POLL / RETRY))  # a fractional poll keeps the plain sleep
  if [[ $P != 0 || ($may != 1 && $head != 1) || $SS != pending || $steps -lt 1 ]]; then sleep "$POLL"; return 1; fi
  for ((k = 0; k < steps; k++)); do
    sleep "$RETRY"
    state=$(admission_state)
    [[ $state == success ]] || continue
    seen_success=1
    if [[ $queued == 1 ]]; then
      queue_turn
      if [[ $moved == 1 ]]; then new_head; return 1; fi
      [[ $may == 1 ]] || continue
    fi
    if try_merge; then S="success $SD"; return 0; fi
  done
  return 1
}
for i in $(seq "$ITERS"); do
  exit_if_merged
  checks=$(gh pr checks "$pr" 2>&1 || true)
  # Only the profile's required checks gate the merge; other jobs can lag.
  P=$(printf '%s\n' "$checks" | awk -F'\t' 'BEGIN { n = split(ENVIRON["FACTORY_REQUIRED_LIST"], r, "\n"); for (i = 1; i <= n; i++) if (r[i] != "") need[r[i]] = 1 } $2!="pass" && ($1 in need)' | wc -l)
  # The context and the mirroring check are read from the environment the profile was loaded into (no awk -v: it
  # would read escape sequences into them).
  F=$(printf '%s\n' "$checks" | awk -F'\t' '$2=="fail" && $1!=ENVIRON["FACTORY_CHECKS_ADMISSION_RESULT"] && $1!=ENVIRON["FACTORY_CHECKS_ADMISSION_CONTEXT"] && $1!=ENVIRON["FACTORY_CHECKS_ADMISSION_SHADOW_CONTEXT"]{print $1}' | paste -sd, -)
  # The trial publisher's context is advisory: named once on stderr, never a reason to stop.
  if [[ -n $FACTORY_CHECKS_ADMISSION_SHADOW_CONTEXT && -z ${shadow_said:-} ]] \
     && printf '%s\n' "$checks" | awk -F'\t' '$2=="fail" && $1==ENVIRON["FACTORY_CHECKS_ADMISSION_SHADOW_CONTEXT"]{f=1} END{exit !f}'; then
    echo "advisory: $FACTORY_CHECKS_ADMISSION_SHADOW_CONTEXT is failing (the trial publisher disagrees); not gating the merge" >&2; shadow_said=1
  fi
  # State and description are fetched separately: the description is free text and must not be parsed with the state.
  SS=$(admission_state)
  SD=$(gh api "repos/$FACTORY_REPOSITORY_SLUG/commits/$H/status" --jq "[.statuses[]|select(.context==\"$context\")][0].description // \"\"" 2>/dev/null || true)
  S="$SS $SD"
  if [[ $queued == 1 ]]; then
    queue_turn
    if [[ $moved == 1 ]]; then new_head; continue; fi
  fi
  # FAIL FAST (owner rule 2026-11-30): a failed check is read at once, never waited on or blindly rerun.
  # A real failure (a failing spec, a panic, a compile or lint error) stops here with the failing lines so it is fixed
  # now; only a log that shows runner or network trouble (and no failing spec) earns ONE rerun.
  if [[ -n $F ]]; then
    runs=$(gh run list --commit "$H" --json databaseId,conclusion --jq '.[]|.databaseId')
    log=$(for r in $runs; do gh run view "$r" --log-failed 2>/dev/null; done | sed 's/\x1b\[[0-9;]*m//g' | head -n 4000)
    # An empty pattern matches nothing (to grep it would match every line).
    real=; infra=
    [[ -z $FACTORY_CHECKS_REAL_FAILURE ]] || real=$(printf '%s\n' "$log" | LC_ALL=C grep -aP -e "$FACTORY_CHECKS_REAL_FAILURE" | cut -c1-260 | awk '!seen[$0]++' | head -n 25)
    [[ -z $FACTORY_CHECKS_INFRASTRUCTURE ]] || infra=$(printf '%s\n' "$log" | LC_ALL=C grep -aP -e "$FACTORY_CHECKS_INFRASTRUCTURE" | head -n 1)
    if [[ -n $real || -z $infra || ${rerun:-0} -ge 1 ]]; then
      echo "CI FAILED FAST ($F): not rerunning. Failing lines:"; printf '%s\n' "${real:-no failing spec found in the log; see gh run view --log-failed}"
      if queue_failed 2 "CI FAILED FAST ($F)"; then exit 2; fi
      sleep "$POLL"; continue
    fi
    rerun=1; echo "CI infrastructure failure ($F: $infra): one rerun" >&2
    for r in $runs; do gh run rerun "$r" --failed >/dev/null 2>&1 || true; done
    sleep 20; continue
  fi
  # A required job stuck pending: one re-run per head, then stop naming it (a pending check never merges).
  if [[ -z $F && $P != 0 ]] && find_stuck; then
    if [[ $stuck_reruns -ge 1 ]]; then
      echo "STUCK CHECK ($stuck_names): still pending $STUCK minutes after its re-run; not re-running again" >&2; exit 4
    fi
    stuck_reruns=1; echo "STUCK CHECK ($stuck_names): pending since the other jobs finished; cancelling and re-running run $stuck_run once" >&2
    gh run cancel "$stuck_run" >/dev/null 2>&1 || true
    rerun_done=0  # a run takes a moment to end, so the re-run is tried a few times
    for k in 1 2 3 4 5 6; do gh run rerun "$stuck_run" --failed >/dev/null 2>&1 && { rerun_done=1; break; }; sleep 5; done
    if [[ $rerun_done != 1 ]]; then  # the run is cancelled now and nothing re-ran it: waiting on would only run out the clock
      echo "STUCK CHECK ($stuck_names): the re-run of run $stuck_run was refused; it counts as the one re-run" >&2; exit 4
    fi
    stuck_since=$(date +%s); continue
  fi
  # The integration branch requires resolved conversations, so an open one blocks the merge forever: name it and stop
  # (exit 6).
  if [[ $P == 0 ]] && ! threads=$("$L/review_threads.sh" "$pr" "$FACTORY_REPOSITORY_SLUG" 2>&1); then
    printf '%s\n' "$threads" >&2; echo "REVIEW CONVERSATIONS OPEN: resolve them, then run the merge wait again" >&2
    queue_failed 6 "review conversations open" || { sleep "$POLL"; continue; }; exit 6
  fi
  publisher_ok || { echo "ADMISSION PUBLISHER DIED while waiting: ${reason:-$(journalctl --user -u "$publisher" --no-pager -n 3 2>/dev/null | tail -1)}" >&2; exit 3; }
  [[ $P == 0 && $S != success* && $i -gt 20 && -z ${warned:-} ]] && { echo "checks are green but admission has said '$S' for 5 minutes" >&2; warned=1; }
  # A failed admission status is normal for a few polls while the publisher rescans; only a persistent one
  # (20 consecutive polls with the required checks green) ends the wait.
  if [[ $P == 0 && $SS == failure ]]; then admission_failures=$((admission_failures + 1)); else admission_failures=0; fi
  if [[ $admission_failures -ge 20 ]]; then
    echo "ADMISSION FAILED (persistent for $admission_failures polls): $SD" >&2
    echo "admission=$S"
    queue_failed 5 "admission failed: $SD" || { sleep "$POLL"; continue; }; exit 5
  fi
  [[ $SS == success ]] && seen_success=1
  if [[ $P == 0 && $may == 1 ]] && { [[ $SS == success ]] || [[ $seen_success == 1 && $SS == pending ]]; }; then
    try_merge && break
  fi
  sleep_or_merge && break
done
echo "admission=$S"
final=$(gh pr view "$pr" --json state,mergeCommit --jq '"\(.state) \(.mergeCommit.oid)"')
echo "$final"
[[ $final == MERGED* ]] && { merged "${final#MERGED }"; exit $?; }
echo "NOT MERGED after $ITERS polls: PR $pr is ${final%% *}, admission=$S" >&2
exit 4
