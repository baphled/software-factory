#!/bin/bash
# release_gate.sh [WORKTREE] : after a merge, fire the release when a release set is complete on the integration
# branch and not on the release branch.
# Runs the release tool (pipeline/release_cli.py) against the release worktree (the profile's
# repository.release_worktree): a dry run first, then the release. Exits 0 when nothing is due, when the dry run
# finds nothing to release, or when the release succeeded; otherwise the tool's exit (2 refused, 4 no profile,
# 6 protection restore mismatch, 7 released but the publisher install failed). Every release log goes to
# <attempts>/<date>-release-gate/. RELEASE_GATE_DRY=1 stops after the dry run. One release runs at a time: the tool
# takes a lock shared with `make release` (release_cli.py), and a run that finds it held ends "release gate: another release is running; skipped" with exit 0. A dry run or
# release that fails any other way leaves <log>/notice.txt (the exit, the record, the next command); the exit is the
# tool's all the same.
# Automatic releases: when no release set is due and the profile's release.auto is not off (the default), the gate waits
# for the tip's checks (as for a set: the push CI starts at the merge, and the due check counts a running check as not
# green), then asks release_policy.py; only a go from it (the policy on, the due check passing, no failed or unfinished
# release before, the mode's rule) goes on to the same dry run, lock and release as a due set. A no is one line, exit 0
# and no log folder; "cannot tell" (2) or a refused profile (4) leaves <log>/notice.txt and is the gate's exit. The
# policy answer, with the reviewed commit that carried it, is the log's due.jsonl.
# After RELEASED, release_notes.py writes <log>/release-notes.md (a failure is a warning, never the release's exit).
# After RELEASED, a profile with release.live_checkout set starts live_sync.py detached (REQ-AUTO-08).
# The project is the worktree's profile (profile.sh, profile.py), or the home's when no worktree is given and
# FACTORY_HOME names one: the repository, the branches and their remote, the evidence folder with its attempts and
# plans, the release sets file, the release worktree and the scratch folder. attest.sh passes the worktree of the
# delivery. The tool reads the same profile itself, from the release worktree's home.
# Two rules for what is handed on. The place: release_gate.py and release_policy.py are asked about the repository,
# never the delivery's worktree, which is removed while the checks are waited for; given no worktree, none is passed.
# The home: the release worktree may be another repository's, so this repository's default home is not handed to
# the tool or the live sync (each finds the release worktree's own); a home set anywhere else is handed on unchanged.
# The tool must run from a checkout whose release branch predates it: a release is cut from what the release
# branch holds, and the Makefile and the tool reach that branch only with the release they cut. So the tool is run
# from an export of the integration branch (git archive of its remote ref, under the scratch folder) against the
# release worktree, never from what the release branch holds. Lifting and restoring the release branch's
# protection, the --no-ff merge, the push, the wait for the Release workflow and the verification of the bot
# commit and its tag are the tool's; a separate record of each is under the attempts folder. A due set on an
# integration branch that holds no pipeline/release_cli.py is refused first: nothing is waited for or touched.
set -uo pipefail
SELF=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")  # before any cd: BASH_SOURCE may be relative
. "$SELF/profile.sh"; factory_load "${1:-}"
ROOT=$FACTORY_PROJECT_ROOT; L=$FACTORY_PATHS_LINKS  # the repository; the scripts
D=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE     # the evidence folder
SETS=$D/$FACTORY_EVIDENCE_PLANS/$FACTORY_EVIDENCE_RELEASE_SETS; MAIN_WT=$FACTORY_REPOSITORY_RELEASE_WORKTREE
REMOTE=$FACTORY_REPOSITORY_REMOTE; NEXT_REF=refs/remotes/$REMOTE/$FACTORY_REPOSITORY_INTEGRATION_BRANCH
MAIN=$FACTORY_REPOSITORY_RELEASE_BRANCH; MAIN_REF=refs/remotes/$REMOTE/$MAIN
args=(); [[ -n ${1:-} ]] && args=(--worktree "$ROOT")
OWN=(); [[ ${FACTORY_HOME:-} == "$ROOT/.factory" ]] && OWN=(env -u FACTORY_HOME)
# wait_checks: up to 45 minutes until every check run on the integration tip has finished (0), else 1.
wait_checks() {
  local pending _ R=${GH_REPO:-$FACTORY_REPOSITORY_SLUG}
  TIP=$(git -C "$ROOT" rev-parse "$NEXT_REF")
  for _ in $(seq 1 90); do
    pending=$(gh api "repos/$R/commits/$TIP/check-runs" --jq '[.check_runs[]|select(.status!="completed")]|length' 2>/dev/null || echo err)
    [[ $pending == 0 ]] && return 0; sleep 30
  done
  return 1
}
git -C "$ROOT" fetch -q "$REMOTE" "$FACTORY_REPOSITORY_INTEGRATION_BRANCH" "$MAIN" || { echo "release gate: fetch failed" >&2; exit 2; }
due=$(python3 -B "$L/release_gate.py" "${args[@]}" --sets "$SETS" --attempts "$D/$FACTORY_EVIDENCE_ATTEMPTS" --repo "$ROOT"); rc=$?
POLICY=0
if [[ $rc -eq 0 && ${FACTORY_RELEASE_AUTO:-off} != off ]]; then
  wait_checks || { echo "release gate: checks on $TIP still running after 45 minutes; run release_gate.sh again" >&2; exit 2; }
  ERR=$(mktemp "$FACTORY_PATHS_SCRATCH/policy-err.XXXXXX") || exit 2
  due=$(python3 -B "$L/release_policy.py" "${args[@]}" 2>"$ERR"); rc=$?; POLICY_ERR=$(cat "$ERR" 2>/dev/null); rm -f "$ERR"
  if [[ $rc -eq 0 ]]; then
    printf 'release gate: no automatic release (%s)\n' "$(printf '%s' "$due" | python3 -c 'import json,sys; print(json.load(sys.stdin)["why"])')"; exit 0
  elif [[ $rc -ne 10 ]]; then
    LOG=$D/$FACTORY_EVIDENCE_ATTEMPTS/$(date -u +%Y-%m-%d)-release-gate; mkdir -p "$LOG"
    printf '%s\n%s\n' "$due" "$POLICY_ERR" > "$LOG/policy.log"
    printf 'release gate: the policy could not decide (exit %s)\nrecord: none\nnext: read %s\n' "$rc" "$LOG/policy.log" > "$LOG/notice.txt"
    echo "release gate: the policy could not decide (exit $rc); see $LOG/policy.log" >&2; exit "$rc"
  fi
  POLICY=1
