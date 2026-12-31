# 06_wait-merge - wait for the required checks and the merge admission, then merge

One job: the pull request is merged once its checks are green, its review conversations are resolved and the
admission status is `success`, then its merge is recorded. Command: `pipeline/wait-merge.sh WORKTREE PR [SLUG]`.
Stage 05 runs it; run it alone after a stop, with the slug.

## Inputs
- Arguments: the worktree, its HEAD the head the checks and the status are read for; the pull request number; SLUG,
  the delivery's slug for the writer (step 7): without it the slug is the second field of `$W/pr-PR-attest.argv`.
  With the queue it also reads `$W/KEY.num` (the key stage 04 needs for this PR) and `$W/pr-PR-attest.argv`.
- Profile keys (the profile file, by `profile.sh`; braces expand): `FACTORY_REPOSITORY_SLUG`, `FACTORY_PATHS_LINKS`,
  `FACTORY_SERVICES_PUBLISHER` (empty: no service is asked about; `software-factory-publisher.service`: the factory's
  own publisher, judged by its unit and by `health`; any other name: the old status service), `FACTORY_NAME`,
  `FACTORY_CHECKS_ADMISSION_{CONTEXT,RESULT,SHADOW_CONTEXT}` (the shadow context is advisory: named once, never a stop),
  `FACTORY_CHECKS_{REQUIRED,REAL_FAILURE,INFRASTRUCTURE}`: the check names that gate the merge, and the two log
  patterns (Perl-compatible, as `grep -P` reads them; a leading `(?i)` means any case).
- The profile's merge command, `commands.merge`, run by `gates.py` with `$FACTORY_PR` and `$FACTORY_HEAD_SHA`; when
  empty, the built-in `gh pr merge PR --merge`.
