#!/bin/bash
# release_gate.sh [WORKTREE] : after a merge, fire the release when a release set is complete on the integration
# branch and not on the release branch.
# Runs the release tool (pipeline/release_cli.py) against the release worktree (the profile's
# repository.release_worktree): a dry run first, then the release. Exits 0 when nothing is due, when the dry run
# finds nothing to release, or when the release succeeded; otherwise the tool's exit (2 refused, 4 no profile,
# 6 protection restore mismatch). Every release log goes to <attempts>/<date>-release-gate/. RELEASE_GATE_DRY=1
# stops after the dry run.
# The project is the worktree's profile (profile.sh, profile.py), or the home's when no worktree is given and
# FACTORY_HOME names one: the repository, the branches and their remote, the evidence folder with its attempts and
# plans, the release sets file, the release worktree and the scratch folder. attest.sh passes the worktree of the
# delivery. The tool reads the same profile itself, from the release worktree's home.
# The tool must run from a checkout whose release branch predates it: a release is cut from what the release
# branch holds, and the Makefile and the tool reach that branch only with the release they cut. So the tool is run
# from an export of the integration branch (git archive of its remote ref, under the scratch folder) against the
# release worktree, never from what the release branch holds. Lifting and restoring the release branch's
# protection, the --no-ff merge, the push, the wait for the Release workflow and the verification of the bot
# commit and its tag are the tool's; a separate record of each is under the attempts folder. A due set on an
# integration branch that holds no pipeline/release_cli.py is refused first: nothing is waited for or touched.
set -uo pipefail
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "${1:-}"
ROOT=$FACTORY_PROJECT_ROOT; L=$FACTORY_PATHS_LINKS  # the repository; the scripts
D=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE     # the evidence folder
SETS=$D/$FACTORY_EVIDENCE_PLANS/$FACTORY_EVIDENCE_RELEASE_SETS; MAIN_WT=$FACTORY_REPOSITORY_RELEASE_WORKTREE
REMOTE=$FACTORY_REPOSITORY_REMOTE; NEXT_REF=refs/remotes/$REMOTE/$FACTORY_REPOSITORY_INTEGRATION_BRANCH
MAIN=$FACTORY_REPOSITORY_RELEASE_BRANCH; MAIN_REF=refs/remotes/$REMOTE/$MAIN
args=(); [[ -n ${1:-} ]] && args=(--worktree "$1")
git -C "$ROOT" fetch -q "$REMOTE" "$FACTORY_REPOSITORY_INTEGRATION_BRANCH" "$MAIN" || { echo "release gate: fetch failed" >&2; exit 2; }
due=$(python3 -B "$L/release_gate.py" "${args[@]}" --sets "$SETS" --attempts "$D/$FACTORY_EVIDENCE_ATTEMPTS" --repo "$ROOT"); rc=$?
[[ $rc -eq 0 ]] && { echo "release gate: no release set is complete and unreleased"; exit 0; }
[[ $rc -eq 10 ]] || exit "$rc"
# Nothing is released without the tool: a due set on an integration branch that holds no pipeline/release_cli.py is
# refused here, before any check is waited for and before the release worktree is touched.
git -C "$ROOT" cat-file -e "$NEXT_REF:pipeline/release_cli.py" 2>/dev/null || { echo "release gate: the integration branch holds no pipeline/release_cli.py: nothing to release with" >&2; exit 2; }
LOG=$D/$FACTORY_EVIDENCE_ATTEMPTS/$(date -u +%Y-%m-%d)-release-gate; mkdir -p "$LOG"; printf '%s\n' "$due" > "$LOG/due.jsonl"
echo "RELEASE DUE:"; printf '%s\n' "$due"
# The candidate is the integration tip; its push CI starts at the merge, so wait (up to 45 minutes) until every check run
# on it has finished before the dry run, instead of refusing a candidate that is merely still running.
TIP=$(git -C "$ROOT" rev-parse "$NEXT_REF"); R=${GH_REPO:-$FACTORY_REPOSITORY_SLUG}
for _ in $(seq 1 90); do
  pending=$(gh api "repos/$R/commits/$TIP/check-runs" --jq '[.check_runs[]|select(.status!="completed")]|length' 2>/dev/null || echo err)
  [[ $pending == 0 ]] && break; sleep 30
done
[[ $pending == 0 ]] || { echo "release gate: checks on $TIP still running after 45 minutes; run release_gate.sh again" >&2; exit 2; }
cd "$MAIN_WT" || exit 2
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo "release gate: release worktree is dirty; not releasing" >&2; exit 2; }
git switch -q "$MAIN" && git merge -q --ff-only "$MAIN_REF" || { echo "release gate: release worktree cannot fast-forward to $REMOTE/$MAIN" >&2; exit 2; }
TOOL=$(mktemp -d "$FACTORY_PATHS_SCRATCH/release-tool.XXXXXX"); git -C "$ROOT" archive "$NEXT_REF" pipeline | tar -x -C "$TOOL"
release() { python3 -B "$TOOL/pipeline/release_cli.py" --worktree "$MAIN_WT" "$@"; }
release --dry-run > "$LOG/dry-run.log" 2>&1; rc=$?
tail -5 "$LOG/dry-run.log"
[[ $rc -eq 0 ]] || { echo "release gate: dry run refused (exit $rc); see $LOG/dry-run.log" >&2; exit "$rc"; }
# The tool's dry run answers "nothing to release" (exit 0) when the range holds no releasable commit: stop there.
grep -q '^release: nothing to release' "$LOG/dry-run.log" && { echo "release gate: nothing to release"; exit 0; }
[[ ${RELEASE_GATE_DRY:-0} == 1 ]] && { echo "release gate: dry run only (RELEASE_GATE_DRY=1)"; exit 0; }
release > "$LOG/release.log" 2>&1; rc=$?
tail -8 "$LOG/release.log"
# Said one way or the other: a failed release never prints the released line (it used to, with an empty tag).
if [[ $rc -eq 0 ]]; then
  git -C "$ROOT" fetch -q --tags "$REMOTE" "$MAIN"
  echo "RELEASED: $(git -C "$ROOT" describe --tags --abbrev=0 "$MAIN_REF" 2>/dev/null)"
else
  echo "release gate: release failed (exit $rc); see $LOG/release.log" >&2
fi
exit "$rc"