elif [[ $rc -eq 0 ]]; then
  echo "release gate: no release set is complete and unreleased"; exit 0
fi
[[ $rc -eq 10 ]] || exit "$rc"
# Nothing is released without the tool: a due set on an integration branch that holds no pipeline/release_cli.py is
# refused here, before any check is waited for and before the release worktree is touched.
git -C "$ROOT" cat-file -e "$NEXT_REF:pipeline/release_cli.py" 2>/dev/null || { echo "release gate: the integration branch holds no pipeline/release_cli.py: nothing to release with" >&2; exit 2; }
LOG=$D/$FACTORY_EVIDENCE_ATTEMPTS/$(date -u +%Y-%m-%d)-release-gate; mkdir -p "$LOG"; printf '%s\n' "$due" > "$LOG/due.jsonl"
echo "RELEASE DUE:"; printf '%s\n' "$due"
# The candidate is the integration tip; its push CI starts at the merge, so wait (up to 45 minutes) until every check run
# on it has finished before the dry run, instead of refusing a candidate that is merely still running.
[[ $POLICY -eq 1 ]] || wait_checks || { echo "release gate: checks on $TIP still running after 45 minutes; run release_gate.sh again" >&2; exit 2; }
cd "$MAIN_WT" || exit 2
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo "release gate: release worktree is dirty; not releasing" >&2; exit 2; }
git switch -q "$MAIN" && git merge -q --ff-only "$MAIN_REF" || { echo "release gate: release worktree cannot fast-forward to $REMOTE/$MAIN" >&2; exit 2; }
TOOL=$(mktemp -d "$FACTORY_PATHS_SCRATCH/release-tool.XXXXXX"); git -C "$ROOT" archive "$NEXT_REF" pipeline | tar -x -C "$TOOL"
LOCKED='^release: another release is running'
# notice EXIT LOG STEP: leave <log>/notice.txt, written under a temporary name and renamed, so it is whole or absent.
notice() {
  local code=$1 file=$2 step=$3 record next tmp
  record=$(sed -n 's/^release record: //p' "$file" 2>/dev/null | tail -1)
  [[ -n $record ]] || record=$(ls -d "$D/$FACTORY_EVIDENCE_ATTEMPTS"/*-release-pending-* 2>/dev/null | tail -1)
  if [[ $code -eq 6 && -n $record ]]; then next="make release-restore RECORD=$record"; else next="read $file"; fi
  tmp=$(mktemp "$LOG/.notice.XXXXXX") || return 0
  { printf 'release gate: the %s failed (exit %s)\nrecord: %s\nnext: %s\n' "$step" "$code" "${record:-none}" "$next" > "$tmp" \
      && mv -f "$tmp" "$LOG/notice.txt"; } 2>/dev/null || rm -f "$tmp"
}
release() { "${OWN[@]}" python3 -B "$TOOL/pipeline/release_cli.py" --worktree "$MAIN_WT" "$@"; }
release --dry-run > "$LOG/dry-run.log" 2>&1; rc=$?
[[ $rc -eq 2 ]] && grep -q "$LOCKED" "$LOG/dry-run.log" && { echo "release gate: another release is running; skipped"; exit 0; }
tail -5 "$LOG/dry-run.log"
[[ $rc -eq 0 ]] || { echo "release gate: dry run refused (exit $rc); see $LOG/dry-run.log" >&2; notice "$rc" "$LOG/dry-run.log" "dry run"; exit "$rc"; }
# The tool's dry run answers "nothing to release" (exit 0) when the range holds no releasable commit: stop there.
grep -q '^release: nothing to release' "$LOG/dry-run.log" && { echo "release gate: nothing to release"; exit 0; }
[[ ${RELEASE_GATE_DRY:-0} == 1 ]] && { echo "release gate: dry run only (RELEASE_GATE_DRY=1)"; exit 0; }
release > "$LOG/release.log" 2>&1; rc=$?
[[ $rc -eq 2 ]] && grep -q "$LOCKED" "$LOG/release.log" && { echo "release gate: another release is running; skipped"; exit 0; }
tail -8 "$LOG/release.log"
# Said one way or the other: a failed release never prints the released line (it used to, with an empty tag).
if [[ $rc -eq 0 ]]; then
  git -C "$ROOT" fetch -q --tags "$REMOTE" "$MAIN"
  rm -f "$LOG/notice.txt"  # a notice of an earlier failure the same day is stale now
  TAG=$(git -C "$ROOT" describe --tags --abbrev=0 "$MAIN_REF" 2>/dev/null)
  echo "RELEASED: $TAG"
  # A tool that ships pipeline/release_notes.py writes <log>/release-notes.md from the packets the release holds. Never
  # the changelog's, never the release's: a failure is one warning line and the release stands.
  if [[ -n $TAG && -f $TOOL/pipeline/release_notes.py ]]; then
    python3 -B "$TOOL/pipeline/release_notes.py" "$(git -C "$ROOT" describe --tags --abbrev=0 "$TAG^" 2>/dev/null)" "$TAG" \
      --repo "$ROOT" --attempts "$D/$FACTORY_EVIDENCE_ATTEMPTS" --evidence "$D" --trailer "$FACTORY_RECORDS_METADATA_TRAILER" \
      --out "$LOG/release-notes.md" > "$LOG/release-notes.log" 2>&1 || echo "release gate: warning: release notes not written; see $LOG/release-notes.log" >&2
  fi
  # A tool that ships pipeline/publisher_install.py installs the release it cut into the publisher: a clean checkout
  # of the tag's commit, the installer with --go. The release is already cut, so a failure here is its own exit 7.
  # Off while release.live_checkout is set: the installer takes only that checkout, so live_sync.py installs there.
  if [[ -z ${FACTORY_RELEASE_LIVE_CHECKOUT:-} && -n $TAG && -f $TOOL/pipeline/publisher_install.py ]]; then
    PUB=$FACTORY_PATHS_SCRATCH/publisher-install.$$; rm -rf "$PUB"
    SHA=$(git -C "$ROOT" rev-parse "$TAG^{commit}"); : > "$LOG/publisher-install.log"
    if git clone -q "$ROOT" "$PUB" && git -C "$PUB" checkout -q --detach "$SHA" \
      && python3 -B "$TOOL/pipeline/publisher_install.py" --release "$TAG" --commit "$SHA" --checkout "$PUB" \
           --source "$(git -C "$ROOT" remote get-url "$REMOTE")" --go > "$LOG/publisher-install.log" 2>&1; then
      tail -1 "$LOG/publisher-install.log"; rm -rf "$PUB"
    else
      echo "release gate: $TAG is released but the publisher install failed; see $LOG/publisher-install.log" >&2
      notice 7 "$LOG/publisher-install.log" "publisher install"; rm -rf "$PUB"; exit 7
    fi
  fi
  # Off while release.live_checkout is empty; otherwise live_sync.py moves that checkout to the tag and reinstalls,
  # detached (it waits for a running delivery, so the gate never does), logging to <log>/sync.log.
  if [[ -n ${FACTORY_RELEASE_LIVE_CHECKOUT:-} && -n $TAG ]]; then
    setsid "${OWN[@]}" python3 -B "$SELF/live_sync.py" --worktree "$MAIN_WT" --tag "$TAG" \
      > "$LOG/sync.log" 2>&1 < /dev/null &
  fi
else
  echo "release gate: release failed (exit $rc); see $LOG/release.log" >&2
  notice "$rc" "$LOG/release.log" "release"
fi
exit "$rc"
