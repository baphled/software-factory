# 07_release - cut a release when a release set is complete, into the release branch

One job: the release branch gets the integration branch's releasable commits as one `--no-ff` merge, the Release
workflow tags and versions them, and the branch's protection is back as it was. Two entries: stage 05 starts
`pipeline/release_gate.sh WORKTREE` in the background after a merge; by hand, `make release` from the release
worktree runs `pipeline/release_cli.py --worktree . [--dry-run] [--boundary SHA]`.

## Inputs
- Files: every delivered packet's `<attempts>/<slug>/delivery.json`; the sets file under the plans folder
  (`RELEASE-SETS.json`); `.releaserc.json` (the expected assets); the release worktree, on the release branch,
  clean and at its remote tip; the integration tip, its check runs completed and green.
- Profile keys (`factory.toml`; the gate and the tool both read it; braces expand): `FACTORY_PROJECT_ROOT`,
  `FACTORY_REPOSITORY_{SLUG,REMOTE,INTEGRATION_BRANCH,RELEASE_BRANCH,RELEASE_WORKTREE}`,
  `FACTORY_EVIDENCE_{ROOT,TREE,PLANS,RELEASE_SETS,ATTEMPTS}`, `FACTORY_PATHS_{LINKS,SCRATCH}`,
  `FACTORY_CHECKS_{REQUIRED,ADMISSION_CONTEXT}` (the required checks when the forge cannot protect the branch).
- Environment: `DRY_RUN` (empty, 0 or 1; anything else stops `make`), `BOUNDARY=<sha>` (the integration tip),
  `RECORD=<dir>` (a restore), `RELEASE_GATE_DRY=1` (the gate stops after its dry run), `GH_REPO`.

Do NOT load: the release tool's modules (`release_cut.py`, `release_git.py` and the rest: their docstrings say
what they check), other releases' records, `.factory`.

## Process
1. The gate: fetches both branches; `release_gate.py` prints the due sets (none: exit 0); refuses an integration
   branch without `pipeline/release_cli.py`; waits up to 45 minutes for the tip's checks; fast-forwards the release
   worktree; runs the tool from an export of the integration branch: `--dry-run` first (refused: its exit), then
   the release, unless the dry run answers nothing to release (`release gate: nothing to release`, exit 0). Logs
   under `<attempts>/<day>-release-gate/`.
2. The tool (`release_cli.py`; its docstring says each refusal and step) refuses a pending record, an unready
   worktree or candidate; answers nothing releasable with `release: nothing to release: <why>`, exit 0, no
   record; keeps the release branch's protection, lifts it, publishes
   (`git merge --no-ff`, `git push --no-verify`), waits for the Release workflow, verifies the bot's
   `chore(release)` commit and tag; then always restores the protection with a read-back and seals a record.

3. After a release, the live checkout's owner advances the linked live checkout (`~/Projects/software-factory`)
   to the new tag, then reinstalls (an agent never edits it):
   `git fetch origin --tags && git checkout --detach vX.Y.Z`, then `pipeline/install.sh` and
   `factory software install --force`. Until then the live pipeline runs the old tag and can refuse a profile key
   the new tag added (the cause of PR #148's second review).

## Outputs
- The merge, the tag, `VERSION` and `CHANGELOG.md` (the bot's). The gate's log folder (`due.jsonl`, `dry-run.log`,
  `release.log`); the tool's sealed record under `<attempts>/`, `<day>-release-<outcome>-<...>`.

## Check
`RELEASED: <tag>` (the gate), `release record: <path>` with exit 0 (the tool). Exit 2, refused: a pending record
(`make release-restore RECORD=<dir>` puts the protection back and closes it), a worktree or candidate not ready.
The gate's own exit 2: the fetch failed, the integration branch holds no `pipeline/release_cli.py`, the tip's
checks still run after 45 minutes, the release worktree is dirty or cannot fast-forward. Nothing to release (no
releasable commit, or the candidate is already on the release branch) is no refusal: `make release` prints
`release: nothing to release: <why>`, the gate `release gate: nothing to release`; exit 0, no record.
Exit 4: no profile. Exit 6: the protection did not read back equal: `make release-restore RECORD=<dir>`.
