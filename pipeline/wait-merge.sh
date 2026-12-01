#!/bin/bash
# wait-merge.sh WORKTREE PR : wait for the required checks and merge admission on HEAD, then merge.
# Exits: 0 merged, 2 real check failure, 3 admission publisher down, 4 not merged in time, 5 persistent admission
# failure, 6 unresolved review conversations.
set -uo pipefail
wt=$1; pr=$2; cd "$wt"; H=$(git rev-parse HEAD)
# The merge-admission status is published by a local service. If it is down
# nothing will ever arrive, so check it first and try one restart rather than
# polling into a timeout (2026-11-21: it had been dead for five hours).
publisher_ok() { [[ $(systemctl --user is-active flowstate-admission.service 2>/dev/null) == active ]]; }
if ! publisher_ok; then
  echo "admission publisher is not running; attempting one restart" >&2
  systemctl --user reset-failed flowstate-admission.service 2>/dev/null
  systemctl --user start flowstate-admission.service 2>/dev/null; sleep 8
  if ! publisher_ok; then
    echo "ADMISSION PUBLISHER DOWN: $(journalctl --user -u flowstate-admission.service --no-pager -n 3 2>/dev/null | tail -1)" >&2
    exit 3
  fi
fi
# Poll interval and iteration count are overridable so the test runs in seconds; the defaults are the
# long-standing values (90 polls x 15 s).
POLL=${WAIT_MERGE_POLL:-15}; ITERS=${WAIT_MERGE_ITERS:-90}
S=unknown; admission_failures=0
for i in $(seq "$ITERS"); do
  checks=$(gh pr checks "$pr" 2>&1 || true)
  # Only the branch-protection contexts gate the merge; other jobs can lag.
  P=$(printf '%s\n' "$checks" | awk -F'\t' '$2!="pass" && ($1=="Lint & Format" || $1=="Test (ubuntu-latest)" || $1=="Build")' | wc -l)
  F=$(printf '%s\n' "$checks" | awk -F'\t' '$2=="fail" && $1!="Merge Admission Result" && $1!="flowstate/merge-admission"{print $1}' | paste -sd, -)
  # State and description are fetched separately: the description is free text and must not be parsed with the state.
  SS=$(gh api "repos/baphled/FlowState/commits/$H/status" --jq '[.statuses[]|select(.context=="flowstate/merge-admission")][0].state // "unknown"' 2>/dev/null || echo unknown)
  SD=$(gh api "repos/baphled/FlowState/commits/$H/status" --jq '[.statuses[]|select(.context=="flowstate/merge-admission")][0].description // ""' 2>/dev/null || true)
  S="$SS $SD"
  # FAIL FAST (owner rule 2026-11-30): a failed check is read at once, never waited on or blindly rerun.
  # A real failure (a failing spec, a panic, a compile or lint error) stops here with the failing lines so it is fixed
  # now; only a log that shows runner or network trouble (and no failing spec) earns ONE rerun.
  if [[ -n $F ]]; then
    runs=$(gh run list --commit "$H" --json databaseId,conclusion --jq '.[]|.databaseId')
    log=$(for r in $runs; do gh run view "$r" --log-failed 2>/dev/null; done | sed 's/\x1b\[[0-9;]*m//g' | head -n 4000)
    real=$(printf '%s\n' "$log" | grep -aE '\[FAIL\]|^--- FAIL|^FAIL\b|panic:|\.go:[0-9]+:[0-9]+: |^make: \*\*\*|DATA RACE' | cut -c1-260 | awk '!seen[$0]++' | head -n 25)
    infra=$(printf '%s\n' "$log" | grep -aiE 'runner has received a shutdown signal|lost communication|exceeded the maximum execution time|operation was canceled|TLS handshake timeout|connection reset|503 Service|Unable to resolve action' | head -n 1)
    if [[ -n $real || -z $infra || ${rerun:-0} -ge 1 ]]; then
      echo "CI FAILED FAST ($F): not rerunning. Failing lines:"; printf '%s\n' "${real:-no failing spec found in the log; see gh run view --log-failed}"
      exit 2
    fi
    rerun=1; echo "CI infrastructure failure ($F: $infra): one rerun" >&2
    for r in $runs; do gh run rerun "$r" --failed >/dev/null 2>&1 || true; done
    sleep 20; continue
  fi
  # `next` requires resolved conversations, so an open one blocks the merge forever: name it and stop (exit 6).
  if [[ $P == 0 ]] && ! threads=$("$(dirname "$0")/review_threads.sh" "$pr" 2>&1); then
    printf '%s\n' "$threads" >&2; echo "REVIEW CONVERSATIONS OPEN: resolve them, then run the merge wait again" >&2; exit 6
  fi
  publisher_ok || { echo "ADMISSION PUBLISHER DIED while waiting: $(journalctl --user -u flowstate-admission.service --no-pager -n 3 2>/dev/null | tail -1)" >&2; exit 3; }
  [[ $P == 0 && $S != success* && $i -gt 20 && -z ${warned:-} ]] && { echo "checks are green but admission has said '$S' for 5 minutes" >&2; warned=1; }
  # A failed admission status is normal for a few polls while the publisher rescans; only a persistent one
  # (20 consecutive polls with the required checks green) ends the wait.
  if [[ $P == 0 && $SS == failure ]]; then admission_failures=$((admission_failures + 1)); else admission_failures=0; fi
  if [[ $admission_failures -ge 20 ]]; then
    echo "ADMISSION FAILED (persistent for $admission_failures polls): $SD" >&2
    echo "admission=$S"
    exit 5
  fi
  if [[ $P == 0 && $SS == success ]]; then
    bash scripts/merge_pr.sh --pr "$pr" --base next 2>&1 | tail -1
    [[ $(gh pr view "$pr" --json state --jq .state) == MERGED ]] && break
  fi
  sleep "$POLL"
done
echo "admission=$S"
final=$(gh pr view "$pr" --json state,mergeCommit --jq '"\(.state) \(.mergeCommit.oid)"')
echo "$final"
[[ $final == MERGED* ]] && exit 0
echo "NOT MERGED after $ITERS polls: PR $pr is ${final%% *}, admission=$S" >&2
exit 4