- Environment: `WAIT_MERGE_POLL` (15 s), `WAIT_MERGE_ITERS` (90): about 22 minutes; `WAIT_MERGE_RETRY` (1 s: the
  step of the short read while admission is pending, below); `WAIT_MERGE_LOCK_WAIT` (1800 s: how long a merge
  waits for the lock, step 5); `WAIT_MERGE_BEHIND_WINDOW` (60 s: how long the merge command is tried after a passed
  trial, step 5); `FACTORY_PUBLISHER_HOME`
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
   Every merge runs under one lock, `$W/merge-trial.lock` (taken at once if free, else waited for at most
   `WAIT_MERGE_LOCK_WAIT` s), after a fetch of the integration branch made inside it, and admission is read again when
   the lock was waited for. No lock, a failed fetch or a `failure`: no merge that try. A head that holds the tip merges
   as above. A head behind the tip, when the forge calls it mergeable (`CLEAN`, `UNSTABLE` or `HAS_HOOKS`), takes
   `pipeline/merge_behind.py`: `verdict` (git alone: no file the tip gained is one the change touches), then `trial`
   (the tip plus the head, the project's ci gate of job `merge-trial`; a project with none rebases as before). Both
   pass: no rebase, no second CI run, no second review; the pass is kept for that head and tip, and the merge command
   runs on each `success` (or `pending` after one) for at most `WAIT_MERGE_BEHIND_WINDOW` s. A moved tip voids the
   pass. Otherwise the result is kept, one line says why: a queued head is rebased as in step 6, an unqueued one is
   not merged and the wait goes on.
6. The merge queue (`merge_queue.py`; `specs/merge-queue/README.md`): stage 05 queued this head with
   `merge_queue.py enqueue`, and the saved arguments of that run are in `$W/pr-PR-attest.argv`. After each read of
   the checks the script gives the queue what it saw (`observe`) and does what the queue answers: it merges only when
   its entry is the head (the first entry its hold file does not hold), with the head pinned; the retry window
   of step 5 runs for the head alone, and each success it reads is sent to the queue (`observe`) before the merge
   command, which runs only when the queue has said merge. Only the head's script sends `observe` (the queue's one
   `rebase` order is for the head); the others read `merge_queue.py status` and wait.
   When the base moved, the queue asks for a rebase: with the checks green and admission `success` (or `pending`
   after one) the script first tries the behind-head merge of step 5 and ends there if it merges; else it runs
   `rebase-confirm.sh` (stage 04; its message file is `$W/SLUG-queue-msg.txt`, the head's own message), then
   `attest.sh` again with the saved arguments and `FACTORY_REATTEST=1`, which signs the new head and rewrites
   `queue-entry.json` in the entry's place; the waits for checks and admission start over on the new head. A failed
   head (exit 2, 5, 6) is ejected, a head that is not at the front waits behind it. A stage 04 exit 2 or 3, a failed
   re-attest, a head pushed by someone else: the entry is ejected, the reason printed, exit 8. A PR with no
   `queue-entry.json` (queued before the queue, or refused by stage 05 as a second entry without the qualification
   record) waits and merges as before. An entry that no wait is left to end stays live; `hold PR` and `release PR` hold
   or free an entry. When a stale entry (its PR merged or closed by another route) blocks the queue, or stage 05 is
   refused a second entry, run `python3 -B pipeline/merge_queue.py prune`: it drops every merged or closed entry.
   An event the queue refuses (`rebased`, `merged` or `failed`: its lock is held) is sent again, five tries in all.
   Known gaps, open: a rebase that leaves the head unchanged ("already on") makes the queue re-attest on every
   poll until the timeout; a failed `git fetch` is not reported; `$W/pr-PR-attest.argv` and `$W/SLUG-queue-msg.txt` are
   never removed.
6a. The delivery leaves the queue (`merge_queue.py`) when its PR merges or when the queue ejects it (step 6; exit 8). A
   wait that ends in exit 3 or 4 leaves the entry at the head: see stage 05, step 4.
7. Prints `admission=<state> <description>`, then `<state> <merge commit>`. Either merged path (step 0 and here)
   ends alike: the queue is told first, then the writer records the merge, by
   `record_merge.py --worktree WORKTREE --pr PR --commit <merge commit> --slug SLUG`: the delivery note and the job's
   `landed.md`. No slug known (no SLUG argument, and the saved arguments absent, of one field, or with an empty second
   field): no writer, the stderr line `wait-merge: PR N merged, no slug known, no record written`, exit 0; stage 05
   writes its note itself. A writer that fails is exit 9 (the Check).

## Outputs
- The merge, by the profile's merge command. With the queue: `$W/SLUG-queue-msg.txt` (the head's message, for stage 04)
  and the entry's `queue-entry.json`.
- The records of a merge at this head, by `record_merge.py`: the attempt's delivery note and the job's `landed.md`,
  each once; none when no slug is known.
- The job's `timing.md`: run alone this stage appends its line, then its finish line; under stage 05 the attest stage
  appends both.

## Check
Exit 0 and the last line `MERGED <merge commit>`: stage 05 goes on to the delivery note. Exit 2: a real check
failure: fix it (stage 02 in `amend` mode, then stage 03 again). Exit 3: the admission publisher is down, masked,
failing or `policy_unacknowledged` (the line names why; `systemctl --user status <unit>`, `health SLUG`, then run
again). Exit 4, two meanings: the script's own, not merged in
time (run again); or no profile, said before any poll (a worktree with no profile: the loader's refusal).
Exit 4 also: a required job stayed pending after its one re-run (the line `STUCK CHECK (<job>)`).
Exit 8: the queue ejected this entry; the reason is printed and in its `queue-entry.json`: fix it, then stage 05
again. Exit 7: the PR is merged at a head other than this worktree's: do not record a delivery for it; read the PR.
Exit 5: the admission failed for good; its description says why (a record, the pack). Exit 6: review
conversations open: fix or reply, resolve them, run again.
Exit 9: merged, but not recorded (`record_merge.py` failed): its lines are printed, then the repair,
`wait-merge.sh WORKTREE PR SLUG` again with the values it names: the already-merged path completes the records.
