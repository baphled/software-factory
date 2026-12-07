#!/bin/bash
# release_gate.sh : after a merge, fire the release when a release set is complete on next and not on main.
# Runs the repository release tool from the main worktree: a dry run first, then the release. Exits 0 when nothing
# is due or the release succeeded; otherwise the release tool's exit (2 refused, 6 protection restore mismatch).
# Every release log goes to Metadata/attempts/<date>-release-gate/. RELEASE_GATE_DRY=1 stops after the dry run.
set -uo pipefail
P=$HOME/.cache/flowstate-pipeline; D=$HOME/Dropbox/FlowState; ROOT=$HOME/Projects/FlowState.git
SETS=$D/Knowledge/Plans/RELEASE-SETS.json; MAIN_WT=$ROOT/main
git -C "$ROOT" fetch -q origin next main || { echo "release gate: fetch failed" >&2; exit 2; }
due=$(python3 -B "$P/release_gate.py" --sets "$SETS" --attempts "$D/Metadata/attempts" --repo "$ROOT"); rc=$?
[[ $rc -eq 0 ]] && { echo "release gate: no release set is complete and unreleased"; exit 0; }
[[ $rc -eq 10 ]] || exit "$rc"
LOG=$D/Metadata/attempts/$(date -u +%Y-%m-%d)-release-gate; mkdir -p "$LOG"; printf '%s\n' "$due" > "$LOG/due.jsonl"
echo "RELEASE DUE:"; printf '%s\n' "$due"
# The candidate is the next tip; its push CI starts at the merge, so wait (up to 45 minutes) until every check run
# on it has finished before the dry run, instead of refusing a candidate that is merely still running.
TIP=$(git -C "$ROOT" rev-parse origin/next); R=${GH_REPO:-baphled/FlowState}
for _ in $(seq 1 90); do
  pending=$(gh api "repos/$R/commits/$TIP/check-runs" --jq '[.check_runs[]|select(.status!="completed")]|length' 2>/dev/null || echo err)
  [[ $pending == 0 ]] && break; sleep 30
done
[[ $pending == 0 ]] || { echo "release gate: checks on $TIP still running after 45 minutes; run release_gate.sh again" >&2; exit 2; }
cd "$MAIN_WT" || exit 2
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo "release gate: main worktree is dirty; not releasing" >&2; exit 2; }
git switch -q main && git merge -q --ff-only origin/main || { echo "release gate: main worktree cannot fast-forward to origin/main" >&2; exit 2; }
# The release tool is run from an export of origin/next (main may predate it) against the main worktree.
TOOL=$(mktemp -d "$HOME/.cache/flowstate-scratch/release-tool.XXXXXX"); git -C "$ROOT" archive origin/next scripts | tar -x -C "$TOOL"
release() { (cd "$TOOL" && python3 -B -m scripts.release_cli --worktree "$MAIN_WT" "$@"); }
release --dry-run > "$LOG/dry-run.log" 2>&1; rc=$?
tail -5 "$LOG/dry-run.log"
[[ $rc -eq 0 ]] || { echo "release gate: dry run refused (exit $rc); see $LOG/dry-run.log" >&2; exit "$rc"; }
[[ ${RELEASE_GATE_DRY:-0} == 1 ]] && { echo "release gate: dry run only (RELEASE_GATE_DRY=1)"; exit 0; }
release > "$LOG/release.log" 2>&1; rc=$?
tail -8 "$LOG/release.log"
[[ $rc -eq 0 ]] && git -C "$ROOT" fetch -q --tags origin main; echo "RELEASED: $(git -C "$ROOT" describe --tags --abbrev=0 origin/main 2>/dev/null); a separate QA review observes it (PLAN-SDLC-001)" \
  || echo "release gate: release failed (exit $rc); see $LOG/release.log" >&2
exit "$rc"
