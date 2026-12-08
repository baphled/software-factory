#!/bin/bash
# release_gate.sh [WORKTREE] : after a merge, fire the release when a release set is complete on next and not on main.
# Runs the repository release tool from the release worktree (the profile's repository.release_worktree): a dry run
# first, then the release. Exits 0 when nothing is due or the release succeeded; otherwise the release tool's exit
# (2 refused, 6 protection restore mismatch). Every release log goes to <attempts>/<date>-release-gate/.
# RELEASE_GATE_DRY=1 stops after the dry run.
# The project is the worktree's profile (profile.sh, profile.py), or the home's when no worktree is given and
# FACTORY_HOME names one: the repository, the evidence folder with its attempts and plans, the release sets file, the
# release worktree and the scratch folder. attest.sh passes the worktree of the delivery.
# NOT YET EXTRACTED (job release-tool-extraction): the release tool itself (python3 -B -m scripts.release_cli, taken
# from an export of origin/next's scripts/), the release branches and the wait for the push checks are still this
# script's own; until that job they are what the first project's delivery used.
set -uo pipefail
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "${1:-}"
ROOT=$FACTORY_PROJECT_ROOT; L=$FACTORY_PATHS_LINKS  # the repository; the scripts
D=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE     # the evidence folder
SETS=$D/$FACTORY_EVIDENCE_PLANS/$FACTORY_EVIDENCE_RELEASE_SETS; MAIN_WT=$FACTORY_REPOSITORY_RELEASE_WORKTREE
args=(); [[ -n ${1:-} ]] && args=(--worktree "$1")
git -C "$ROOT" fetch -q origin next main || { echo "release gate: fetch failed" >&2; exit 2; }
due=$(python3 -B "$L/release_gate.py" "${args[@]}" --sets "$SETS" --attempts "$D/$FACTORY_EVIDENCE_ATTEMPTS" --repo "$ROOT"); rc=$?
[[ $rc -eq 0 ]] && { echo "release gate: no release set is complete and unreleased"; exit 0; }
[[ $rc -eq 10 ]] || exit "$rc"
LOG=$D/$FACTORY_EVIDENCE_ATTEMPTS/$(date -u +%Y-%m-%d)-release-gate; mkdir -p "$LOG"; printf '%s\n' "$due" > "$LOG/due.jsonl"
echo "RELEASE DUE:"; printf '%s\n' "$due"
# The candidate is the next tip; its push CI starts at the merge, so wait (up to 45 minutes) until every check run
# on it has finished before the dry run, instead of refusing a candidate that is merely still running.
TIP=$(git -C "$ROOT" rev-parse origin/next); R=${GH_REPO:-$FACTORY_REPOSITORY_SLUG}
for _ in $(seq 1 90); do
  pending=$(gh api "repos/$R/commits/$TIP/check-runs" --jq '[.check_runs[]|select(.status!="completed")]|length' 2>/dev/null || echo err)
  [[ $pending == 0 ]] && break; sleep 30
done
[[ $pending == 0 ]] || { echo "release gate: checks on $TIP still running after 45 minutes; run release_gate.sh again" >&2; exit 2; }
cd "$MAIN_WT" || exit 2
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo "release gate: main worktree is dirty; not releasing" >&2; exit 2; }
git switch -q main && git merge -q --ff-only origin/main || { echo "release gate: main worktree cannot fast-forward to origin/main" >&2; exit 2; }
# The release tool is run from an export of origin/next (main may predate it) against the main worktree.
TOOL=$(mktemp -d "$FACTORY_PATHS_SCRATCH/release-tool.XXXXXX"); git -C "$ROOT" archive origin/next scripts | tar -x -C "$TOOL"
release() { (cd "$TOOL" && python3 -B -m scripts.release_cli --worktree "$MAIN_WT" "$@"); }
release --dry-run > "$LOG/dry-run.log" 2>&1; rc=$?
tail -5 "$LOG/dry-run.log"
[[ $rc -eq 0 ]] || { echo "release gate: dry run refused (exit $rc); see $LOG/dry-run.log" >&2; exit "$rc"; }
[[ ${RELEASE_GATE_DRY:-0} == 1 ]] && { echo "release gate: dry run only (RELEASE_GATE_DRY=1)"; exit 0; }
release > "$LOG/release.log" 2>&1; rc=$?
tail -8 "$LOG/release.log"
# Said one way or the other: a failed release never prints the released line (it used to, with an empty tag).
if [[ $rc -eq 0 ]]; then
  git -C "$ROOT" fetch -q --tags origin main
  echo "RELEASED: $(git -C "$ROOT" describe --tags --abbrev=0 origin/main 2>/dev/null); a separate QA review observes it (PLAN-SDLC-001)"
else
  echo "release gate: release failed (exit $rc); see $LOG/release.log" >&2
fi
exit "$rc"
