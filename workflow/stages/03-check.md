# 03_check - a different agent checks the change against its decision

One job: an agent that did not make the change confirms it does what `decide.md` says and nothing else.

## Inputs
- Working (this run): `decide.md`, `change.md`, the uncommitted change in the tool's repository
- Reference (every run): the test commands in the tool's `README.md`; `make fast` for a local re-run

Do NOT load: other jobs.

## Process
1. Read `decide.md`, then the diff. Re-run the tests yourself with `make fast`
   (the author's one full `make check` is in `change.md`; CI's `Test (pipeline)` stays the full gate).
2. Check each point of `decide.md`. For a changed script, compare today's recorded behaviour with the new one.
   Run the real artifact (the script, the command, the profile), not only its tests; for each added test, break
   the line it guards in a scratch copy and show the test fails.
3. Create `check.md` in the job folder. Its first line is `pass`, or `fail: <why>`. Then one line per point with its
   evidence.
4. On `fail`, only record it in `check.md`. The fix is the smallest edit to the stage page or gate, plus the check
   that would have caught it, made in a job whose own `decide.md` `Fixes:` line names that page or gate.

## Outputs
- `jobs/<date>-<name>/check.md`

## Check
The first line of `check.md`. A `fail` sends the job back to `02-change.md`. Nothing lands on a `fail`.
