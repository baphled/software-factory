# 02_change - make the change in a worktree, tests first

One job: the change exists on a feature branch in its own worktree with its tests green and nothing else different.

## Inputs
- Working (this run): `jobs/<date>-<name>/decide.md`
- Reference (every run): the tool's `README.md`; the script or page being changed

Do NOT load: other jobs, the delivering project's governance pack, the old job files in the state directory.

## Process
1. Claim the job: `workflow/tools/claim.sh <job> <worktree>`. It refuses a job someone else holds. Refresh it at each stage.
2. Never edit the live checkout (`~/Projects/software-factory.git/live`): it is what the live pipeline runs. Work in a
   worktree of the bare repository: `git -C ~/Projects/software-factory.git worktree add -b feature/<name>
   wt-<name> origin/next`.
3. If a delivery script changes, first record what it does today against the unchanged script: the commands it runs,
   in order, for its normal case and one failure.
4. Write or change the test first and watch it fail for the right reason. Then make the smallest change.
5. While you work, run the tests with `make fast` (`pipeline/run_tests.py`; about 2 minutes against 7 to 9 for the
   full run). It runs the same three suites, each pipeline spec file in its own process, four at a time, and leaves
   out only `pipeline/test_check_differential.py` unless something under `pipeline/checks/` or `pipeline/profile.py`,
   or that spec or the two helper specs it imports, changed against `origin/next`; `ALL=1 make fast` runs that spec too.
   When the change is finished, run the full `make check` (the README's three commands) once, and only then ship.
   Run it detached and poll its log. After a fix, run `make fast`, then the full `make check` again.
6. Create `change.md` in the job folder: what changed, which files, the test result, and for a changed script that its
   behaviour today is unchanged.

Toolbox: start from `workflow/templates/change.md`.

## Outputs
- the change, committed on the feature branch (plain git; no hooks in this repository)
- `jobs/<date>-<name>/change.md`

## Check
`make fast` passes while you work, the one full `make check` passes after the last edit, and `git status --porcelain`
in the worktree is empty. For a change to this workspace (edited in place), `python3 -I _tools/links.py` prints
`0 broken`; run it in the tool's worktree too when the tool changed (`python -I _tools/links.py` there). The next
stage is done by a different agent.
