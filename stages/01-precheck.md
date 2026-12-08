# 01_precheck - the read-only gates on the uncommitted change, before anything is committed

One job: the gates that only read commits (security, code contract, test contract, lint) run on the worktree's
uncommitted changes in a throwaway worktree; the worktree and its branch are not touched.
Command: `pipeline/precheck.sh WORKTREE BASE_SHA`.

## Inputs
- Arguments: the worktree holding the change (edited and new files, nothing committed); BASE_SHA, what the change
  is measured from (the `origin/next` commit the branch is on).
- Profile keys (`factory.toml`, loaded by `profile.sh`): `FACTORY_PATHS_TOOLS` (its `bin/golangci-lint`),
  `FACTORY_PATHS_SCRATCH` (the throwaway worktree's folder, removed on exit).
- The project's own, named by literal in the script: `scripts/security_gate.py`, `scripts/base_checkers.py`, the
  `make` targets `check-code-contract` and `check-test-contract`, `go.mod` (the linter's toolchain).

Do NOT load: `ship.sh` (the next step commits), the gate scripts' bodies, the runtime home `.factory`.

## Process
1. Loads the profile (no profile: exit 4); `git worktree add --detach` at HEAD under the scratch folder.
2. Copies the change in: the tracked edits as a patch, the new files as a tar; commits it as `precheck` with the
   hooks off; nothing to check: exit 2.
3. The security scan, reported only (`== security`); then `code-contract`, `test-contract`, `lint` (the whole
   tree) and `lint-contract` (the changed files), each printed as `== <name>` with its last four lines.

## Outputs
- Nothing kept: the scratch folder is removed on exit. The lines it printed.

## Check
Exit 0 and no `FAILED (exit N)` line: every gate ran and none failed. A failed gate does not stop the others;
the exit is 1, and the gate's own lines say what to fix; then run this again, then stage 02.
