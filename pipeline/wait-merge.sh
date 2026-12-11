#!/bin/bash
# wait-merge.sh WORKTREE PR : wait for the required checks and merge admission on HEAD, then merge.
# Any failing check stops the wait at once (exit 2), except the admission status's mirroring check and the
# shadow context (the admission context plus `-shadow`, from profile.py), which is advisory.
# Exits: 0 merged, 2 real check failure, 3 admission publisher down, 4 not merged in time, 5 persistent admission
# failure, 6 unresolved review conversations.
# The publisher unit decides how the service is asked. services.publisher naming the factory's own unit
# (software-factory-publisher.service): the unit's state is read (masked, or not active: exit 3) and then
# `python -B -m runner.admission.health <repository slug>`; every health failure (down, a failing project, an unknown
# project, `policy_unacknowledged: pinned <a> tip <b>`) is exit 3 at once with its reason printed, never exit 4,
# which stays "not merged in time". That unit is never started here (its own Restart= does that). Any other
# unit is the old status service: one restart attempt, as before. A unit the profile does not name is never started.
# The worktree's profile (profile.sh, profile.py) names the repository, the checks that gate the merge
# (checks.required), the admission status's context and its mirroring check, the log patterns that tell a real
# failure from an infrastructure one (checks.real_failure, checks.infrastructure: Perl-compatible regular
# expressions, as grep -P reads them, where a leading (?i) means any case), the merge command (commands.merge, the
# built-in `gh pr merge PR --merge` when empty: gates.py runs it), the user unit of the admission publisher (none:
# it is never asked about) and where the scripts are linked.
set -uo pipefail
wt=$1; pr=$2
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$wt"
L=$FACTORY_PATHS_LINKS; publisher=$FACTORY_SERVICES_PUBLISHER
# The status's context, as the jq program's string literal needs it: a backslash and a quote escaped.
context=${FACTORY_CHECKS_ADMISSION_CONTEXT//\\/\\\\}; context=${context//\"/\\\"}
# The names that gate the merge, one per line, for awk to read from the environment (no awk -v: it would read escape
# sequences into them).
FACTORY_REQUIRED_LIST=$(printf '%s\n' ${FACTORY_CHECKS_REQUIRED[@]+"${FACTORY_CHECKS_REQUIRED[@]}"}); export FACTORY_REQUIRED_LIST
cd "$wt"; H=$(git rev-parse HEAD)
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
S=unknown; admission_failures=0
for i in $(seq "$ITERS"); do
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
  SS=$(gh api "repos/$FACTORY_REPOSITORY_SLUG/commits/$H/status" --jq "[.statuses[]|select(.context==\"$context\")][0].state // \"unknown\"" 2>/dev/null || echo unknown)
  SD=$(gh api "repos/$FACTORY_REPOSITORY_SLUG/commits/$H/status" --jq "[.statuses[]|select(.context==\"$context\")][0].description // \"\"" 2>/dev/null || true)
  S="$SS $SD"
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
      exit 2
    fi
    rerun=1; echo "CI infrastructure failure ($F: $infra): one rerun" >&2
    for r in $runs; do gh run rerun "$r" --failed >/dev/null 2>&1 || true; done
    sleep 20; continue
  fi
  # The integration branch requires resolved conversations, so an open one blocks the merge forever: name it and stop
  # (exit 6).
  if [[ $P == 0 ]] && ! threads=$("$L/review_threads.sh" "$pr" "$FACTORY_REPOSITORY_SLUG" 2>&1); then
    printf '%s\n' "$threads" >&2; echo "REVIEW CONVERSATIONS OPEN: resolve them, then run the merge wait again" >&2; exit 6
  fi
  publisher_ok || { echo "ADMISSION PUBLISHER DIED while waiting: ${reason:-$(journalctl --user -u "$publisher" --no-pager -n 3 2>/dev/null | tail -1)}" >&2; exit 3; }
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
    factory_command merge --worktree . --var "PR=$pr" --var "HEAD_SHA=$H" || true  # whether it merged is read below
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
