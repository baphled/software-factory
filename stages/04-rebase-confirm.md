# 04_rebase-confirm - rebase an approved pull request onto a moved integration branch and have its reviewer confirm

One job: the branch is rebased and pushed with its patch proved unchanged, and the same reviewer session confirms
the new head. Runs in the foreground; chain stage 05 after it.
Command: `pipeline/rebase-confirm.sh WORKTREE ATTEMPT MSGFILE LABEL PR KEY TESTCMD`.

## Inputs
- Arguments: the worktree; ATTEMPT, MSGFILE and LABEL, as stage 02 takes them; the pull request number; KEY, as
  stage 03; TESTCMD, kept for the old call: the confirmation runs no suite, as CI runs it on the new head.
- Files in `paths.work` (`W`): `$W/$KEY.sid`, the reviewer's session from stage 03.
- Profile keys (the profile file, by `profile.sh`; braces expand): `FACTORY_PATHS_{LINKS,WORK}`,
  `FACTORY_REPOSITORY_{REMOTE,INTEGRATION_BRANCH}` (what the branch is rebased onto), `FACTORY_REVIEW_REBASE` (the
  confirmation text, its braces filled in), and stage 02's keys through `ship.sh`.
- Environment: `REVIEW_AGENT` (default `FACTORY_REVIEW_REBASE_AGENT`); the timeout is
  `FACTORY_REVIEW_REBASE_TIMEOUT` seconds.

Do NOT load: the previous head's review prompt, `.factory`.

## Process
1. Loads the profile; fetches the integration branch from the profile's remote; already on it:
   `already on <branch>: <head>`, exit 0.
2. The patch-id of the approved change (`git diff <old base> <old head> | git patch-id --stable`).
3. `ship.sh WORKTREE ATTEMPT MSGFILE LABEL amend`, its output in `$W/$KEY-ship.log`.
4. The patch-id of the rebased change: different, exit 2 (a full re-review is needed).
5. The prompt `$W/$KEY-rebase.txt` (the confirmation text with both heads, bases and patch ids; no test suite);
   `pi-review.sh` in the session `$KEY.sid`, its output in `$W/$KEY-rebase.out`.
6. The first `APPROVE` or `REJECT` line of that output decides; prints `confirmed: <new head>`.

## Outputs
- The rebased, pushed branch; `$W/$KEY-ship.log`, `$W/$KEY-rebase.txt`, `$W/$KEY-rebase.out`.

## Check
Exit 0 and `confirmed: <new head>`: then stage 05. Exit 1: the ship failed (see `$KEY-ship.log`). Exit 2: the
patch changed in the rebase: a full re-review, stage 03. Exit 3: the reviewer did not confirm (see
`$KEY-rebase.out`): fix it, stage 02 in `amend` mode, then this again. Exit 4: no profile.

To run the confirmation by hand, use `pi-review.sh --turn --slug KEY --role rebase --session SID AGENT WORKTREE PROMPT`,
which saves `$KEY-rebase.out` and `$KEY-rebase.session` after checking the session is the one under the worktree.
