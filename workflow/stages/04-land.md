# 04_land - merge to next, release when due, the live checkout moves to the tag

One job: the checked change is on the tool's `next`, and the job says so. It reaches the live pipeline only by a release.

## Inputs
- Working (this run): `check.md` with `pass` as its first line (`pipeline/check_record.py` refuses a pull request and a
  signed review without it), and the feature branch
- Reference (every run): the tool's `README.md`, "Installing the pipeline"; the release target in its `Makefile`

Do NOT load: other jobs.

## Process
1. Confirm no delivery of this repository is running: no open pull request of it, no ship, merge-wait or land run
   for it. Another project's deliveries do not count.
2. Rebase the branch on `origin/next`, run `make fast` (the full `make check` ran once in stage 02; CI's
   `Test (pipeline)` is the full gate), push the branch, open a pull request into `next`, and merge it when the
   three checks (`Test (signers)`, `Test (pipeline)`, `Test (gates)`) pass:
   wait until the checks EXIST and have finished (`gh pr checks`
   printing nothing means they have not started, not that they passed). No force push to `next` or `main`; no copy
   kept aside.
3. A change that touches a script the live pipeline runs waits for the next release (`factory software release-due`
   says whether one is due; `stages/07-release.md` says how it is cut, by the post-merge gate when the owner has set
   `[release] auto`, else by `make release`). The live checkout then moves to the new tag by `factory software
   release-sync` when the owner has set `[release] live_checkout`, else the owner moves it (Process step 6 there) and
   runs `pipeline/install.sh`: every line must say `ok`. An agent sets neither key. Then run stage 05.
4. Create `landed.md` in the job folder: the pull request, the merge commit, the release if any, the installer's result,
   the date. Release the claim: `workflow/tools/claim.sh --release <job>`.

Toolbox: start from `workflow/templates/landed.md`.

## Outputs
- the merge on `next` (and the release on `main` when one was cut)
- `jobs/<date>-<name>/landed.md`

## Check
`git status --porcelain` in the live checkout is empty, its `HEAD` is the new tag, and the installer printed only
`ok`. To undo, revert the commit on `next` through a pull request. Nothing is kept aside.
