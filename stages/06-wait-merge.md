# 06_wait-merge - wait for the required checks and the merge admission, then merge

One job: the pull request is merged once its checks are green, its review conversations are resolved and the
admission status is `success`. Command: `pipeline/wait-merge.sh WORKTREE PR`. Stage 05 runs it; run it alone
after a stop.

## Inputs
- Arguments: the worktree, its HEAD the head the checks and the status are read for; the pull request number.
- Profile keys (`factory.toml`, by `profile.sh`; braces expand): `FACTORY_REPOSITORY_SLUG`, `FACTORY_PATHS_LINKS`,
  `FACTORY_SERVICES_PUBLISHER` (empty: no service is asked about; `software-factory-publisher.service`: the factory's
  own publisher, judged by its unit and by `health`; any other name: the old status service), `FACTORY_NAME`,
  `FACTORY_CHECKS_ADMISSION_{CONTEXT,RESULT,SHADOW_CONTEXT}` (the shadow context is advisory: named once, never a stop),
  `FACTORY_CHECKS_{REQUIRED,REAL_FAILURE,INFRASTRUCTURE}`: the check names that gate the merge, and the two log
  patterns (Perl-compatible, as `grep -P` reads them; a leading `(?i)` means any case).
- The profile's merge command, `commands.merge`, run by `gates.py` with `$FACTORY_PR` and `$FACTORY_HEAD_SHA`; when
  empty, the built-in `gh pr merge PR --merge`.
- Environment: `WAIT_MERGE_POLL` (15 s), `WAIT_MERGE_ITERS` (90): about 22 minutes; `WAIT_MERGE_RETRY` (1 s: the
  step of the short read while admission is pending, below); `FACTORY_PUBLISHER_HOME`
  (default `~/.local/share/software-factory/publisher`), the publisher's home that `health` reads.

Do NOT load: the CI logs by hand (the script prints the failing lines), `.factory`.

## Process
0. Reads the PR once, before anything else and at the start of every poll. `MERGED` at this
   HEAD (by hand, by another process): the wait ends at once, exit 0, no publisher is asked and no merge is run;
   stage 05 then writes the delivery note and starts the release gate once, as after any merge. `MERGED` at another
   head: exit 7, the two heads named; it is not this delivery's merge, so no note is made for it.
1. Loads the profile. The factory's own unit named: masked, not active, or `python -B -m runner.admission.health
   SLUG --home HOME` not exit 0 (down, a silent worker, an unknown project, `policy_unacknowledged: pinned <a> tip
   <b>`): exit 3 at once, the reason printed, never exit 4; that unit is never started here. Another named unit (the
   old status service) not active: one restart, 8 s, then exit 3 when still down. No unit named: none is asked about.
2. Each poll: `gh pr checks PR` (only the checks in `checks.required` gate the merge; any failed check other than
   the admission ones is read at once); the admission status of HEAD (its state and its description).
2a. A required job left pending: the run's jobs are read while a required check is not passing. When no job of a
   run of HEAD is running, every one still open is a required one, at least one job finished, and
   `WAIT_MERGE_STUCK_MINUTES` (10, the workflows' `timeout-minutes`) have passed since the last finish, the run is
   cancelled and re-run once (`gh run rerun --failed`). The second stall is timed from that re-run: it stops the
   wait, exit 4, naming the job. A job still pending never merges. A failed read of a run means not stuck; a
   refused re-run stops the wait (exit 4, named). A running job is never re-run. The count lives in one run of
   the script: running the wait again may re-run once more.
3. A failed check: the failed runs' logs are read at once. A real failure in them, no infrastructure line, or a
   second failure: exit 2 with the failing lines; infrastructure trouble alone earns one rerun.
4. Checks green: `review_threads.sh PR` (an open conversation: exit 6); the publisher alive
   (the same check as step 1; else exit 3).
5. Admission `failure` for 20 polls with the checks green: exit 5. `success`: the merge command runs, and
   `MERGED` ends the wait. The publisher's status can flap (2026-12-16: `pending` and `success` on a 20 s cycle,
   `success` for 4 s), so a 15 s poll can miss every success. With the checks green and the status `pending`, the
   status is read every `WAIT_MERGE_RETRY` seconds in place of the sleep, and the merge command runs on a
   `success`; a `pending` after a `success` was seen also runs it. This stays inside the poll and the timeout.
   A `failure` never runs the merge command; the command's own head match (`--match-head-commit`) is untouched.
6. Prints `admission=<state> <description>`, then `<state> <merge commit>`.

## Outputs
- The merge, by the profile's merge command. Nothing is written.

## Check
Exit 0 and the last line `MERGED <merge commit>`: stage 05 goes on to the delivery note. Exit 2: a real check
failure: fix it (stage 02 in `amend` mode, then stage 03 again). Exit 3: the admission publisher is down, masked,
failing or `policy_unacknowledged` (the line names why; `systemctl --user status <unit>`, `health SLUG`, then run
again). Exit 4, two meanings: the script's own, not merged in
time (run again); or no profile, said before any poll (a worktree with no profile: the loader's refusal).
Exit 4 also: a required job stayed pending after its one re-run (the line `STUCK CHECK (<job>)`).
Exit 7: the PR is merged at a head other than this worktree's: do not record a delivery for it; read the PR.
Exit 5: the admission failed for good; its description says why (a record, the pack). Exit 6: review
conversations open: fix or reply, resolve them, run again.
