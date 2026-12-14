# 04_land - merge to next, release when due, pull into the live checkout

One job: the checked change is on the tool's `next`, and the job says so. It reaches the live pipeline only by a release.

## Inputs
- Working (this run): `check.md` with `pass` as its first line, and the feature branch
- Reference (every run): the tool's `README.md`, "Installing the pipeline"; the release target in its `Makefile`

Do NOT load: other jobs.

## Process
1. Confirm no delivery of this repository is running: no open pull request of it, no ship, merge-wait or land run
   for it. Another project's deliveries do not count.
2. Rebase the branch on `origin/next`, run both test commands again, push the branch, open a pull request into `next`,
   and merge it when both checks (`Test (signers)`, `Test (pipeline)`) pass: wait until the checks EXIST and have
   finished (`gh pr checks` printing nothing means they have not started, not that they passed). No force push to `next` or `main`; no copy
   kept aside.
3. A change that touches a script the live pipeline runs waits for the next release (`make release`: `next` merged
   `--no-ff` into `main`, semantic-release tags it). Then, at a quiet moment, pull `main` into the live checkout and run
   `pipeline/install.sh` there: every line must say `ok`. Then run stage 05.
4. Create `landed.md` in the job folder: the pull request, the merge commit, the release if any, the installer's result,
   the date. Release the claim: `_tools/claim.sh --release <job>`.

## Outputs
- the merge on `next` (and the release on `main` when one was cut)
- `jobs/<date>-<name>/landed.md`

## Check
`git status --porcelain` in the live checkout is empty, `main` equals `origin/main`, and the installer printed only
`ok`. To undo, revert the commit on `next` through a pull request. Nothing is kept aside.
